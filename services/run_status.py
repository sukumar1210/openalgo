"""What an algo-trading runtime says about its own health, read from the file it writes.

algo-trading writes ``paper_data/runs_status/<ALGO_PAPER_RUN>.json`` atomically:
every 60 seconds and on every stage change while a session runs, and once more
when it ends. The contract (fields, limits, what each condition shows) is in
docs/design/63-runs/README.md, "Runtime status".

A runtime is never healthy by default. Anything this module cannot vouch for
reads as unknown: no file, a file too large, cut off or malformed, a report from
the future, or one past its own expiry. A process that is running is not a
session that is healthy, so the file is the only witness, and nothing here
looks at processes.

Stateless and read on request: each call opens one file of at most 4 KB, in a
``with`` block, and keeps nothing.
"""

import json
import re
from datetime import datetime, timedelta
from enum import StrEnum
from pathlib import Path
from zoneinfo import ZoneInfo

from utils.logging import get_logger

logger = get_logger(__name__)

IST = ZoneInfo("Asia/Kolkata")

#: Relative to the working directory: /app/paper_data/runs_status in the
#: container, where algo-trading's paper_data is mounted; absent on a
#: development checkout, where every runtime then reads as unknown.
STATUS_DIR = Path("paper_data") / "runs_status"
#: The ledger names a status file may have, checked before any path is built.
NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")
#: A status file is a few hundred bytes; anything larger is not one.
MAX_BYTES = 4096
#: A final file is valid until 09:17 on the next trading day, about 65 hours
#: over a weekend and longer over a holiday. Past a week it is a writer fault.
MAX_VALIDITY = timedelta(days=7)
#: The longest message shown; a longer one is cut and ends "...".
MESSAGE_MAX = 200
SCHEMA = 1


class State(StrEnum):
    HEALTHY = "healthy"
    WARNING = "warning"
    FAULT = "fault"
    UNKNOWN = "unknown"


#: The runtime's own verdict, as the file spells it.
HEALTH = {"ok": State.HEALTHY, "warning": State.WARNING, "fault": State.FAULT}
#: A Run row shows the worst of its members' states, in this order.
WORST_FIRST = (State.FAULT, State.WARNING, State.UNKNOWN, State.HEALTHY)
#: Shown with the message, for a runtime that is not healthy.
LABELS = {State.WARNING: "Warning", State.FAULT: "Fault"}

NO_STATUS = "Unknown: no status reported"
REQUIRED = {
    "schema": int,
    "run": str,
    "written_at": str,
    "valid_until": str,
    "health": str,
    "message": str,
}


def read(name: str, now: datetime) -> dict:
    """The status a runtime last reported, as its Run pages show it.

    Args:
        name: The runtime's ledger name (its ``ALGO_PAPER_RUN``).
        now: The current time, with its offset. The reader never reads the clock.

    Returns:
        ``{"state", "message", "as_of"}``: one of the four states, the sentence
        shown, and the report's ``written_at`` (ISO 8601), or None when there is
        no report to date.
    """
    if now.utcoffset() is None:
        raise ValueError("now must carry its offset")
    if not isinstance(name, str) or not NAME.fullmatch(name):
        logger.debug("Run status: %r is not a ledger name", name)
        return _unknown()
    path = STATUS_DIR / f"{name}.json"
    try:
        with path.open("rb") as handle:
            raw = handle.read(MAX_BYTES + 1)
    except OSError as error:
        logger.debug("Run status: %s cannot be read (%s)", path, error)
        return _unknown()
    if len(raw) > MAX_BYTES:
        logger.debug("Run status: %s is larger than %d bytes", path, MAX_BYTES)
        return _unknown()
    try:
        data = json.loads(raw)
    except ValueError:  # cut off mid-write by a killed writer, or not JSON at all
        logger.debug("Run status: %s is not JSON", path)
        return _unknown()
    report = _report(data, name)
    if report is None:
        logger.debug("Run status: %s does not follow the contract", path)
        return _unknown()
    written, valid_until, state, message = report
    as_of = written.isoformat()
    if written > now:
        logger.debug("Run status: %s was written in the future", path)
        return _unknown()
    if valid_until < now or valid_until - written > MAX_VALIDITY:
        return _answer(State.UNKNOWN, f"Unknown: last report {_when(written, now)}", as_of)
    if state is State.HEALTHY:
        return _answer(state, f"Healthy: {message}", as_of)
    since = _time(data.get("since"))
    label = LABELS[state]
    if since is None:
        return _answer(state, f"{label}: {message}", as_of)
    return _answer(state, f"{label} since {_when(since, now)}: {message}", as_of)


def worst(states) -> State | None:
    """The worst of a Run's member states, or None when it has none to show."""
    present = set(states)
    return next((state for state in WORST_FIRST if state in present), None)


def _report(data, name: str):
    """(written_at, valid_until, state, message) if ``data`` follows the contract, else None."""
    if not isinstance(data, dict):
        return None
    for field, kind in REQUIRED.items():
        value = data.get(field)
        # bool is an int to Python, never a schema number to the contract
        if not isinstance(value, kind) or isinstance(value, bool):
            return None
    written = _time(data["written_at"])
    valid_until = _time(data["valid_until"])
    if written is None or valid_until is None:
        return None
    if data["schema"] != SCHEMA or data["run"] != name or data["health"] not in HEALTH:
        return None
    return written, valid_until, HEALTH[data["health"]], _cut(data["message"])


def _time(value) -> datetime | None:
    """An ISO 8601 time with its offset, or None for anything else."""
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.utcoffset() is not None else None


def _when(moment: datetime, now: datetime) -> str:
    """10:15 on today's date in IST, else 8 Dec 15:10."""
    local = moment.astimezone(IST)
    if local.date() == now.astimezone(IST).date():
        return local.strftime("%H:%M")
    return f"{local.day} {local.strftime('%b %H:%M')}"


def _cut(message: str) -> str:
    if len(message) <= MESSAGE_MAX:
        return message
    return message[: MESSAGE_MAX - 3] + "..."


def _answer(state: State, message: str, as_of: str | None = None) -> dict:
    return {"state": state, "message": message, "as_of": as_of}


def _unknown() -> dict:
    return _answer(State.UNKNOWN, NO_STATUS)
