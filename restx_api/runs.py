"""External API for Runs: list them, read one's state, start one, pause one.

That is the whole surface, and deliberately. Stop ends a Run for good and the
Kill switch closes everything it holds, so neither is offered to an API key, nor
is creating, editing or deleting a Run: those stay on the Runs pages, with a
person in front of them. Start and Pause undo each other.

Every rule is services/run_service.py's, the same functions the Runs pages call.
What this layer adds: the key, only the fields a caller needs (never an account's
key or a strategy's settings), and one message to the operator for each change.

A state that could not be read is an error naming itself ``unavailable``. It is
never an empty list or a Run that looks stopped.
"""

import os
from datetime import datetime

import pytz
from flask import jsonify, make_response, request
from flask_restx import Namespace, Resource
from marshmallow import Schema, ValidationError, fields, validate

from database.auth_db import verify_api_key
from limiter import limiter
from services import notifier, run_service
from utils.logging import get_logger

API_RATE_LIMIT = os.getenv("API_RATE_LIMIT", "10 per second")
api = Namespace("runs", description="Runs API: state, start and pause")

logger = get_logger(__name__)

IST = pytz.timezone("Asia/Kolkata")

INVALID_KEY = "Invalid openalgo apikey"
UNREADABLE = "The Runs could not be read just now, so their state is not known. Try again."
#: The change is saved before the day is opened or the strategies are held, so a
#: failure can leave it half done: never said to have changed nothing.
NOT_DONE = (
    "That did not finish, and part of it may have been done. Read the Run's state "
    "before trying again."
)


class RunListSchema(Schema):
    apikey = fields.Str(required=True, validate=validate.Length(min=1, max=256))


class RunRefSchema(RunListSchema):
    run_id = fields.Int(strict=True, required=True, validate=validate.Range(min=1))


class RunActionSchema(RunRefSchema):
    #: What asked, for the operator's message. One plain line, so it cannot pass
    #: for another line of that message.
    source = fields.Str(load_default="API", validate=validate.Regexp(r"[\w .-]{1,60}\Z"))


def _reply(code: int, **body):
    return make_response(jsonify(body), code)


def _refuse(code: int, message, **extra):
    return _reply(code, status="error", message=message, **extra)


def _handle(schema: Schema, work, failed: str):
    """Check the body and the key, do ``work(owner, data)`` and answer for how it went."""
    try:
        data = schema.load(request.get_json(silent=True) or {})
    except ValidationError as e:
        return _refuse(400, e.messages, error_type="invalid")
    owner = verify_api_key(data.pop("apikey"))
    if owner is None:
        return _refuse(403, INVALID_KEY, error_type="invalid_key")
    try:
        return _reply(200, status="success", data=work(owner, data))
    except run_service.RunNotFound as e:
        return _refuse(404, str(e), error_type="not_found")
    except run_service.RunUnchanged as e:
        return _refuse(409, str(e), error_type="unchanged")
    except run_service.RunError as e:
        return _refuse(400, str(e), error_type="refused")
    except Exception:
        logger.exception("Runs API: a request failed")
        return _refuse(503, failed, error_type="unavailable")


def _summary(run: dict) -> dict:
    return {"id": run["id"], "name": run["name"], "state": run["status"]}


def _state(run: dict) -> dict:
    """A Run's state. Fields are picked, so one added to run_service.get stays private."""
    return {
        **_summary(run),
        "execution": run["version"]["execution"],
        "strategies": [
            {
                "label": member["label"],
                # Only a direct member is a process of the Run's own with a state to read.
                **(
                    {"state": member["state"], "message": member["state_message"]}
                    if "state" in member
                    else {}
                ),
            }
            for member in run["version"]["members"]
        ],
    }


def _change(work, done: str):
    """Start or pause, then tell the operator once. A change that raised tells nobody."""

    def change(owner: str, data: dict) -> dict:
        run = work(data["run_id"], owner)
        alive = run.get("did_not_stop") or []
        result = run["status"] + (f", but {', '.join(alive)} did not stop" if alive else "")
        notification = notifier.notify(
            f"*Run {done}*\n"
            f"Run: {run['name']}\n"
            f"By: {owner}, over {data['source']}\n"
            f"Result: {result}\n"
            f"Time: {datetime.now(IST):%Y-%m-%d %H:%M:%S} IST"
        )
        answer = {**_state(run), "did_not_stop": alive, "notification": notification}
        if not notification["sent"]:
            answer["warning"] = (
                f"{run['name']} was {done}, but the message telling the operator did not go "
                f"out: {notification['reason']}"
            )
        return answer

    return _handle(RunActionSchema(), change, NOT_DONE)


@api.route("/", strict_slashes=False)
class RunList(Resource):
    @limiter.limit(API_RATE_LIMIT)
    def post(self):
        """Every Run: its id, name and state."""
        return _handle(
            RunListSchema(),
            lambda owner, _data: [_summary(run) for run in run_service.list_runs(owner)],
            UNREADABLE,
        )


@api.route("/state", strict_slashes=False)
class RunState(Resource):
    @limiter.limit(API_RATE_LIMIT)
    def post(self):
        """One Run's state, and each of its strategies'."""
        return _handle(
            RunRefSchema(),
            lambda owner, data: _state(run_service.get(data["run_id"], owner)),
            UNREADABLE,
        )


@api.route("/start", strict_slashes=False)
class RunStart(Resource):
    @limiter.limit(API_RATE_LIMIT)
    def post(self):
        """Start a Run trading in the Sandbox."""
        return _change(run_service.start_once, "started")


@api.route("/pause", strict_slashes=False)
class RunPause(Resource):
    @limiter.limit(API_RATE_LIMIT)
    def post(self):
        """Pause a trading Run. What its accounts hold stays until the square-off."""
        return _change(run_service.pause_once, "paused")
