"""External API for Runs: list them, read one's state, start one, pause one.

That is the whole surface, and deliberately. Stop ends a Run for good and the
Kill switch closes everything it holds, so neither is offered to an API key, nor
is creating, editing or deleting a Run: those stay on the Runs pages, with a
person in front of them. Start and Pause undo each other.

Every rule is services/run_service.py's, the same functions the Runs pages call.
What this layer adds: the key, a low limit on changes, only the fields a caller
needs (never an account's key or a strategy's settings), and a message to the
operator for each change, one that did not finish included.

A state that could not be read is an error naming itself ``unavailable``. It is
never an empty list or a Run that looks stopped.
"""

import os
from datetime import datetime
from functools import wraps

import pytz
from flask import jsonify, make_response, request
from flask_restx import Namespace, Resource
from limits import parse_many
from limits.storage import MemoryStorage
from limits.strategies import MovingWindowRateLimiter
from marshmallow import Schema, ValidationError, fields, validate

from database.auth_db import verify_api_key
from limiter import limiter
from services import notifier, run_service
from utils.logging import get_logger
from utils.thread_safe_cache import LockedTTLCache

API_RATE_LIMIT = os.getenv("API_RATE_LIMIT", "10 per second")
#: For each Run, starts and pauses counted apart, so that a loop of starts cannot
#: use up the pause. Low, because each change sends the operator a message, and an
#: account that sends a flood of them can be banned from WhatsApp.
RUN_CHANGE_LIMITS = parse_many(os.getenv("RUN_CHANGE_RATE_LIMIT", "3 per minute;10 per hour"))
#: Not Flask-Limiter's own counter, which is gone when RATELIMIT_ENABLED is off.
_changes = MovingWindowRateLimiter(MemoryStorage())
#: How long a message that would only repeat the last one is held back.
REPEAT_AFTER_SECONDS = 15 * 60

api = Namespace("runs", description="Runs API: state, start and pause")

logger = get_logger(__name__)

IST = pytz.timezone("Asia/Kolkata")

INVALID_KEY = "Invalid openalgo apikey"
UNREADABLE = "The Runs could not be read just now, so their state is not known. Try again."
TOO_OFTEN = (
    "This Run was asked the same thing too often just now, so nothing was done. Try again "
    "later, or use the Runs page."
)
NOT_FINISHED = (
    "That did not finish, and part of it may have been done. Read the Run's state before "
    "trying again."
)

#: Run id to what the operator was last told of it.
_told = LockedTTLCache(maxsize=256, ttl=REPEAT_AFTER_SECONDS)


class RunListSchema(Schema):
    apikey = fields.Str(required=True, validate=validate.Length(min=1, max=256))


class RunRefSchema(RunListSchema):
    run_id = fields.Int(strict=True, required=True, validate=validate.Range(min=1))


class RunChangeSchema(RunRefSchema):
    #: What asked, for the operator's message. Its own word for itself, so only
    #: characters that cannot format the message, start a line or make a link.
    source = fields.Str(load_default="API", validate=validate.Regexp(r"[A-Za-z0-9 -]{1,40}\Z"))


class Refusal(Exception):
    """An answer that is not a success, with the kind a program can act on."""

    def __init__(self, code: int, error_type: str, message):
        super().__init__(message)
        self.code, self.error_type, self.message = code, error_type, message


def _answers(schema: Schema):
    """Make a method ``(self, owner, data)`` a POST: check the body and the key, answer for it."""

    def decorate(method):
        @wraps(method)
        def post(self):
            try:
                data = schema.load(request.get_json(silent=True) or {})
                owner = verify_api_key(data.pop("apikey"))
                if owner is None:
                    raise Refusal(403, "invalid_key", INVALID_KEY)
                answer = method(self, owner, data)
                return make_response(jsonify({"status": "success", "data": answer}), 200)
            except ValidationError as e:
                refusal = Refusal(400, "invalid", e.messages)
            except Refusal as e:
                refusal = e
            except run_service.RunNotFound as e:
                refusal = Refusal(404, "not_found", str(e))
            except run_service.RunUnchanged as e:
                refusal = Refusal(409, "unchanged", str(e))
            except run_service.RunError as e:
                refusal = Refusal(400, "refused", str(e))
            except Exception:
                logger.exception("Runs API: a request failed")
                refusal = Refusal(503, "unavailable", UNREADABLE)
            body = {
                "status": "error",
                "message": refusal.message,
                "error_type": refusal.error_type,
            }
            return make_response(jsonify(body), refusal.code)

        return post

    return decorate


def _state(run: dict) -> dict:
    """A Run's state. Fields are picked, so one added to run_service.get stays private."""
    return {
        "id": run["id"],
        "name": run["name"],
        "state": run["status"],
        "execution": run["version"]["execution"],
        # Only a direct Run's strategies are processes of its own, with a state to read.
        "strategies": [
            {
                "label": member["label"],
                "state": member.get("state"),
                "message": member.get("state_message"),
            }
            for member in run["version"]["members"]
        ],
    }


def _change(action: str, owner: str, data: dict) -> dict:
    """Start or pause a Run and tell the operator, whether or not it finished.

    The status is saved before the day is opened or the strategies are stopped,
    so a failure can leave the change half made: a Run trading, or a strategy
    still running in a paused one. Only a refusal that left the state as it was
    is told to nobody but the caller.
    """
    run_id = data["run_id"]
    before = run_service.name_and_state(run_id, owner)
    if not all(_changes.hit(limit, action, str(run_id)) for limit in RUN_CHANGE_LIMITS):
        raise Refusal(429, "rate_limited", TOO_OFTEN)
    try:
        if action == "start":
            run = run_service.start_once(run_id, owner)
        else:
            run = run_service.pause_once(run_id, owner)
    except (run_service.RunUnchanged, run_service.RunNotFound):
        raise
    except Exception as e:
        refused = isinstance(e, run_service.RunError)
        state = run_service.state_after_failure(run_id, owner)
        if refused and state == before["state"]:
            raise
        logger.exception("Runs API: a %s of Run %s did not finish", action, run_id)
        reason = f"{e} " if refused else ""
        told = _tell(
            f"CRITICAL: Run {action} did not finish",
            f"{reason}Part of it may have been done. State now: {state}. Check the Runs page.",
            before["name"], owner, data, changed=state != before["state"],
        )  # fmt: skip
        untold = f" {told['warning']}" if "warning" in told else ""
        raise Refusal(
            503, "unavailable", f"{reason}{NOT_FINISHED} State now: {state}.{untold}"
        ) from e

    alive = run.get("did_not_stop") or []
    result = run["status"] + (f", but {', '.join(alive)} did not stop" if alive else "")
    heading = "Run started" if action == "start" else "Run paused"
    changed = run["status"] != before["state"]
    told = _tell(heading, result, run["name"], owner, data, changed=changed)
    return {**_state(run), "did_not_stop": alive, **told}


def _tell(heading: str, result: str, name: str, owner: str, data: dict, *, changed: bool) -> dict:
    """Send the operator one message: ``notification``, and a ``warning`` if it did not go out.

    A call that left the Run's state as it was, and would only repeat the last
    message about it, sends none: asking a stuck strategy again and again is one
    message. A state that did change is always told.
    """
    outcome = (heading, result)
    if not changed and _told.get(data["run_id"]) == outcome:
        return {"notification": {"sent": False, "reason": "The operator was told this already."}}
    notification = notifier.notify(
        f"*{heading}*\n"
        f"Run: {name}\n"
        f'By: {owner}, over "{data["source"]}"\n'
        f"Result: {result}\n"
        f"Time: {datetime.now(IST):%Y-%m-%d %H:%M:%S} IST"
    )
    if notification["sent"]:
        _told[data["run_id"]] = outcome
        return {"notification": notification}
    warning = f"The operator was not told: {notification['reason']}"
    return {"notification": notification, "warning": warning}


@api.route("/", strict_slashes=False)
class RunList(Resource):
    @limiter.limit(API_RATE_LIMIT)
    @_answers(RunListSchema())
    def post(self, owner, data):
        """Every Run: its id, name and state."""
        return run_service.names_and_states(owner)


@api.route("/state", strict_slashes=False)
class RunState(Resource):
    @limiter.limit(API_RATE_LIMIT)
    @_answers(RunRefSchema())
    def post(self, owner, data):
        """One Run's state, and each of its strategies'."""
        return _state(run_service.get(data["run_id"], owner))


@api.route("/start", strict_slashes=False)
class RunStart(Resource):
    @limiter.limit(API_RATE_LIMIT)
    @_answers(RunChangeSchema())
    def post(self, owner, data):
        """Start a Run trading in the Sandbox."""
        return _change("start", owner, data)


@api.route("/pause", strict_slashes=False)
class RunPause(Resource):
    @limiter.limit(API_RATE_LIMIT)
    @_answers(RunChangeSchema())
    def post(self, owner, data):
        """Pause a trading Run. What its accounts hold stays until the square-off."""
        return _change("pause", owner, data)
