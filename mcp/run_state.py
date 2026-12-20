"""Read-only answers about the Runs, from the files OpenAlgo holds, for mcpserver.py.

Ported from algo-trading's ops_mcp/ops_state.py, so an assistant needs one server
and not two. Each answer is a plain function of the directory holding OpenAlgo's
state, and of the Runs the caller may see, which mcpserver.py asks the Runs API
for: their names are unique to an owner, not to the server.

Read-only by construction. SQLite is opened with ``mode=ro``, so a write raises;
nothing here writes a file, runs a process or calls a service.

An unavailable answer is never a value. A source that cannot be read raises
SourceUnavailable, or where only a part is missing that part says
``{"unavailable": why}``. It is never an empty list or a zero.

Standard library only, and nothing of the app's: the stdio server is a process
of its own, and importing the app's logging there would rewrite the running
app's log/errors.jsonl. A strategy's health is read by services/run_status.py,
the reader the Runs pages use, which keeps to the same rule.
"""

import importlib.util
import json
import os
import re
import sqlite3
from contextlib import suppress
from datetime import datetime
from fnmatch import fnmatch
from functools import cache
from pathlib import Path
from typing import Any, NamedTuple
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")

#: Where the state is, when it is neither this install's own nor on this host's usual path.
STATE_ENV = "OPENALGO_STATE"
HOST_STATE = Path("/srv/data/openalgo")
INSTALL = Path(__file__).resolve().parents[1]
MARKER = Path("db") / "openalgo.db"

RESEARCH_DB = Path("db") / "research.db"
CONFIGS_FILE = Path("strategies") / "strategy_configs.json"
STRATEGY_DIRECTORIES = Path("strategies") / "state"
SHARED_DIRECTORY = Path("paper_data")
DEPLOY_STATUS_FILE = SHARED_DIRECTORY / "deploy_status.json"
CLOSES_FILE = SHARED_DIRECTORY / "d2_closes_1514.csv"
AUDIT_DIRECTORY = "paper_audit"
RUN_MEMBER = "run_member"
#: The setting that names the ledger a strategy writes. Not always the Run's name.
LEDGER_SETTING = "ALGO_PAPER_RUN"
#: Checked before a path is built from one. The same as run_status.NAME.
LEDGER_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")

ROW_CAP = 200
ISO_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
LEDGER_FIELDS = ("session", "status", "gross_bps", "net_costed_bps", "explicit_cost_bps")
AUDIT_FIELDS = (
    "event_type", "seq", "timestamp", "severity", "error_code", "component", "symbol", "detail",
)  # fmt: skip
EVENT_KINDS = ("release_adopted", "member_not_let_in", "day_opened")
ENDED_PREFIX = "TERMINATED_"
UNIVERSE_READY = "UNIVERSE_READY"
CLOSES_DETAIL_KEYS = ("closes_source", "closes_rejection", "closes_refetched_names")
CLOSES_HEADER_LINES = 4
CLOSES_UNAVAILABLE_PREFIX = "# unavailable="
D2_PREFIX = "d2"
D2_ASSUMPTION = f"A Run whose name starts with {D2_PREFIX} is taken to be a D2 Run."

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

#: A name that says its value is a secret, whatever its case and separators. What is
#: told about one is not: token_count, pass_rate, credentials_ok.
SECRET_NAME = (
    r"(?:secret|token|password|passwd|passphrase|pwd|credential|authorization|cookie|pepper"
    r"|totp|(?:api|app|access|private|encryption|signing)[^a-z0-9]?key"
    r"|(?<![a-z0-9])(?:pass|otp|jwt|bearer|salt)(?![a-z0-9]))"
    r"(?!s?[_-](?:count|rate|ok)(?![a-z0-9]))"
)
SECRET_KEY = re.compile(SECRET_NAME, re.I)
#: A value in a text: quoted, to its own closing quote or the line's end when cut, else one word.
#: A quote may be escaped, as in JSON held in a text.
_VALUE = r"""(?:(?P<quote>\\*["'])(?:.*?(?P=quote)|.*)|[^\s"'&]+)"""
#: What a secret follows inside a text. The first group of each is shown, the rest is not.
SECRETS_IN_TEXT = [
    re.compile(pattern, re.I)
    for pattern in (
        r"""(\bcookie[\\"']*\s*[=:]\s*).+""",  # a cookie line holds several values
        rf"""({SECRET_NAME}[\w.-]{{0,64}}[\\"']*\s*(?:=>|[=:])\s*(?:bearer\s+|basic\s+)?){_VALUE}""",
        rf"""((?<![\w-])--[\w-]{{0,64}}{SECRET_NAME}[\w-]{{0,64}}\s+){_VALUE}""",
        rf"""(\bbearer\s+)(?=\S{{16}}|\S*\d){_VALUE}""",  # not "the bearer of bad news"
        r"""(\w://)[^\s/"']+(?=@)""",  # user:password@ in a URL or a database address
        rf"""([?&](?:key|code|sig|signature|session|x-amz-signature)=){_VALUE}""",
    )
]
REDACTED = "<redacted>"

Runs = dict[str, dict]  # a Run's name to its id, name and state, as the Runs API lists them


class BadArgument(ValueError):
    """An unknown Run or a malformed date: the caller's mistake, never answered with nothing."""


class SourceUnavailable(RuntimeError):
    """A source that could not be read. Carries which, and why."""


class Strategy(NamedTuple):
    """One strategy of a Run, as the strategy host has it."""

    name: str
    directory: Path  # where it keeps its records, and nothing else does
    ledger: str | None  # the name it writes them under, or None while that is not known


@cache
def status_reader():
    """services/run_status.py by its path: over stdio the app's packages are not importable.

    On first use and not at import, so that without it only health is unavailable.
    """
    path = INSTALL / "services" / "run_status.py"
    try:
        spec = importlib.util.spec_from_file_location("openalgo_run_status", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except Exception as error:  # whatever is wrong with the file
        raise SourceUnavailable(f"{path} could not be loaded: {error}") from error
    return module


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
    """``value`` without its secrets: those under a telling name, and those written in a text."""
    if isinstance(value, dict):
        return {k: REDACTED if SECRET_KEY.search(str(k)) else redact(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, str):
        for secret in SECRETS_IN_TEXT:
            value = secret.sub(rf"\1{REDACTED}", value)
    return value


def capped(rows: list, *, newest_last: bool = False) -> dict:
    """At most ROW_CAP rows, the newest when they end with it, saying when some were left out."""
    kept = rows[-ROW_CAP:] if newest_last else rows[:ROW_CAP]
    return {"rows": kept, "truncated": len(rows) > ROW_CAP, "total": len(rows)}


# ---- reading a source ------------------------------------------------------------------


def query(root: Path, sql: str, params: tuple = ()) -> list[tuple]:
    path = (root / RESEARCH_DB).absolute()
    try:
        # A short wait: SQLite waits inside C, where a busy eventlet worker cannot be scheduled.
        connection = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=0.1)
        try:
            return connection.execute(sql, params).fetchall()
        finally:
            connection.close()
    except sqlite3.Error as error:
        raise SourceUnavailable(f"{path}: {error}") from error


def _read(path: Path) -> str:
    try:
        if path.exists() and not path.is_file():  # a FIFO would never answer
            raise SourceUnavailable(f"{path} is not a regular file")
        return path.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        # The first missing directory names a mount the container does not have.
        missing = next(p for p in (*reversed(path.parents), path) if not p.exists())
        raise SourceUnavailable(
            f"no {path.name}: {missing} does not exist on this server"
        ) from error
    except (OSError, ValueError) as error:
        raise SourceUnavailable(f"{path}: {error}") from error


def _read_json(path: Path) -> dict:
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
    if not rows or not all(isinstance(row, dict) for row in rows):
        raise SourceUnavailable(f"{path} is empty or not in the expected form")
    return rows


def _or_unavailable(read, *args) -> Any:
    """One part of an answer, so that a source it lacks does not hide the rest."""
    try:
        return read(*args)
    except SourceUnavailable as error:
        return {"unavailable": str(error)}


# ---- which Run, and where its strategies keep their records ----------------------------


def _find(runs: Runs, name: str) -> dict:
    if name not in runs:
        raise BadArgument(f"There is no Run named {name!r}. The Runs are: {', '.join(runs)}.")
    return runs[name]


def _strategies(root: Path, run: dict) -> list[Strategy]:
    """The Run's strategies on the host."""
    found = []
    for host_id, config in _read_json(root / CONFIGS_FILE).items():
        if not isinstance(config, dict) or config.get("kind") != RUN_MEMBER:
            continue
        if config.get("run_id") != run["id"]:
            continue
        directory = root / STRATEGY_DIRECTORIES / host_id
        ledger = (config.get("env") or {}).get(LEDGER_SETTING)
        if not ledger:  # it keeps its script's own name, which its report says
            with suppress(OSError, SourceUnavailable):  # not known then; its health says why
                ledger = status_reader().newest_name(directory)
        found.append(Strategy(str(config.get("name") or host_id), directory, ledger))
    if not found:
        raise SourceUnavailable(NOT_ON_HOST)
    return found


def _only_strategy(root: Path, run: dict) -> Strategy:
    """The one strategy whose ledger and audit trail are this Run's."""
    strategies = _strategies(root, run)
    if len(strategies) > 1:
        names = ", ".join(strategy.name for strategy in strategies)
        raise SourceUnavailable(
            f"{run['name']} has {len(strategies)} strategies ({names}), each with records of its "
            "own, so there is no one ledger or audit trail to show."
        )
    (strategy,) = strategies
    if not LEDGER_NAME.fullmatch(strategy.ledger or ""):
        raise SourceUnavailable(
            f"{strategy.name} sets no usable {LEDGER_SETTING} and no report in "
            f"{strategy.directory} gives one, so the name of its ledger is not known."
        )
    return strategy


def _audit_files(strategy: Strategy, day: str = "*") -> list[Path]:
    """Its audit files, of one day or all; none when it has not kept any.

    Not Path.glob, which answers nothing for a directory it may not read.
    """
    directory = strategy.directory / AUDIT_DIRECTORY
    if not strategy.directory.is_dir():
        raise SourceUnavailable(f"{strategy.directory} does not exist on this server")
    try:
        names = sorted(os.listdir(directory))
    except FileNotFoundError:
        return []
    except OSError as error:
        raise SourceUnavailable(f"{directory}: {error}") from error
    return [directory / name for name in names if fnmatch(name, f"{day}-*.jsonl")]


def _audit_events(strategy: Strategy, files: list[Path]) -> list[dict]:
    """The events in ``files`` the strategy wrote, under its own ledger name. Never none."""
    events = [event for file in files for event in _read_jsonl(file)]
    own = [event for event in events if event.get("run") == strategy.ledger]
    if not own:
        names = ", ".join(str(file) for file in files)
        raise SourceUnavailable(
            f"{names}: {len(events)} events, none of them under the strategy's own ledger name "
            f"({strategy.ledger or 'not known'})"
        )
    return own


# ---- the answers -----------------------------------------------------------------------


def runs_status(root: Path, runs: Runs) -> dict:
    """Every Run: its state, and each strategy's own health report and last session."""
    rows = []
    for run in runs.values():
        strategies = _or_unavailable(_strategies, root, run)
        if isinstance(strategies, list):
            strategies = [
                {
                    "strategy": strategy.name,
                    "health": _or_unavailable(_health, root, strategy),
                    "last_session": _or_unavailable(_last_session, strategy),
                }
                for strategy in strategies
            ]
        rows.append({"run": run["name"], "state": run["state"], "strategies": strategies})
    return {**capped(rows), "not_included": SETUP_NOT_INCLUDED}


def _health(root: Path, strategy: Strategy) -> dict:
    reader = status_reader()
    shared = root / SHARED_DIRECTORY / reader.DIRECTORY_NAME
    return reader.read_strategy(strategy.ledger, datetime.now(IST), strategy.directory, shared)


def _last_session(strategy: Strategy) -> dict | str:
    files = _audit_files(strategy)
    if not files:
        return "none yet"
    newest = max(files, key=lambda file: (file.name[:10], file.stat().st_mtime))
    last = _audit_events(strategy, [newest])[-1]
    stage = str(last.get("event_type"))
    ended = stage.startswith(ENDED_PREFIX)
    return {
        "day": newest.name[:10],
        "stage": stage,
        "ended": ended,
        "error_code": last.get("error_code") if ended else None,
    }


def run_ledger(root: Path, runs: Runs, name: str, last_n: int) -> dict:
    """The Run's latest ledger rows, oldest first."""
    _at_least_one(last_n)
    strategy = _only_strategy(root, _find(runs, name))
    rows = _read_jsonl(strategy.directory / f"paper_ledger_{strategy.ledger}.jsonl")[-last_n:]
    return capped(
        [
            {
                **{field: row.get(field) for field in LEDGER_FIELDS},
                "symbol": (row.get("signal") or {}).get("symbol"),
            }
            for row in rows
        ],
        newest_last=True,
    )


def run_audit(root: Path, runs: Runs, name: str, day: str, types: list[str] | None = None) -> dict:
    """The Run's audit events of one day, in order, all or only the given types."""
    if not ISO_DAY.fullmatch(day):
        raise BadArgument(f"date must be YYYY-MM-DD, got {day!r}.")
    strategy = _only_strategy(root, _find(runs, name))
    files = _audit_files(strategy, day)
    if not files:
        raise SourceUnavailable(
            f"no audit file for {name} on {day} in {strategy.directory / AUDIT_DIRECTORY}"
        )
    return capped(
        [
            {field: event.get(field) for field in AUDIT_FIELDS}
            for event in _audit_events(strategy, files)
            if not types or event.get("event_type") in types
        ]
    )


def run_events(root: Path, runs: Runs, name: str | None, last_n: int) -> dict:
    """What OpenAlgo did with the Runs' strategies at each open, newest first."""
    _at_least_one(last_n)
    chosen = runs.values() if name is None else [_find(runs, name)]
    asked = {run["id"]: run["name"] for run in chosen}
    rows = query(
        root,
        "SELECT run_id, kind, detail, created_at FROM strategy_run_events "
        f"WHERE kind IN ({','.join('?' * len(EVENT_KINDS))}) "
        f"AND run_id IN ({','.join('?' * len(asked))}) ORDER BY id DESC LIMIT ?",
        (*EVENT_KINDS, *asked, last_n),
    )
    return capped(
        [
            {"run": asked[run_id], "kind": kind, "detail": json.loads(detail), "at": at}
            for run_id, kind, detail, at in rows
        ]
    )


def _at_least_one(last_n: int) -> None:
    if last_n < 1:
        raise BadArgument(f"last_n must be at least 1, got {last_n}.")


def deploy_status(root: Path) -> dict:
    """What algo-trading's deploy pipeline last wrote down, its own time included."""
    return {"deploy": _read_json(root / DEPLOY_STATUS_FILE)}


def snapshot_status(root: Path, runs: Runs) -> dict:
    """The D2 closes snapshot, and the closes each D2 Run used today."""
    today = datetime.now(IST).date().isoformat()
    return {
        "snapshot": _or_unavailable(_snapshot, root / CLOSES_FILE),
        "day": today,
        "sources_used_today": {
            name: _or_unavailable(_closes_used, root, runs, name, today)
            for name in runs
            if name.startswith(D2_PREFIX)
        },
        "assumed": D2_ASSUMPTION,
    }


def _snapshot(path: Path) -> dict:
    header = _read(path).splitlines()[:CLOSES_HEADER_LINES]
    without_close = [
        name
        for line in header
        if line.startswith(CLOSES_UNAVAILABLE_PREFIX)
        for name in line.removeprefix(CLOSES_UNAVAILABLE_PREFIX).split(",")
        if name.strip()
    ]
    written = path.stat()
    return {
        "exists": True,
        "size_bytes": written.st_size,
        "header": header,
        "modified": datetime.fromtimestamp(written.st_mtime, IST).isoformat(),
        "unavailable_name_count": len(without_close),
    }


def _closes_used(root: Path, runs: Runs, name: str, day: str) -> list[dict]:
    events = run_audit(root, runs, name, day, [UNIVERSE_READY])["rows"]
    if not events:
        raise SourceUnavailable(f"{name} has no {UNIVERSE_READY} event on {day}")
    details = [event["detail"] or {} for event in events]
    return [{key: detail.get(key) for key in CLOSES_DETAIL_KEYS} for detail in details]
