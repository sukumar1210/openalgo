"""What an algo-trading runtime says about its own health, read from the file it writes.

algo-trading writes ``runs_status/<ALGO_PAPER_RUN>.json`` as its session's stage
changes and once more when the session ends, replacing the file whole
(``os.replace``): in the strategy's own state directory for a strategy in a Run,
else in ``paper_data``. The contract (fields, limits, what each condition
shows) is in docs/design/63-runs/README.md, "Runtime status".

A runtime is never healthy by default. Anything this module cannot vouch for
reads as unknown, with the reason: no file, a file that cannot be read, is too
large or malformed, a schema this reader does not know, a file naming another
run, a report from the future, one past its own expiry, and one claiming to be
valid for more than a week. A process that is running is not a session that is
healthy, so the file is the only witness, and nothing here looks at processes.

Read on request: each call opens one regular file of at most 4 KB and keeps
nothing but which causes it has already warned about. One bad file never
raises: the Runs pages read every member's file on each refresh.
"""

import json
import logging
import os
import re
import stat
import threading
import time
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from zoneinfo import ZoneInfo

#: The standard library's, which is what utils.logging.get_logger returns here.
#: The stdio MCP server loads this file into a process of its own, and importing
#: utils.logging there would rewrite the running app's log/errors.jsonl. So this
#: module imports nothing of the app's.
logger = logging.getLogger("services.run_status")

IST = ZoneInfo("Asia/Kolkata")

DIRECTORY_NAME = "runs_status"
#: The shared one, relative to the working directory: /app/paper_data/runs_status
#: in the container, where algo-trading's paper_data is mounted; absent on a
#: development checkout, where every runtime without its own reads as unknown.
STATUS_DIR = Path("paper_data") / DIRECTORY_NAME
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


class Reason(StrEnum):
    """Why a runtime reads as it does. Each unknown has its own."""

    REPORTED = "reported"  # a valid, current report: the state is the runtime's own
    ABSENT = "absent"
    UNREADABLE = "unreadable"
    TOO_LARGE = "too_large"
    MALFORMED = "malformed"
    WRONG_SCHEMA = "wrong_schema"
    RUN_MISMATCH = "run_mismatch"
    FUTURE = "future"
    LATE = "late"
    OVER_LONG = "over_long"


#: What a trader reads for each unknown. LATE carries the report's time instead.
UNKNOWN_TEXT = {
    Reason.ABSENT: "Unknown: no status reported",
    Reason.UNREADABLE: "Unknown: the status file could not be read",
    Reason.TOO_LARGE: "Unknown: the status file is not in the expected form",
    Reason.MALFORMED: "Unknown: the status file is not in the expected form",
    Reason.WRONG_SCHEMA: "Unknown: the status file is in a format this OpenAlgo does not read",
    Reason.RUN_MISMATCH: "Unknown: the status file names a different run",
    Reason.FUTURE: "Unknown: the status file is dated later than now",
    Reason.OVER_LONG: "Unknown: the status file claims to be valid for more than a week",
}


class Source(StrEnum):
    """Which directory a strategy's report was read from."""

    OWN = "own"
    SHARED = "shared"


#: The runtime's own verdict, as the file spells it. "unknown" is never one.
HEALTH = {"ok": State.HEALTHY, "warning": State.WARNING, "fault": State.FAULT}
#: A Run row shows the worst of its members' states, in this order.
WORST_FIRST = (State.FAULT, State.WARNING, State.UNKNOWN, State.HEALTHY)
LABELS = {State.HEALTHY: "Healthy", State.WARNING: "Warning", State.FAULT: "Fault"}

REQUIRED = {
    "schema": int,
    "run": str,
    "written_at": str,
    "valid_until": str,
    "health": str,
    "message": str,
}

#: Characters a message never shows: controls (NUL and ESC included), and the
#: bidirectional overrides and isolates that can make text read backwards.
_HIDDEN = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|[\x00-\x1f\x7f-\x9f‪-‮⁦-⁩]")
_SPACES = re.compile(r"\s+")

#: Each (name, reason) is warned about once an hour, not on every refresh. One
#: entry for each, so it stays as small as the list of ledgers.
WARN_AGAIN_SECONDS = 3600
_warned_at: dict[tuple[str, Reason], float] = {}
_warned_lock = threading.Lock()
#: Causes that are expected and say nothing about a fault.
_QUIET = {Reason.REPORTED, Reason.ABSENT, Reason.LATE}


def read_strategy(
    name: str | None, now: datetime, state_dir: Path, shared: Path | None = None
) -> dict:
    """The status of a strategy in a Run, and where it was read from.

    Its own directory first. The shared one is asked only when there is no file
    in its own, for a strategy whose algo-trading release still writes there. A
    directory of its own that cannot be read, or a file in it that cannot be
    vouched for, reads as unknown and is never a reason to look elsewhere.

    Args:
        name: Its ledger name, or None when it keeps its script's own. Its
            directory is its alone, so the newest file there is then its report.
        now: The current time, with its offset.
        state_dir: Its own state directory, whether or not it is there yet.
        shared: The shared directory. STATUS_DIR when omitted.

    Returns:
        What ``read`` returns, with ``source``: a Source, or None with no report.
    """
    try:
        ledger = name or newest_name(state_dir)
    except OSError as error:
        return {**_unknown(state_dir.name, Reason.UNREADABLE, str(error)), "source": Source.OWN}
    if ledger is None:
        return {**_unknown(ledger, Reason.ABSENT), "source": None}
    answer = read(ledger, now, state_dir / DIRECTORY_NAME)
    if answer["reason"] is not Reason.ABSENT:
        return {**answer, "source": Source.OWN}
    answer = read(ledger, now, shared)
    found = answer["reason"] is not Reason.ABSENT
    return {**answer, "source": Source.SHARED if found else None}


def newest_name(state_dir: Path) -> str | None:
    """The ledger name of the newest report in a strategy's own directory, or None without one.

    Of two written at the same moment, the later by name. Raises OSError when
    the directory is there and cannot be listed.
    """
    try:
        files = list((state_dir / DIRECTORY_NAME).iterdir())
    except FileNotFoundError:
        return None
    written = []
    for file in files:
        if file.suffix == ".json":
            with suppress(FileNotFoundError):  # a link to nothing is no report
                written.append((file.stat().st_mtime_ns, file.stem))
    return max(written)[1] if written else None


def read(name: str, now: datetime, directory: Path | None = None) -> dict:
    """The status a runtime last reported, as its Run pages show it.

    Args:
        name: The runtime's ledger name (its ``ALGO_PAPER_RUN``).
        now: The current time, with its offset. The reader never reads the clock.
        directory: Where its file is. The shared STATUS_DIR when omitted.

    Returns:
        ``{"state", "reason", "message", "as_of"}``: one of the four states, why
        it is that state, the sentence shown, and the report's ``written_at``
        (ISO 8601), or None when there is no report to date.
    """
    if now.utcoffset() is None:
        raise ValueError("now must carry its offset")
    if not isinstance(name, str) or not NAME.fullmatch(name):
        return _unknown(name, Reason.MALFORMED, "not a ledger name")
    path = (directory or STATUS_DIR) / f"{name}.json"
    try:
        raw = _read_regular(path)
    except FileNotFoundError:
        return _unknown(name, Reason.ABSENT)
    except OSError as error:  # a permission, a directory, a FIFO, a device
        return _unknown(name, Reason.UNREADABLE, str(error))
    if len(raw) > MAX_BYTES:
        return _unknown(name, Reason.TOO_LARGE, f"over {MAX_BYTES} bytes")
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):  # cut, not JSON, not UTF-8, or nested past the limit
        return _unknown(name, Reason.MALFORMED, "not JSON")
    if not isinstance(data, dict) or any(
        not isinstance(data.get(field), kind) or isinstance(data.get(field), bool)
        for field, kind in REQUIRED.items()  # bool is an int to Python, never to the contract
    ):
        return _unknown(name, Reason.MALFORMED, "a field missing or of the wrong type")
    written, valid_until = _time(data["written_at"]), _time(data["valid_until"])
    if written is None or valid_until is None:
        return _unknown(name, Reason.MALFORMED, "a time that cannot be read")
    if data["schema"] != SCHEMA:
        return _unknown(name, Reason.WRONG_SCHEMA, f"schema {data['schema']}")
    if data["run"] != name:
        return _unknown(name, Reason.RUN_MISMATCH, f"run {data['run']!r}")
    if data["health"] not in HEALTH:
        return _unknown(name, Reason.MALFORMED, f"health {data['health']!r}")
    as_of = written.astimezone(IST).isoformat()
    if written > now:
        return _unknown(name, Reason.FUTURE, as_of)
    if valid_until - written > MAX_VALIDITY:
        return _unknown(name, Reason.OVER_LONG, data["valid_until"])
    if valid_until < now:
        return _answer(
            State.UNKNOWN, Reason.LATE, f"Unknown: last report {_when(written, now)}", as_of
        )
    state = HEALTH[data["health"]]
    since = _time(data.get("since"))
    label = LABELS[state]
    if state is not State.HEALTHY and since is not None and since <= written:
        label = f"{label} since {_when(since, now)}"
    message = _clean(data["message"])
    return _answer(state, Reason.REPORTED, f"{label}: {message}" if message else label, as_of)


def worst(states) -> State | None:
    """The worst of a Run's member states, or None when it has none to show."""
    present = set(states)
    return next((state for state in WORST_FIRST if state in present), None)


def _read_regular(path: Path) -> bytes:
    """At most MAX_BYTES + 1 bytes of a regular file; OSError for anything else.

    Opened without blocking and checked before reading, so a FIFO or a device
    put where a status file should be cannot hold a request thread.
    """
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(f"{path} is not a regular file")
        with os.fdopen(fd, "rb") as handle:
            fd = None
            return handle.read(MAX_BYTES + 1)
    finally:
        if fd is not None:
            os.close(fd)


def _time(value) -> datetime | None:
    """An ISO 8601 time with its offset, as UTC, or None for anything else.

    Normalised here so that comparing or showing it can never overflow: a time
    in year 1 with a positive offset, or in year 9999 with a negative one, is
    outside what a datetime can hold in UTC.
    """
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value)
        if moment.utcoffset() is None:
            return None
        return moment.astimezone(UTC)
    except (ValueError, OverflowError):
        return None


def _when(moment: datetime, now: datetime) -> str:
    """10:15 on today's date in IST, else 8 Dec 15:10."""
    local = moment.astimezone(IST)
    if local.date() == now.astimezone(IST).date():
        return local.strftime("%H:%M")
    return f"{local.day} {local.strftime('%b %H:%M')}"


def _clean(message: str) -> str:
    """The message as one line of plain text, cut to MESSAGE_MAX."""
    text = _SPACES.sub(" ", _HIDDEN.sub(" ", message)).strip()
    if len(text) <= MESSAGE_MAX:
        return text
    return text[: MESSAGE_MAX - 3] + "..."


def _answer(state: State, reason: Reason, message: str, as_of: str | None = None) -> dict:
    return {"state": state, "reason": reason, "message": message, "as_of": as_of}


def _unknown(name, reason: Reason, detail: str = "") -> dict:
    if reason not in _QUIET:
        key, seconds = (str(name)[:64], reason), time.monotonic()
        due = False
        with _warned_lock:
            if seconds - _warned_at.get(key, -WARN_AGAIN_SECONDS) >= WARN_AGAIN_SECONDS:
                _warned_at[key] = seconds
                due = True
        if due:
            logger.warning("Run status %s reads unknown: %s (%s)", key[0], reason, detail)
    return _answer(State.UNKNOWN, reason, UNKNOWN_TEXT[reason])
