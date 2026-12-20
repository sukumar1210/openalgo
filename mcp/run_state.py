"""Read-only answers about the Runs, from the files OpenAlgo holds, for mcpserver.py.

Ported from algo-trading's ops_mcp/ops_state.py, so an assistant needs one server
and not two. Plain functions over the directory holding OpenAlgo's state, each
given that directory, so a test points them at a copy.

Read-only by construction. SQLite is opened with ``mode=ro``, so a write raises;
nothing here writes a file, runs a process or calls a service. Values under a
key that looks like a secret are redacted.

An unavailable answer is never a value. A source that cannot be read raises
SourceUnavailable, or where only a part is missing that part says
``{"unavailable": why}``. It is never an empty list or a zero. A Run's name is
checked against the database before any path is built from it.

Standard library only, and nothing of the app's: the stdio server is a process
of its own, and importing the app's logging there would rewrite the running
app's log/errors.jsonl. That is why a status file is read here and not through
services/run_status.py, which holds the same contract
(docs/design/63-runs/README.md, "Runtime status").
"""

import json
import os
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from fnmatch import fnmatch
from pathlib import Path
from typing import Any

#: Where the state is, when it is neither this install's own nor on this host's usual path.
STATE_ENV = "OPENALGO_STATE"
HOST_STATE = Path("/srv/data/openalgo")
INSTALL = Path(__file__).resolve().parents[1]
MARKER = Path("db") / "openalgo.db"

RESEARCH_DB = Path("db") / "research.db"
CONFIGS_FILE = Path("strategies") / "strategy_configs.json"
MEMBER_STATE = Path("strategies") / "state"
DEPLOY_STATUS_FILE = Path("paper_data") / "deploy_status.json"
CLOSES_FILE = Path("paper_data") / "d2_closes_1514.csv"
AUDIT_DIRECTORY = "paper_audit"
STATUS_DIRECTORY = "runs_status"
RUN_MEMBER = "run_member"

ROW_CAP = 200
ISO_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
SECRET_KEY = re.compile(r"secret|token|password|passwd|api_?key|totp", re.I)
REDACTED = "<redacted>"
LEDGER_FIELDS = ("session", "status", "gross_bps", "net_costed_bps", "explicit_cost_bps")
AUDIT_FIELDS = (
    "event_type", "seq", "timestamp", "severity", "error_code", "component", "symbol", "detail",
)  # fmt: skip
EVENT_KINDS = ("release_adopted", "member_not_let_in", "day_opened")
ENDED_PREFIX = "TERMINATED_"
STATUS_SCHEMA = 1
STATUS_HEALTH = ("ok", "warning", "fault")
UNIVERSE_READY = "UNIVERSE_READY"
CLOSES_DETAIL_KEYS = ("closes_source", "closes_rejection", "closes_refetched_names")
CLOSES_HEADER_LINES = 4
CLOSES_UNAVAILABLE_PREFIX = "# unavailable="
D2_RUN_PREFIX = "d2"
IST = timezone(timedelta(hours=5, minutes=30))

SETUP_NOT_INCLUDED = (
    "Whether each Run is set up correctly is not checked here. "
    "In algo-trading, `make runs` and `make run-setup` check it."
)
#: Stopping a Run takes its strategies off the host. A file of the same name in
#: paper_data is then from before Runs, and is not this Run's.
NOT_ON_HOST = (
    "None of its strategies is on the strategy host now, so its records cannot be told "
    "from older ones of the same name."
)


class BadArgument(ValueError):
    """An unknown Run or a malformed date: the caller's mistake, never answered with nothing."""


class SourceUnavailable(RuntimeError):
    """A source that could not be read. Carries which, and why."""


def state_root() -> Path:
    """The directory holding db/, strategies/ and paper_data/: /app in the container."""
    explicit = os.environ.get(STATE_ENV, "").strip()
    if explicit:
        return Path(explicit)
    for root in (INSTALL, HOST_STATE):
        if (root / MARKER).is_file():
            return root
    raise SourceUnavailable(
        f"OpenAlgo's state was found in neither {INSTALL} nor {HOST_STATE}. Set {STATE_ENV}."
    )


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: REDACTED if SECRET_KEY.search(str(k)) else redact(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


def capped(rows: list, *, newest_last: bool = False) -> dict:
    """At most ROW_CAP rows, the newest when they end with it, saying when some were left out."""
    kept = rows[-ROW_CAP:] if newest_last else rows[:ROW_CAP]
    return {"rows": kept, "truncated": len(rows) > ROW_CAP, "total": len(rows)}


def open_readonly(root: Path) -> sqlite3.Connection:
    # A short wait: SQLite waits inside C, where a busy eventlet worker cannot be scheduled.
    return sqlite3.connect(f"file:{root / RESEARCH_DB}?mode=ro", uri=True, timeout=0.1)


def _query(root: Path, sql: str, params: tuple = ()) -> list[tuple]:
    try:
        connection = open_readonly(root)
    except sqlite3.Error as error:
        raise SourceUnavailable(f"{root / RESEARCH_DB}: {error}") from error
    try:
        return connection.execute(sql, params).fetchall()
    except sqlite3.Error as error:
        raise SourceUnavailable(f"{root / RESEARCH_DB}: {error}") from error
    finally:
        connection.close()


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        # The first missing directory names a mount the container does not have.
        missing = next(p for p in (*reversed(path.parents), path) if not p.exists())
        raise SourceUnavailable(
            f"no {path.name}: {missing} does not exist on this server"
        ) from error
    except (OSError, ValueError) as error:
        raise SourceUnavailable(f"{path}: {error}") from error


def _read_object(path: Path) -> dict:
    try:
        value = json.loads(_read(path))
    except ValueError as error:
        raise SourceUnavailable(f"{path}: {error}") from error
    if not isinstance(value, dict):
        raise SourceUnavailable(f"{path} is not in the expected form")
    return value


def _read_jsonl(path: Path) -> list[dict]:
    try:
        rows = [json.loads(line) for line in _read(path).splitlines() if line.strip()]
    except ValueError as error:
        raise SourceUnavailable(f"{path}: {error}") from error
    if not all(isinstance(row, dict) for row in rows):
        raise SourceUnavailable(f"{path} is not in the expected form")
    return rows


def _files(directory: Path, pattern: str) -> list[Path]:
    """The matching files, by name; none when there is no such directory.

    Not Path.glob, which answers nothing for a directory it may not read.
    """
    try:
        names = sorted(os.listdir(directory))
    except FileNotFoundError:
        return []
    except OSError as error:
        raise SourceUnavailable(f"{directory}: {error}") from error
    return [directory / name for name in names if fnmatch(name, pattern)]


def _modified(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime, IST).isoformat()


# ---- which Run, and where its strategies keep their records ---------------------------


def _runs(root: Path) -> dict[str, tuple[int, str]]:
    """Every Run's name to its (id, state)."""
    rows = _query(root, "SELECT name, id, status FROM strategy_runs ORDER BY id")
    return {name: (run_id, status) for name, run_id, status in rows}


def _run_id(root: Path, run: str) -> int:
    known = _runs(root)
    if run not in known:
        raise BadArgument(f"There is no Run named {run!r}. The Runs are: {', '.join(known)}.")
    return known[run][0]


def _strategies_of(root: Path, run_id: int) -> list[tuple[str, Path]]:
    """Each strategy of the Run on the host, as (its name, the directory of its records)."""
    found = [
        (str(config.get("name") or host_id), root / MEMBER_STATE / host_id)
        for host_id, config in _read_object(root / CONFIGS_FILE).items()
        if isinstance(config, dict)
        and config.get("kind") == RUN_MEMBER
        and config.get("run_id") == run_id
    ]
    if not found:
        raise SourceUnavailable(NOT_ON_HOST)
    return found


def _records(root: Path, run: str) -> Path:
    """The directory of the one strategy whose ledger and audit trail are this Run's."""
    strategies = _strategies_of(root, _run_id(root, run))
    if len(strategies) > 1:
        names = ", ".join(name for name, _ in strategies)
        raise SourceUnavailable(
            f"{run} has {len(strategies)} strategies ({names}), each with records of its own, "
            "so there is no one ledger or audit trail to show."
        )
    return strategies[0][1]


# ---- the answers ----------------------------------------------------------------------


def runs_status(root: Path, now: datetime | None = None) -> dict:
    """Every Run: its state, and each strategy's own health report and last session."""
    now = now or datetime.now(IST)
    rows = []
    for run, (run_id, state) in _runs(root).items():
        try:
            strategies = [
                {
                    "strategy": name,
                    "status": _part(_status, records, now),
                    "last_session": _part(_last_session, records),
                }
                for name, records in _strategies_of(root, run_id)
            ]
        except SourceUnavailable as error:
            strategies = {"unavailable": str(error)}
        rows.append({"run": run, "state": state, "strategies": strategies})
    return {**capped(rows), "not_included": SETUP_NOT_INCLUDED}


def _part(read, *args) -> Any:
    """One part of an answer, so that a source it lacks does not hide the rest."""
    try:
        return read(*args)
    except SourceUnavailable as error:
        return {"unavailable": str(error)}


def _status(records: Path, now: datetime) -> dict:
    """What the strategy last reported of itself. Never ok unless its report still holds."""
    files = _files(records / STATUS_DIRECTORY, "*.json")
    if not files:
        raise SourceUnavailable(f"no status file in {records / STATUS_DIRECTORY}")
    path = max(files, key=lambda file: file.stat().st_mtime)
    report = _read_object(path)
    try:
        written_at = datetime.fromisoformat(report["written_at"])
        holds = written_at <= now <= datetime.fromisoformat(report["valid_until"])
        health, message = report["health"], report["message"]
    except (KeyError, TypeError, ValueError) as error:
        raise SourceUnavailable(f"{path} is not in the expected form") from error
    if (
        report.get("schema") != STATUS_SCHEMA
        or report.get("run") != path.stem
        or health not in STATUS_HEALTH
    ):
        raise SourceUnavailable(f"{path} is not in the expected form")
    said = {"message": message, "written_at": report["written_at"]}
    if not holds:
        return {
            "health": "unknown",
            "why": "its last report is out of date",
            "last_health": health,
            **said,
        }
    return {"health": health, **said}


def _last_session(records: Path) -> dict | str:
    if not records.is_dir():
        raise SourceUnavailable(f"{records} does not exist on this server")
    logs = _files(records / AUDIT_DIRECTORY, "*.jsonl")
    if not logs:
        return "none yet"
    path = max(logs, key=lambda log: (log.name[:10], log.stat().st_mtime))
    rows = _read_jsonl(path)
    if not rows:
        raise SourceUnavailable(f"{path} is empty")
    stage = str(rows[-1].get("event_type"))
    ended = stage.startswith(ENDED_PREFIX)
    return {
        "day": path.name[:10],
        "stage": stage,
        "ended": ended,
        "error_code": rows[-1].get("error_code") if ended else None,
    }


def run_ledger(root: Path, run: str, last_n: int = 30) -> dict:
    """The Run's latest ledger rows, oldest first."""
    path = _records(root, run) / f"paper_ledger_{run}.jsonl"
    rows = []
    for row in _read_jsonl(path)[-_count(last_n) :]:
        symbol = (row.get("signal") or {}).get("symbol")
        rows.append({**{field: row.get(field) for field in LEDGER_FIELDS}, "symbol": symbol})
    return capped(rows, newest_last=True)


def _count(last_n: int) -> int:
    if last_n < 1:
        raise BadArgument(f"last_n must be at least 1, got {last_n}.")
    return last_n


def run_audit(root: Path, run: str, day: str, events: list[str] | None = None) -> dict:
    """The Run's audit events of one day, in order, all or only the given types."""
    if not ISO_DAY.fullmatch(day):
        raise BadArgument(f"date must be YYYY-MM-DD, got {day!r}.")
    directory = _records(root, run) / AUDIT_DIRECTORY
    files = _files(directory, f"{day}-*.jsonl")
    if not files:
        raise SourceUnavailable(f"no audit file for {run} on {day} in {directory}")
    return capped(
        [
            redact({field: event.get(field) for field in AUDIT_FIELDS})
            for file in files
            for event in _read_jsonl(file)
            if event.get("run") == run and (not events or event.get("event_type") in events)
        ]
    )


def run_events(root: Path, run: str | None = None, last_n: int = 50) -> dict:
    """What OpenAlgo did with the Runs' strategies at each open, newest first."""
    only = "" if run is None else " AND e.run_id = ?"
    chosen = () if run is None else (_run_id(root, run),)
    rows = _query(
        root,
        "SELECT r.name, e.kind, e.detail, e.created_at FROM strategy_run_events e "
        "JOIN strategy_runs r ON r.id = e.run_id "
        f"WHERE e.kind IN ({','.join('?' * len(EVENT_KINDS))}){only} ORDER BY e.id DESC LIMIT ?",
        (*EVENT_KINDS, *chosen, _count(last_n)),
    )
    return capped(
        [
            {"run": name, "kind": kind, "detail": redact(json.loads(detail)), "at": at}
            for name, kind, detail, at in rows
        ]
    )


def deploy_status(root: Path) -> dict:
    """What algo-trading's deploy pipeline last wrote down, and when."""
    path = root / DEPLOY_STATUS_FILE
    return {"deploy": redact(_read_object(path)), "written": _modified(path)}


def snapshot_status(root: Path, today: str | None = None) -> dict:
    """The D2 closes snapshot, and the closes each D2 Run used today."""
    day = today or datetime.now(IST).date().isoformat()
    return {
        "snapshot": _part(_snapshot, root / CLOSES_FILE),
        "day": day,
        "sources_used_today": {
            run: _part(_closes_used, root, run, day)
            for run in _runs(root)
            if run.startswith(D2_RUN_PREFIX)
        },
    }


def _snapshot(path: Path) -> dict:
    text = _read(path)
    header = text.splitlines()[:CLOSES_HEADER_LINES]
    names = next(
        (
            line.removeprefix(CLOSES_UNAVAILABLE_PREFIX).split(",")
            for line in header
            if line.startswith(CLOSES_UNAVAILABLE_PREFIX)
        ),
        [],
    )
    return {
        "exists": True,
        "size_bytes": path.stat().st_size,
        "header": header,
        "modified": _modified(path),
        "unavailable_name_count": sum(bool(name.strip()) for name in names),
    }


def _closes_used(root: Path, run: str, day: str) -> list[dict]:
    events = run_audit(root, run, day, [UNIVERSE_READY])["rows"]
    return [{key: (e["detail"] or {}).get(key) for key in CLOSES_DETAIL_KEYS} for e in events]
