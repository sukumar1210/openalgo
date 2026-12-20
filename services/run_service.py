"""
Runs: Python strategies trading together in the Sandbox with their own money.

A Run is a scenario: a capital, a mode, a P&L policy, a limit, and members.
Each member is one version of a Python strategy, pinned (Research keeps every
version of a script's file), with its allocation and its configuration.

**One process per configuration.** Members whose configurations are identical
(portfolio/run_capital.fingerprint: the version, schedule, exchange, symbols
and sizing; not the capital) share one *source*. The strategy runs once, as
an entry in the strategy host trading a Sandbox account of its own at a
reference capital, and each member's account follows it
(sandbox/copy_engine.py), scaled to the member's own capital. A source is
shared across Runs too.

**Isolated or shared.** Isolated: each member has its own account, so its
money is its own. Shared: the Run has one account, the members' positions net
in it, and each member's share is read from the orders carrying its name.

**Days.** Before a day's trading every seat's capital is decided by the
policy (portfolio/run_capital.day_open), recorded as the day's rows, then
moved as transfers that carry a reference, so a restart part-way repeats
nothing. Each follow then gets that day's scale and limit. After the
square-off the day is booked from the accounts: closing value, charges, net.

**Edits** add a version that applies from the next trading day; the day that
is trading finishes on the version it started with.

Off unless Sandbox accounts are on (SANDBOX_ACCOUNTS_ENABLED). Members trade
NSE or BSE equity intraday, where the Sandbox's charges and day boundaries are
modelled; other exchanges come later.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import Enum
from itertools import groupby
from pathlib import Path

import pytz

from database import research_db as rdb
from portfolio import run_capital as rc
from services import run_release, run_release_known
from utils.keyed_locks import KeyedLocks
from utils.logging import get_logger

logger = get_logger(__name__)

IST = pytz.timezone("Asia/Kolkata")

MODES = ("isolated", "shared")
EXCHANGES = ("NSE", "BSE")
#: The least capital a source trades: members then scale down from it, and a
#: source too small to buy one share of something a member could afford
#: would leave that member out.
REFERENCE_FLOOR = 10_000_000.0
SHARED_SEAT = "run"
#: When the day's open and close run (services/research_sandbox_service.py
#: schedules them): before the 09:15 open, and after the 15:15 square-off.
OPEN_TIME = (9, 5)
CLOSE_TIME = (15, 40)


class RunError(ValueError):
    """A Run request refused, said so a trader can fix it."""


class RunNotFound(RunError):
    """This owner has no Run with that id."""


class RunUnchanged(RunError):
    """An action that would change nothing: the Run is already where it leads."""


#: How a Run's members trade. copy: each configuration runs once as a source
#: and its fills are copied into the members' accounts, scaled. direct: each
#: member runs as a host entry of its own and trades the Run's account itself,
#: with that account's key (docs/design/63-runs/README.md, "Direct Runs").
COPY, DIRECT = "copy", "direct"
EXECUTIONS = (COPY, DIRECT)


class DayOpen(Enum):
    """What one call of open_day did with the day."""

    NONE = "none"  # nothing: the Run is not active, or the day is not a trading day
    RECORDED = "recorded"  # this call recorded the day's rows
    ALREADY = "already"  # the rows were recorded earlier: a repeat call (catch-up, resume)


#: A direct member trades from the session's open: a scheduled start fires once
#: a day, the host starts an entry let in late only inside the 09:15-15:30
#: session, and the 09:05 open may run five minutes late (its misfire grace).
MEMBER_START_FLOOR = "09:15"
#: The session's close. A stop after the 15:15 square-off leaves a runtime the
#: minutes it needs to record its exits.
MEMBER_STOP_CEILING = "15:30"
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri")
HHMM = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d")
#: The setting that names an algo-trading runtime's ledger and its status file.
LEDGER_SETTING = "ALGO_PAPER_RUN"
#: The ledger names the status reader accepts (services/run_status.NAME).
LEDGER_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")
#: More than any Sandbox Run could hold: 10,000 crore. A value past it is a typo or worse.
MAX_CAPITAL = 1e11
MEMBER_ID_PREFIX = "mbr_"

#: One holder at a time per Run for letting its members in and holding them:
#: a Pause, Kill switch or Stop waits for an open that is letting members in,
#: and the other way round. Reentrant, so an action taken from inside the open
#: on the same thread goes through instead of waiting on itself.
_member_locks = KeyedLocks(reentrant=True, name="run-members")


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #


def _today() -> date:
    return datetime.now(IST).date()


def _session():
    return rdb.db_session


def _is_trading_day(day: date) -> bool:
    from database.market_calendar_db import is_market_holiday

    return not is_market_holiday(day, "NSE")


def _next_trading_day(day: date) -> date:
    candidate = day + timedelta(days=1)
    for _ in range(14):
        if _is_trading_day(candidate):
            return candidate
        candidate += timedelta(days=1)
    return candidate


def _seat(script_id: str, label: str) -> str:
    return hashlib.sha256(f"{script_id}\n{label}".encode()).hexdigest()[:16]


def _event(run_id: int, kind: str, **detail) -> None:
    _session().add(rdb.StrategyRunEvent(run_id=run_id, kind=kind, detail=detail))


def _run(run_id: int, owner: str) -> rdb.StrategyRun:
    run = _session().get(rdb.StrategyRun, run_id)
    if run is None or run.owner != owner:
        raise RunNotFound("That Run does not exist.")
    return run


def _versions(run_id: int) -> list:
    return (
        _session()
        .query(rdb.StrategyRunVersion)
        .filter_by(run_id=run_id)
        .order_by(rdb.StrategyRunVersion.number)
        .all()
    )


def version_in_force(run_id: int, day: date):
    """The version a Run trades on ``day``: the newest that applies by then."""
    chosen = None
    for version in _versions(run_id):
        if version.effective_from <= day.isoformat():
            chosen = version
    return chosen


def sim_definition(version):
    """A version as portfolio/run_sim takes it: each member copying its configuration's source."""
    from portfolio import run_sim

    return run_sim.RunDefinition(
        capital=version.capital,
        mode=version.mode,
        policy=version.policy,
        limit=version.limit,
        members=tuple(
            run_sim.Member(
                m.seat,
                m.label,
                m.fingerprint,
                m.allocation_kind,
                m.allocation_value,
                m.sizing,
                m.order_name,
            )
            for m in _members(version)
        ),
        loss_limit_pct=version.loss_limit_pct,
    )


def _members(version) -> list:
    return (
        _session()
        .query(rdb.StrategyRunMember)
        .filter_by(version_id=version.id)
        .order_by(rdb.StrategyRunMember.id)
        .all()
    )


# --------------------------------------------------------------------------- #
# Defining a Run
# --------------------------------------------------------------------------- #


def _member_schedule(label: str, asked, config: dict) -> dict:
    """A direct member's own schedule, checked: a field not given is the library entry's."""
    if asked is None:
        asked = {}
    if not isinstance(asked, dict):
        raise RunError(f"Give {label} a schedule: a start, a stop and its days.")
    start = asked.get("start", config.get("schedule_start"))
    stop = asked.get("stop", config.get("schedule_stop"))
    days = asked.get("days", config.get("schedule_days"))
    if not isinstance(start, str) or not HHMM.fullmatch(start):
        raise RunError(f"Give {label} a start time as HH:MM, for example 09:15.")
    if start < MEMBER_START_FLOOR:
        raise RunError(
            f"Start {label} at 09:15 or later. A Run's strategies trade from the session's "
            "open at 09:15, after the Run has opened for the day."
        )
    if not isinstance(stop, str) or not HHMM.fullmatch(stop) or stop > MEMBER_STOP_CEILING:
        raise RunError(f"Give {label} a stop time, 15:30 or earlier.")
    if stop <= start:
        raise RunError(f"Stop {label} after its start time.")
    if not isinstance(days, (list, tuple)) or not all(isinstance(d, str) for d in days):
        raise RunError(f"Pick at least one day from Monday to Friday for {label}.")
    chosen = {d.lower()[:3] for d in days}
    if not chosen or not chosen <= set(WEEKDAYS):
        raise RunError(f"Pick at least one day from Monday to Friday for {label}.")
    return {"start": start, "stop": stop, "days": [d for d in WEEKDAYS if d in chosen]}


def _member_env(label: str, asked) -> dict:
    """A direct member's settings, checked by the rules every strategy setting is."""
    from blueprints.python_strategy import _setting_refusal

    if asked is None:
        return {}
    if not isinstance(asked, dict):
        raise RunError(f"{label}: its settings could not be read. Set them again.")
    for setting, value in asked.items():
        refusal = _setting_refusal(setting, value)
        if refusal:
            raise RunError(f"{label}: {refusal}")
    ledger = asked.get(LEDGER_SETTING)
    if ledger is not None and not LEDGER_NAME.fullmatch(ledger):
        raise RunError(
            f"{label}: {LEDGER_SETTING} may use only letters, digits, _ and -, up to 64 characters."
        )
    return dict(asked)


def _ledger(settings: dict) -> str | None:
    """The ledger a launcher member writes: its own ALGO_PAPER_RUN, else the one in .env.

    None for a plain script, which never reads it.
    """
    if not settings.get("launcher"):
        return None
    return (settings.get("env") or {}).get(LEDGER_SETTING) or os.environ.get(LEDGER_SETTING)


def _ledger_refusal(owner: str, run_id, frozen: list[dict]) -> str | None:
    """Two launcher members on one ledger: within this Run, or with a direct Run not stopped."""
    mine: dict[str, str] = {}
    for member in frozen:
        ledger = _ledger(member["settings"])
        if ledger is None:
            continue
        if not LEDGER_NAME.fullmatch(ledger):
            return (
                f"{member['label']}: {LEDGER_SETTING} may use only letters, digits, _ and -, "
                "up to 64 characters."
            )
        if ledger in mine:
            return (
                f"{member['label']} would write to the ledger {ledger}, which {mine[ledger]} in "
                f"this Run already writes to. Give this one a different {LEDGER_SETTING}."
            )
        mine[ledger] = member["label"]
    if not mine:
        return None
    today = _today().isoformat()
    others = (
        _session()
        .query(rdb.StrategyRun)
        .filter(rdb.StrategyRun.owner == owner, rdb.StrategyRun.status != "stopped")
    )
    for other in others:
        if other.id == run_id:
            continue
        in_force = version_in_force(other.id, _today())
        # The version trading now and any still to come; an older one writes nothing.
        live = [v for v in _versions(other.id) if v is in_force or v.effective_from > today]
        for version in live:
            if version.execution != DIRECT:
                continue
            for m in _members(version):
                ledger = _ledger(m.settings or {})
                if ledger in mine:
                    return (
                        f"{mine[ledger]} would write to the ledger {ledger}, which {m.label} in "
                        f"the Run {other.name} already writes to. Give this one a different "
                        f"{LEDGER_SETTING}."
                    )
    return None


def _equal_shares(capital: float, count: int) -> list[float]:
    """A Shared direct Run's fixed shares: equal to the paisa, adding up to its capital exactly."""
    whole = Decimal(str(capital)).quantize(Decimal("0.01"))
    share = (whole / count).quantize(Decimal("0.01"), rounding="ROUND_DOWN")
    return [float(share)] * (count - 1) + [float(whole - share * (count - 1))]


def _definition(
    owner: str,
    name: str,
    capital,
    mode,
    policy,
    limit,
    members,
    loss_limit_pct,
    execution=COPY,
    run_id=None,
):
    """Check a Run's definition and freeze each member's configuration.

    Returns the name, capital, loss limit, members, P&L policy and limit as they
    are stored. A direct Run keeps its results and has no limit, sizing or copy settings:
    whatever the request sent for them is replaced before they are checked
    (docs/design/63-runs/README.md, "Direct Runs").
    """
    from services.research_hosted_service import (
        _host_configs,
        _latest_version,
        follow,
        version_copy,
    )
    from services.symbol_list_service import get_list

    execution = execution or COPY
    if execution not in EXECUTIONS:
        raise RunError("Choose Direct or Copied.")
    direct = execution == DIRECT
    if direct:
        policy = "own" if mode == "isolated" else "pooled"
        limit = "capital"

    name = (name or "").strip()
    if not name or len(name) > 60:
        raise RunError("Give the Run a name of up to 60 characters.")
    try:
        capital = float(capital)
    except (TypeError, ValueError):
        capital = 0.0
    if not math.isfinite(capital) or capital <= 0:
        raise RunError("Give the Run some capital, as an amount in rupees.")
    if capital > MAX_CAPITAL:
        raise RunError("Give the Run a capital of at most 10,000 crore.")
    if mode not in MODES:
        raise RunError("Choose Isolated or Shared.")
    if policy not in rc.POLICIES:
        raise RunError("Choose what happens to each day's profit and loss.")
    if mode == "shared" and policy == "own":
        raise RunError(
            "In a shared Run the members trade one account, so their results cannot be kept "
            "apart. Choose Reset daily or Pooled, or make the Run Isolated."
        )
    if limit not in rc.LIMITS:
        raise RunError("Choose how the members' exposure limit is set.")
    if loss_limit_pct is not None:
        try:
            loss_limit_pct = float(loss_limit_pct)
        except (TypeError, ValueError):
            loss_limit_pct = 0.0
        if not 0 < loss_limit_pct <= 100:
            raise RunError("A daily loss limit is a percentage between 0 and 100.")
    if not members:
        raise RunError("Add at least one strategy to the Run.")

    hosted = _host_configs()
    frozen, seats, labels = [], set(), set()
    session = _session()
    shares = _equal_shares(capital, len(members)) if direct and mode == "shared" else None
    for index, raw in enumerate(members):
        if direct:
            raw = {**raw, "sizing": "self", "capital_dependent": False}
            if shares is not None:
                raw.update(allocation_kind="fixed", allocation_value=shares[index])
        script_id = raw.get("script_id")
        config = hosted.get(script_id)
        if config is None:
            raise RunError("A strategy in this Run no longer exists at Python Strategies.")
        label = (raw.get("label") or config.get("name") or script_id).strip()[:60]
        seat = _seat(script_id, label)
        if direct and label in labels:
            raise RunError(f"Two strategies in this Run are named {label}. Give each its own name.")
        if seat in seats:
            raise RunError(f"{label} is in the Run twice. Give the second one another label.")
        seats.add(seat)
        labels.add(label)
        exchange = (config.get("exchange") or "NSE").upper()
        if exchange not in EXCHANGES:
            raise RunError(f"{label} trades {exchange}. Runs take NSE and BSE strategies for now.")
        if direct:
            schedule = _member_schedule(label, raw.get("schedule"), config)
        elif not config.get("schedule_start"):
            raise RunError(f"Give {label} a schedule on its Schedule tab first.")
        else:
            schedule = {
                "start": config["schedule_start"],
                "stop": config.get("schedule_stop"),
                "days": [d.lower()[:3] for d in config.get("schedule_days") or []],
            }
        kind = raw.get("allocation_kind")
        try:
            value = float(raw.get("allocation_value"))
        except (TypeError, ValueError):
            value = 0.0
        if not math.isfinite(value) or value > MAX_CAPITAL:
            value = 0.0
        if kind not in ("fixed", "percent") or value <= 0:
            raise RunError(f"Give {label} an allocation: an amount, or a share of the Run.")
        sizing = raw.get("sizing") or "platform"
        if sizing not in rc.SIZINGS:
            raise RunError(f"Choose how {label} is sized.")
        link = follow(session, script_id, config)
        version = _latest_version(session, link.strategy_id) if link else None
        if version is None:
            raise RunError(f"{label}'s script file could not be read.")
        chosen = get_list(config.get("symbol_list"))
        settings = {
            "exchange": exchange,
            "schedule": schedule,
            "symbols": list(chosen["symbols"]) if chosen else [],
            "script_name": config.get("name") or script_id,
            "file_name": version.dist_name,
            "code_hash": version.code_hash,
        }
        if direct:
            settings["env"] = _member_env(label, raw.get("env"))
            settings["launcher"] = bool(version.dist_version)
        if version.dist_version:
            settings["identity"] = _identity(
                version_copy(settings["code_hash"], settings["file_name"])
            )
        allocated = rc.allocation(capital, kind, value)
        dependent = bool(raw.get("capital_dependent"))
        fingerprint = rc.fingerprint(
            version.version_hash,
            exchange=exchange,
            schedule=settings["schedule"],
            symbols=settings["symbols"],
            settings={},
            sizing=sizing,
            capital_dependent=dependent,
            capital=allocated,
        )
        frozen.append(
            {
                "seat": seat,
                "label": label,
                "script_id": script_id,
                "strategy_version_id": version.id,
                "allocation_kind": kind,
                "allocation_value": value,
                "sizing": sizing,
                "capital_dependent": int(dependent),
                "settings": settings,
                "fingerprint": fingerprint,
                "order_name": label if direct else f"{name} / {label}"[:100],
            }
        )
    if direct:
        refusal = _ledger_refusal(owner, run_id, frozen)
        if refusal:
            raise RunError(refusal)
    return name, capital, loss_limit_pct, frozen, policy, limit


def _add_version(
    run, effective_from: date, capital, mode, policy, limit, loss_limit_pct, members, execution
):
    number = len(_versions(run.id)) + 1
    version = rdb.StrategyRunVersion(
        run_id=run.id,
        number=number,
        effective_from=effective_from.isoformat(),
        capital=capital,
        mode=mode,
        policy=policy,
        limit=limit,
        loss_limit_pct=loss_limit_pct,
        execution=execution,
    )
    session = _session()
    session.add(version)
    session.flush()
    for member in members:
        session.add(rdb.StrategyRunMember(version_id=version.id, **member))
    return version


def create(
    owner, name, *, capital, mode, policy, limit, members, loss_limit_pct=None, execution=None
) -> dict:
    """Define a Run. It trades once started. Copied unless ``execution`` says direct."""
    from sandbox.accounts import enabled

    if not enabled():
        raise RunError("Runs need Sandbox accounts. Set SANDBOX_ACCOUNTS_ENABLED to true.")
    session = _session()
    execution = execution or COPY
    name, capital, loss_limit_pct, frozen, policy, limit = _definition(
        owner, name, capital, mode, policy, limit, members, loss_limit_pct, execution
    )
    if session.query(rdb.StrategyRun).filter_by(owner=owner, name=name).first():
        raise RunError(f"A Run named {name} already exists.")
    try:
        run = rdb.StrategyRun(owner=owner, name=name, status="draft")
        session.add(run)
        session.flush()
        _add_version(run, _today(), capital, mode, policy, limit, loss_limit_pct, frozen, execution)
        _event(run.id, "created")
        session.commit()
    except Exception:
        session.rollback()
        raise
    return get(run.id, owner)


def edit(
    run_id, owner, *, capital, mode, policy, limit, members, loss_limit_pct=None, execution=None
) -> dict:
    """Change a Run. A draft changes at once; a trading Run from its next trading day."""
    session = _session()
    run = _run(run_id, owner)
    if run.status == "stopped":
        raise RunError("This Run has stopped. Start a new one instead.")
    current = version_in_force(run.id, _today()) or _versions(run.id)[-1]
    if mode != current.mode:
        raise RunError("A Run cannot change between Isolated and Shared. Start a new Run.")
    execution = execution or current.execution
    if execution != current.execution:
        raise RunError("A Run cannot change between Direct and Copied. Create a new Run instead.")
    _name, capital, loss_limit_pct, frozen, policy, limit = _definition(
        owner, run.name, capital, mode, policy, limit, members, loss_limit_pct, execution, run.id
    )
    effective = _today() if run.status == "draft" else _next_trading_day(_today())
    try:
        # A version not yet in force is replaced rather than stacked, unless a
        # backtest tested it: it stays as that backtest's record, and the newer
        # version, numbered after it, is the one that trades.
        for pending in _versions(run.id):
            if pending.effective_from >= effective.isoformat() and run.status != "draft":
                if session.query(rdb.StrategyRunBacktest).filter_by(version_id=pending.id).first():
                    continue
                session.query(rdb.StrategyRunMember).filter_by(version_id=pending.id).delete()
                session.delete(pending)
        session.flush()
        _add_version(
            run, effective, capital, mode, policy, limit, loss_limit_pct, frozen, execution
        )
        _event(run.id, "edited", effective_from=effective.isoformat())
        session.commit()
    except Exception:
        session.rollback()
        raise
    return get(run.id, owner)


# --------------------------------------------------------------------------- #
# Seats, sources and follows
# --------------------------------------------------------------------------- #


def _seats(version, members) -> dict[str, list]:
    """Which members trade in which seat: one each, or all in the Run's one."""
    if version.mode == "shared":
        return {SHARED_SEAT: members}
    return {m.seat: [m] for m in members}


def _account(run, seat: str):
    return _session().query(rdb.StrategyRunAccount).filter_by(run_id=run.id, seat=seat).first()


def _open_account(run, seat: str, label: str, capital: Decimal) -> str:
    from sandbox import accounts

    opened = accounts.create(
        run.owner,
        f"{run.name} / {label}",
        float(capital),
        "run" if seat == SHARED_SEAT else "member",
        run_id=run.id,
    )
    session = _session()
    session.add(rdb.StrategyRunAccount(run_id=run.id, seat=seat, principal=opened["principal"]))
    session.commit()
    return opened["principal"]


def _new_reference(member, allocated) -> float:
    """The capital a new source trades: Rs 1 crore or more, so members scale down
    from it; a strategy whose decisions depend on its capital trades its own."""
    if member.capital_dependent:
        return float(allocated)
    return max(REFERENCE_FLOOR, float(allocated))


def _identity(script: Path) -> dict | None:
    """The launcher's strategy identity in the installed release, or None when it cannot be read."""
    try:
        return run_release.strategy_identity(script)
    except run_release.Unknown as error:
        logger.warning("Runs: the strategy in %s could not be identified: %s", script.name, error)
        return None


def _published_identity(release: str, script: Path) -> dict | None:
    """What a release published before identities were recorded held for this launcher."""
    try:
        launcher = run_release.launcher_name(script)
    except run_release.Unknown:
        return None
    return run_release_known.KNOWN.get(release, {}).get(launcher)


def _release_refusal(run, member) -> str | None:
    """Why a member pinned to a launcher cannot run today: the release changed its strategy.

    A launcher runs whichever algo-trading release is installed. Under another
    release than the member was last let in on, the member takes it, with an
    event, if what services/run_release.py compares is the same there; if that
    changed, or either side is not known, it is refused. Copied and direct Runs refuse alike.
    """
    from research.script_replay import launcher_release
    from services.research_hosted_service import version_copy

    session = _session()
    script = session.get(rdb.ResearchStrategyVersion, member.strategy_version_id)
    if script is None or not script.dist_version:
        return None
    settings = member.settings
    copy = version_copy(settings["code_hash"], settings["file_name"])
    installed = launcher_release(copy)
    # A member is immutable, so what it took since it was defined is in the Run's events.
    pinned, before = script.dist_version, settings.get("identity")
    for event in (
        session.query(rdb.StrategyRunEvent)
        .filter(
            rdb.StrategyRunEvent.run_id == run.id,
            rdb.StrategyRunEvent.kind.in_(("release_recorded", "release_adopted")),
        )
        .order_by(rdb.StrategyRunEvent.id)
    ):
        if event.detail.get("member") == member.id:
            pinned, before = event.detail["release"], event.detail["identity"]
    if installed != pinned and not before:
        before = _published_identity(pinned, copy)
    if installed == pinned and before:
        return None
    now = _identity(copy)
    detail = {
        "member": member.id,
        "seat": member.seat,
        "label": member.label,
        "day": _today().isoformat(),
        "release": installed,
        "identity": now,
    }
    if installed != pinned:
        if before is None:
            why = f"what its strategy was on {pinned} was not recorded"
        elif now is None:
            why = "its strategy there could not be read"
        elif now != before:
            changed = ", ".join(k for k in now if now[k] != before.get(k))
            why = f"its strategy changed ({changed})"
        else:
            _event(run.id, "release_adopted", previous=pinned, **detail)
            session.commit()
            return None
        return (
            f"{member.label} was added to this Run on {pinned}, and {installed} is installed "
            "now. Edit the Run and save it to take the installed release; it trades from the "
            f"next trading day. It was not taken automatically: {why}."
        )
    if now is not None:
        _event(run.id, "release_recorded", **detail)
        session.commit()
    return None


def _ensure_source(run, member, allocated: Decimal) -> rdb.StrategyRunSource:
    """The source trading this member's configuration, started if it was not."""
    import blueprints.python_strategy as host
    from database.auth_db import get_api_key_for_tradingview
    from sandbox import accounts
    from services.research_hosted_service import version_copy

    session = _session()
    source = session.query(rdb.StrategyRunSource).filter_by(fingerprint=member.fingerprint).first()
    settings = member.settings
    refusal = _release_refusal(run, member)
    if refusal:
        raise RunError(refusal)
    if source is None:
        if not get_api_key_for_tradingview(run.owner):
            raise RunError("Generate an API key first: a Run's strategies trade with it.")
        reference = _new_reference(member, allocated)
        name = f"{settings['script_name']} #{member.fingerprint[:6]}"
        opened = accounts.create(
            run.owner,
            f"Source: {name}",
            reference,
            "source",
            fingerprint=member.fingerprint,
        )
        source = rdb.StrategyRunSource(
            fingerprint=member.fingerprint,
            owner=run.owner,
            script_id=member.script_id,
            strategy_version_id=member.strategy_version_id,
            name=name,
            host_id=f"src_{member.fingerprint[:12]}",
            principal=opened["principal"],
            reference_capital=reference,
            settings=settings,
            status="active",
        )
        session.add(source)
        session.commit()
    elif source.status != "active":
        source.status = "active"
        session.commit()
    host.add_source(
        source.host_id,
        name=source.name,
        script_file=version_copy(settings["code_hash"], settings["file_name"]),
        owner=run.owner,
        exchange=settings["exchange"],
        schedule=settings["schedule"],
        symbols=settings["symbols"],
        account_token=source.principal.rsplit("~", 1)[1],
        reference_capital=source.reference_capital,
    )
    return source


def _follow_member(run, version, member, source, principal: str, capital, limit) -> None:
    from sandbox.copy_engine import set_follow

    set_follow(
        source.principal,
        principal,
        member.order_name,
        scale=Decimal(str(capital)) / Decimal(str(source.reference_capital)),
        limit=limit,
        sizing=member.sizing,
        shared=version.mode == "shared",
        run_id=run.id,
        member_id=member.id,
    )


def _stop_following(run, keep: set[tuple[str, str]] | None = None) -> None:
    """Deactivate the Run's follows, except (follower, order name) pairs in ``keep``."""
    from database.sandbox_db import SandboxFollow, db_session

    for follow in SandboxFollow.query.filter_by(run_id=run.id, active=True):
        if keep and (follow.follower, follow.order_name) in keep:
            continue
        follow.active = False
    db_session.commit()


# --------------------------------------------------------------------------- #
# Days
# --------------------------------------------------------------------------- #


def _days(run_id: int, day: date) -> list:
    return (
        _session()
        .query(rdb.StrategyRunDay)
        .filter_by(run_id=run_id, trade_date=day.isoformat())
        .all()
    )


def open_day(run_id: int, day: date) -> DayOpen:
    """Set every seat's capital for ``day`` and point its follows at today's scale.

    Idempotent: the decision is recorded once, as the day's rows, and each
    transfer carries a reference, so running it again repeats nothing. A direct
    Run has no follows: the call that records the day lets its members in.
    """
    from sandbox import accounts

    session = _session()
    run = session.get(rdb.StrategyRun, run_id)
    if run is None or run.status != "active" or not _is_trading_day(day):
        return DayOpen.NONE
    version = version_in_force(run.id, day)
    direct = version.execution == DIRECT
    members = _members(version)
    seats = _seats(version, members)
    allocated = {
        seat: sum(
            (rc.allocation(version.capital, m.allocation_kind, m.allocation_value) for m in group),
            Decimal("0"),
        )
        for seat, group in seats.items()
    }
    rows = {row.seat: row for row in _days(run.id, day)}
    recorded = not rows
    if not rows:
        closing = {}
        for seat in seats:
            held = _account(run, seat)
            if held is None:
                continue  # a new seat: it opens with its allocation
            value = accounts.equity(held.principal)
            if value is None:
                # Unreadable is not a value: recording the allocation instead
                # would hand the account a capital it does not hold.
                raise RunError(
                    "A Sandbox account of this Run could not be read, so today's open was put "
                    "off. It is tried again when OpenAlgo next starts, or press Pause and Start."
                )
            closing[seat] = value
        opened = rc.day_open(version.policy, allocated, closing)
        for seat, (capital, transfer) in opened.items():
            rows[seat] = rdb.StrategyRunDay(
                run_id=run.id,
                version_id=version.id,
                seat=seat,
                trade_date=day.isoformat(),
                opening_capital=float(capital),
                transfer=float(transfer) if seat in closing else 0.0,
                limit_amount=float(rc.limit_for(version.limit, capital, allocated[seat])),
            )
            session.add(rows[seat])
        _event(run.id, "day_opened", day=day.isoformat(), version=version.number)
        session.commit()

    keep = set()
    for seat, group in seats.items():
        row = rows[seat]
        held = _account(run, seat)
        label = group[0].label if seat != SHARED_SEAT else "shared"
        if held is None:
            principal = _open_account(run, seat, label, Decimal(str(row.opening_capital)))
        else:
            principal = held.principal
            if row.transfer:
                accounts.move_money(
                    principal,
                    row.transfer,
                    "transfer",
                    reason=f"{version.policy} policy at the open of {day.isoformat()}",
                    reference=f"run{run.id}:{seat}:{day.isoformat()}",
                )
        # The day's loss limit, on the capital the account opened the day with:
        # a member's own in an Isolated Run, the whole Run's in a Shared one.
        accounts.set_daily_loss_limit(
            principal,
            Decimal(str(row.opening_capital)) * Decimal(str(version.loss_limit_pct)) / 100
            if version.loss_limit_pct
            else None,
        )
        if direct:
            continue
        for member in group:
            share = rc.allocation(version.capital, member.allocation_kind, member.allocation_value)
            capital = Decimal(str(row.opening_capital)) * share / allocated[seat]
            source = _ensure_source(run, member, share)
            _follow_member(run, version, member, source, principal, capital, row.limit_amount)
            keep.add((principal, member.order_name))
    if direct:
        if recorded:
            _enter_members(run, version, day)
    else:
        _stop_following(run, keep)
    return DayOpen.RECORDED if recorded else DayOpen.ALREADY


def _member_host_id(run, member) -> str:
    """A direct member's host entry: one per Run and seat, the same across versions."""
    return MEMBER_ID_PREFIX + hashlib.sha256(f"{run.id}:{member.seat}".encode()).hexdigest()[:16]


def _member_refusal(run, member) -> str | None:
    """Why a direct member cannot be let in today, or None."""
    from database.auth_db import get_api_key_for_tradingview

    if not get_api_key_for_tradingview(run.owner):
        return "Generate an API key first: a Run's strategies trade with it."
    return _release_refusal(run, member)


def _enter_members(run, version, day: date) -> None:
    """Let a direct Run's members in for ``day``: each one's entry in place and stamped.

    Under the Run's member lock, so a Pause, Kill switch or Stop cannot slip in
    between. The Run is read again before each member, so one that came in on
    the same thread stops the rest, and once more after the last: if the Run is
    no longer active, every member let in is held again. A member refused, or
    one whose setting-up fails, is not stamped, and an event says why; the
    others are let in.
    """
    import blueprints.python_strategy as host
    from sandbox import accounts
    from services.research_hosted_service import version_copy
    from utils.strategy_mode import RUN_MEMBER_KIND

    session = _session()
    with _member_locks.hold(run.id):
        members = _members(version)
        for member in members:
            session.refresh(run)
            if run.status != "active":
                break
            host_id = _member_host_id(run, member)
            try:
                refusal = _member_refusal(run, member)
                if refusal is None:
                    settings = member.settings
                    held = _account(run, SHARED_SEAT if version.mode == "shared" else member.seat)
                    host.add_source(
                        host_id,
                        name=member.label,
                        script_file=version_copy(settings["code_hash"], settings["file_name"]),
                        owner=run.owner,
                        exchange=settings["exchange"],
                        schedule=settings["schedule"],
                        symbols=settings["symbols"],
                        account_token=held.principal.rsplit(accounts.SEPARATOR, 1)[1],
                        kind=RUN_MEMBER_KIND,
                        env=settings.get("env") or {},
                        run_day=day.isoformat(),
                        run_id=run.id,
                        seat=member.seat,
                    )
                    continue
            except Exception:
                # A failed write must not take the event below, or the next member, with it.
                session.rollback()
                logger.exception("Run %s: %s could not be set up for %s", run.id, member.label, day)
                refusal = (
                    f"Today's open could not set up {member.label}. Pause the Run, then Start it, "
                    "to try again."
                )
            host.clear_run_day(host_id)
            _event(
                run.id,
                "member_not_let_in",
                day=day.isoformat(),
                seat=member.seat,
                label=member.label,
                reason=refusal,
            )
            session.commit()
        session.refresh(run)
        if run.status != "active":
            # Held while it was letting them in: hold every one again, and name
            # any that will not stop, as the action that held them would.
            _hold(run, "stop" if run.status == "stopped" else "pause")
            return
        seats = {member.seat for member in members}
        for host_id, config in host.run_member_entries(run.id):
            if config.get("seat") in seats or host.remove_source(host_id):
                continue
            # Dropped by an edit, and its process would not stop: it keeps its
            # entry, unstamped and unscheduled, and the next open tries again.
            _event(run.id, "member_did_not_stop", label=config.get("name"), action="edit")
            session.commit()


def _stop_members(run) -> tuple[list[str], list[str]]:
    """Hold a direct Run's members: every stamp cleared first, then each process stopped.

    Returns the host ids that stopped and the labels that did not. A stop that
    fails because nothing was running is not a process that did not stop; one
    the host still sees as alive, or still stopping, is, and is asked again.
    """
    import blueprints.python_strategy as host

    entries = host.run_member_entries(run.id)
    for host_id, _config in entries:
        host.clear_run_day(host_id)
    failed = [entry for entry in entries if not host.stop_strategy_process(entry[0])[0]]
    alive = _still_running(failed)
    stopped = [host_id for host_id, _config in entries if host_id not in alive]
    return stopped, list(alive.values())


def _still_running(entries) -> dict[str, str]:
    """Of these member entries, the ones the host still sees as alive: host id to name."""
    import blueprints.python_strategy as host

    return {
        host_id: config.get("name") or host_id
        for host_id, config in entries
        if host._strategy_may_still_be_running(host_id)
    }


def _hold(run, action: str) -> tuple[list[str], list[str]]:
    """Stop a direct Run's members after its status is saved; name the ones that did not stop."""
    stopped, alive = _stop_members(run)
    for label in alive:
        _event(run.id, "member_did_not_stop", label=label, action=action)
    if alive:
        _session().commit()
    return stopped, alive


def _book(principal: str, day: date, opening: float) -> dict | None:
    """What an account made on ``day``: its value now against what it opened with.

    Charges are the day's charge events and gross is net before them. None
    when the account has no funds row to read.
    """
    from database.sandbox_db import SandboxTrades
    from sandbox import accounts

    value = accounts.equity(principal)
    if value is None:
        return None
    charges = accounts.day_charges(principal, day)
    start = IST.localize(datetime.combine(day, datetime.min.time())).replace(tzinfo=None)
    trades = SandboxTrades.query.filter(
        SandboxTrades.user_id == principal,
        SandboxTrades.trade_timestamp >= start,
        SandboxTrades.trade_timestamp < start + timedelta(days=1),
    ).count()
    net = value - Decimal(str(opening))
    return {
        "closing_balance": float(value),
        "net": float(net),
        "charges": float(charges),
        "gross": float(net + charges),
        "trades": trades,
    }


def close_day(run_id: int, day: date) -> None:
    """Book ``day`` for every seat from its account. Idempotent."""
    session = _session()
    for row in _days(run_id, day):
        if row.closed_at is not None:
            continue
        held = session.query(rdb.StrategyRunAccount).filter_by(run_id=run_id, seat=row.seat).first()
        booked = _book(held.principal, day, row.opening_capital) if held else None
        if booked is None:
            continue
        for field, value in booked.items():
            setattr(row, field, value)
        row.closed_at = rdb.utc_now()
    session.commit()


def _needed_fingerprints(day: date) -> set[str]:
    """The configurations some active Run trades on ``day``."""
    needed = set()
    for run in _session().query(rdb.StrategyRun).filter_by(status="active"):
        version = version_in_force(run.id, day)
        if version is not None and version.execution != DIRECT:  # direct Runs have no sources
            needed |= {m.fingerprint for m in _members(version)}
    return needed


def retire_sources(day: date) -> None:
    """Stop the sources no active Run trades on ``day``; they start again if needed."""
    import blueprints.python_strategy as host

    needed = _needed_fingerprints(day)
    session = _session()
    for source in session.query(rdb.StrategyRunSource).filter_by(status="active"):
        if source.fingerprint not in needed:
            if not host.remove_source(source.host_id):
                # Kept, unscheduled, and retired again by the next pass.
                logger.warning("Run source %s did not stop when retired; kept", source.name)
                continue
            source.status = "stopped"
            logger.info("Run source %s retired: no Run trades it from %s", source.name, day)
    session.commit()


#: The day the calendar warning was last given: once a day per process, not per open.
_calendar_warned: dict[str, date] = {}


def _calendar_warning(day: date) -> None:
    """Say loudly when the market calendar has no holidays for this year, or from December the next.

    A year with no holiday rows reads every weekday as a trading day, so Runs
    would open, and their strategies trade, on exchange holidays. Said once a
    day: the open runs at 09:05 and again on every catch-up.
    """
    from database.market_calendar_db import get_holidays_by_year

    if _calendar_warned.get("day") == day:
        return
    _calendar_warned["day"] = day
    years = [day.year] + ([day.year + 1] if day.month == 12 else [])
    try:
        missing = [year for year in years if not get_holidays_by_year(year)]
    except Exception:
        logger.exception("Runs: the market calendar could not be read")
        return
    for year in missing:
        logger.warning(
            "Runs: the market calendar has no holidays for %s. Every weekday of it reads as a "
            "trading day, so Runs would open on exchange holidays. Update the holiday calendar.",
            year,
        )


def open_days(now: datetime | None = None) -> None:
    """Open today's day for every active Run (the 09:05 job, and at start-up)."""
    day = (now or datetime.now(IST)).date()
    _calendar_warning(day)
    for run in _session().query(rdb.StrategyRun).filter_by(status="active").all():
        try:
            open_day(run.id, day)
        except RunError as e:
            # Said on the Run's page, not only in the log: it trades nothing today.
            _session().rollback()
            _event(run.id, "not_opened", day=day.isoformat(), reason=str(e))
            _session().commit()
            logger.warning("Run %s: today's open was refused: %s", run.id, e)
        except Exception:
            _session().rollback()
            logger.exception("Run %s: today's open failed", run.id)


def close_days(now: datetime | None = None) -> None:
    """Book today for every Run that traded it, then retire unneeded sources (15:40)."""
    day = (now or datetime.now(IST)).date()
    for (run_id,) in (
        _session()
        .query(rdb.StrategyRunDay.run_id)
        .filter_by(trade_date=day.isoformat())
        .distinct()
        .all()
    ):
        try:
            close_day(run_id, day)
        except Exception:
            _session().rollback()
            logger.exception("Run %s: today's close failed", run_id)
    retire_sources(_next_trading_day(day))


def schedule(scheduler) -> None:
    """Add the day's open and close to a running APScheduler."""
    from apscheduler.triggers.cron import CronTrigger

    from utils.db_sessions import releases_scoped_sessions

    for job_id, (hour, minute), func in (
        ("runs_open_days", OPEN_TIME, open_days),
        ("runs_close_days", CLOSE_TIME, close_days),
    ):
        scheduler.add_job(
            func=releases_scoped_sessions(func),
            trigger=CronTrigger(hour=hour, minute=minute, day_of_week="mon-fri", timezone=IST),
            id=job_id,
            replace_existing=True,
        )


def catch_up(now: datetime | None = None) -> None:
    """After a restart: book a day that ended unbooked, open today if it is trading."""
    now = now or datetime.now(IST)
    if (now.hour, now.minute) >= CLOSE_TIME:
        close_days(now)
    elif (now.hour, now.minute) >= OPEN_TIME:
        open_days(now)


# --------------------------------------------------------------------------- #
# A Run's life
# --------------------------------------------------------------------------- #


def start(run_id: int, owner: str) -> dict:
    """Start trading a Run: from now if today is trading, else from the next open."""
    from sandbox.accounts import enabled
    from sandbox.engines import ensure_running

    if not enabled():
        raise RunError("Runs need Sandbox accounts. Set SANDBOX_ACCOUNTS_ENABLED to true.")
    session = _session()
    run = _run(run_id, owner)
    # Under the Run's member lock and read again inside it: a Stop or Kill switch
    # that lands while this Start is under way must not be undone by a status
    # this Start read before it.
    with _member_locks.hold(run.id):
        session.refresh(run)
        if run.status == "active":
            return get(run.id, owner)
        if run.status == "stopped":
            raise RunError("This Run has stopped. Start a new one instead.")
        run.status = "active"
        _event(run.id, "started")
        session.commit()
        ensure_running()
        now = datetime.now(IST)
        if (now.hour, now.minute) < CLOSE_TIME:
            opened = open_day(run.id, now.date())
            version = version_in_force(run.id, now.date())
            # Resumed after a Pause: the day was recorded earlier, so this lets the members in.
            if opened is DayOpen.ALREADY and version is not None and version.execution == DIRECT:
                _enter_members(run, version, now.date())
    return get(run.id, owner)


def _is_direct(run) -> bool:
    version = version_in_force(run.id, _today()) or _versions(run.id)[-1]
    return version.execution == DIRECT


def pause(run_id: int, owner: str) -> dict:
    """Stop copying into the Run's accounts. What they hold stays until the square-off.

    A direct Run is saved as paused first, then its members are held. Pausing a
    paused direct Run holds them again: it is how a process that did not stop is
    asked again.
    """
    session = _session()
    run = _run(run_id, owner)
    if _is_direct(run) and run.status in ("active", "paused"):
        with _member_locks.hold(run.id):
            session.refresh(run)
            if run.status == "active":
                run.status = "paused"
                _event(run.id, "paused")
                session.commit()
            _stopped, alive = _hold(run, "pause")
        return {**get(run.id, owner), "did_not_stop": alive}
    if run.status != "active":
        raise RunError("Only a trading Run can be paused.")
    _stop_following(run)
    run.status = "paused"
    _event(run.id, "paused")
    session.commit()
    return get(run.id, owner)


def start_once(run_id: int, owner: str) -> dict:
    """``start``, refused when the Run is already trading.

    For a caller with no page in front of it: ``start`` answers the same whether
    it started the Run or found it trading. Decided under the Run's lock, so of
    two callers at once one starts it and the other is told.
    """
    run = _run(run_id, owner)
    with _member_locks.hold(run.id):
        _session().refresh(run)
        if run.status == "active":
            raise RunUnchanged(f"{run.name} is already trading, so nothing was changed.")
        return start(run_id, owner)


def pause_once(run_id: int, owner: str) -> dict:
    """``pause``, refused when the Run is not trading.

    Except a paused Run with a strategy that did not stop: pausing it again is how
    that strategy is asked again.
    """
    import blueprints.python_strategy as host

    run = _run(run_id, owner)
    with _member_locks.hold(run.id):
        _session().refresh(run)
        asks_again = run.status == "paused" and _still_running(host.run_member_entries(run.id))
        if run.status != "active" and not asks_again:
            raise RunUnchanged(
                f"{run.name} is not trading (it is {run.status}), so nothing was changed."
            )
        return pause(run_id, owner)


def names_and_states(owner: str) -> list[dict]:
    """Every Run's id, name and state, newest first, and nothing worked out about it."""
    runs = _session().query(rdb.StrategyRun).filter_by(owner=owner)
    return [
        {"id": run.id, "name": run.name, "state": run.status}
        for run in runs.order_by(rdb.StrategyRun.created_at.desc())
    ]


def name_and_state(run_id: int, owner: str) -> dict:
    run = _run(run_id, owner)
    return {"name": run.name, "state": run.status}


def state_after_failure(run_id: int, owner: str) -> str:
    """The state a start or pause that raised left behind, or "unknown"."""
    try:
        _session().rollback()  # read again, not from what the failed call held
        return name_and_state(run_id, owner)["state"]
    except Exception:
        logger.exception("Run %s: its state could not be read after a failure", run_id)
        return "unknown"


def kill(run_id: int, owner: str) -> dict:
    """Pause the Run and close everything its accounts hold, now."""
    from sandbox.squareoff_manager import SquareOffManager

    run = _run(run_id, owner)
    alive = None
    if _is_direct(run):
        with _member_locks.hold(run.id):
            _session().refresh(run)
            if run.status == "active":
                run.status = "paused"
                _event(run.id, "paused")
                _session().commit()
            _stopped, alive = _hold(run, "kill")
    elif run.status == "active":
        pause(run_id, owner)
    manager = SquareOffManager()
    for held in _session().query(rdb.StrategyRunAccount).filter_by(run_id=run.id):
        manager._flatten_mis(held.principal)
    _event(run.id, "killed")
    _session().commit()
    answer = get(run.id, owner)
    return answer if alive is None else {**answer, "did_not_stop": alive}


def stop(run_id: int, owner: str) -> dict:
    """End a Run for good. Its accounts keep their history; nothing new is copied.

    A direct Run is saved as stopped first, then its members are held and the
    entries whose process stopped are removed. One that did not stop keeps its
    entry, so stopping the stopped Run again asks it again.
    """
    import blueprints.python_strategy as host

    session = _session()
    run = _run(run_id, owner)
    if _is_direct(run) and run.status != "draft":
        with _member_locks.hold(run.id):
            session.refresh(run)
            if run.status != "stopped":
                run.status = "stopped"
                _event(run.id, "stopped")
                session.commit()
            stopped, alive = _hold(run, "stop")
            for host_id in stopped:
                host.remove_source(host_id)
        return {**get(run.id, owner), "did_not_stop": alive}
    if run.status == "stopped":
        return get(run.id, owner)
    _stop_following(run)
    run.status = "stopped"
    _event(run.id, "stopped")
    session.commit()
    return get(run.id, owner)


def _principals(run) -> list[str]:
    return [a.principal for a in _session().query(rdb.StrategyRunAccount).filter_by(run_id=run.id)]


def _ever_traded(run) -> bool:
    """Whether any account the Run ever opened took an order or a GTT, of any status."""
    from database.sandbox_db import SandboxGTT, SandboxOrders

    principals = _principals(run)
    return bool(principals) and (
        SandboxOrders.query.filter(SandboxOrders.user_id.in_(principals)).first() is not None
        or SandboxGTT.query.filter(SandboxGTT.user_id.in_(principals)).first() is not None
    )


def _retire_own_sources(run) -> None:
    """Stop the sources only this Run copied: no other Run that is not stopped has them."""
    import blueprints.python_strategy as host

    session = _session()
    mine = {m.fingerprint for v in _versions(run.id) for m in _members(v)}
    others = set()
    for other in session.query(rdb.StrategyRun).filter(
        rdb.StrategyRun.id != run.id, rdb.StrategyRun.status != "stopped"
    ):
        others |= {m.fingerprint for v in _versions(other.id) for m in _members(v)}
    for source in session.query(rdb.StrategyRunSource).filter(
        rdb.StrategyRunSource.fingerprint.in_(mine - others),
        rdb.StrategyRunSource.status == "active",
    ):
        if host.remove_source(source.host_id):
            source.status = "stopped"
        else:  # kept, and retired by the next close
            logger.warning("Run source %s did not stop when its Run was deleted", source.name)
    session.commit()


def delete(run_id: int, owner: str) -> dict:
    """Delete a Run that never placed an order, whatever its status, and free its name.

    Its members are stopped and their entries and pinned copies removed, its
    follows end, its accounts are closed (so no total counts their capital) and
    every row of it goes. A Run with any order in any of its accounts keeps its
    record and is refused. The orders are read again once its members have
    stopped: one placed in between leaves the Run stopped, with its record.
    """
    import blueprints.python_strategy as host
    from sandbox import accounts

    session = _session()
    run = _run(run_id, owner)
    traded = (
        f"{run.name} has placed orders, so it keeps its record. Stop it instead; "
        "only a Run that never traded can be deleted."
    )
    with _member_locks.hold(run.id):
        session.refresh(run)
        if _ever_traded(run):
            raise RunError(traded)
        if run.status in ("active", "paused"):
            # Saved first, so no open lets a member in while it is taken apart.
            run.status = "stopped"
            _event(run.id, "stopped")
            session.commit()
        stopped, alive = _stop_members(run)
        if alive:
            _event(run.id, "member_did_not_stop", label=", ".join(alive), action="delete")
            session.commit()
            raise RunError(
                f"{', '.join(alive)} did not stop, so {run.name} was stopped but not deleted. "
                "Delete it again in a minute."
            )
        for host_id in stopped:
            host.remove_source(host_id)
        _stop_following(run)
        if _ever_traded(run):
            raise RunError(traded)
        for principal in _principals(run):
            if (accounts.get(principal) or {}).get("status") == "active":
                accounts.close(principal)
        _retire_own_sources(run)
        name = run.name
        for model in (
            rdb.StrategyRunBacktest,
            rdb.StrategyRunDay,
            rdb.StrategyRunAccount,
            rdb.StrategyRunEvent,
        ):
            session.query(model).filter_by(run_id=run.id).delete()
        for version in _versions(run.id):
            session.query(rdb.StrategyRunMember).filter_by(version_id=version.id).delete()
            session.delete(version)
        prefs = session.get(rdb.RunsPagePreference, owner)
        if prefs and prefs.pnl_hidden:
            # A later Run can be given this id: it must not start hidden.
            prefix = (f"run:{run.id}", f"member:{run.id}:")
            prefs.pnl_hidden = [
                k for k in prefs.pnl_hidden if k != prefix[0] and not k.startswith(prefix[1])
            ]
        session.delete(run)
        session.commit()
    logger.info("Run %s (%s) deleted: it never traded", run_id, name)
    return {"id": run_id, "name": name, "deleted": True}


# --------------------------------------------------------------------------- #
# Reading
# --------------------------------------------------------------------------- #


def _version_dict(version) -> dict:
    return {
        "number": version.number,
        "effective_from": version.effective_from,
        "capital": version.capital,
        "mode": version.mode,
        "policy": version.policy,
        "limit": version.limit,
        "loss_limit_pct": version.loss_limit_pct,
        "execution": version.execution,
        "members": [
            {
                "id": m.id,
                "seat": m.seat,
                "label": m.label,
                "script_id": m.script_id,
                "allocation_kind": m.allocation_kind,
                "allocation_value": m.allocation_value,
                "allocated": float(
                    rc.allocation(version.capital, m.allocation_kind, m.allocation_value)
                ),
                "sizing": m.sizing,
                "capital_dependent": bool(m.capital_dependent),
                "settings": m.settings,
                "fingerprint": m.fingerprint,
                "order_name": m.order_name,
            }
            for m in _members(version)
        ],
    }


def get(run_id: int, owner: str, detail: bool = False) -> dict:
    """A Run: its definition, its accounts, its booked days and today so far.

    With ``detail``, also what it copied today, the sources it copies and what
    happened to it, for its own page.
    """
    run = _run(run_id, owner)
    today = _today()
    versions = _versions(run.id)
    current = version_in_force(run.id, today) or versions[-1]
    upcoming = [v for v in versions if v.effective_from > today.isoformat()]
    session = _session()
    days = [
        {
            "seat": d.seat,
            "trade_date": d.trade_date,
            "opening_capital": d.opening_capital,
            "transfer": d.transfer,
            "limit": d.limit_amount,
            "closing_balance": d.closing_balance,
            "gross": d.gross,
            "charges": d.charges,
            "net": d.net,
            "trades": d.trades,
            "closed": d.closed_at is not None,
        }
        for d in session.query(rdb.StrategyRunDay)
        .filter_by(run_id=run.id)
        .order_by(rdb.StrategyRunDay.trade_date, rdb.StrategyRunDay.seat)
    ]
    version = _version_dict(current)
    split = None
    if current.execution == DIRECT:
        states = _member_states(run, current)
        version["members"] = [{**m, **states[m["seat"]]} for m in version["members"]]
        if current.mode == "shared":
            split = _split(run, current, today)
    return {
        "id": run.id,
        "name": run.name,
        "status": run.status,
        "version": version,
        "upcoming": _version_dict(upcoming[-1]) if upcoming else None,
        "accounts": {
            a.seat: a.principal
            for a in session.query(rdb.StrategyRunAccount).filter_by(run_id=run.id)
        },
        "days": days,
        "today": _today_state(run, current),
        "money": _run_money(run, today),
        "split": split,
        **(
            {
                "copies": _copies(run, today),
                "sources": []
                if current.execution == DIRECT
                else _sources({m.fingerprint for m in _members(current)}),
                "events": _events(run),
            }
            if detail
            else {}
        ),
    }


def form_options(owner: str) -> dict:
    """What the Run form offers a direct member: the settings it may be given, and the launchers.

    A launcher is prefilled its ledger name (ALGO_PAPER_RUN); a plain script
    never reads one. The setting names come from the host, so the form never
    keeps a list of its own.
    """
    from pathlib import Path

    from blueprints.python_strategy import STRATEGY_SETTING_NAMES
    from research.script_replay import launcher_release
    from services.research_hosted_service import _host_configs

    launchers = []
    for script_id, config in _host_configs().items():
        if config.get("user_id") not in (owner, None) or not config.get("file_path"):
            continue
        try:
            if launcher_release(Path(config["file_path"])):
                launchers.append(script_id)
        except Exception:  # an unreadable file is not a launcher, and the form still opens
            logger.exception("Runs: could not tell whether %s is a launcher", script_id)
    return {"setting_names": sorted(STRATEGY_SETTING_NAMES), "launchers": sorted(launchers)}


def _not_let_in(run, day: str, opened: bool, refused: str | None) -> str:
    """Why a direct member is not let in today, the cause a trader can act on first."""
    if refused:
        return refused
    if run.status == "draft":
        return "The Run has not been started yet."
    if run.status == "paused":
        return "The Run is paused. Press Start to let it in."
    if run.status == "stopped":
        return "The Run is stopped."
    if not _is_trading_day(date.fromisoformat(day)):
        return "Today is not a trading day."
    if not opened:
        return "The Run has not opened today. It opens at 09:05."
    return (
        "Today's open did not finish setting this strategy up. Pause the Run, then Start it, "
        "to try again."
    )


def _member_states(run, version) -> dict[str, dict]:
    """Each direct member's state, settings and Health on the Run page, by seat.

    The first condition that holds wins: running; not let in today (no entry,
    or a stamp that is not today's); an error the host recorded; started today
    and not running; else waiting for its start time. The host's own error
    text is never shown: it stays in the member's log.
    """
    import blueprints.python_strategy as host
    from services import run_status

    today = _today()
    day = today.isoformat()
    entries = {config.get("seat"): (sid, config) for sid, config in host.run_member_entries(run.id)}
    opened = bool(_days(run.id, today))
    refused = {
        (event.detail or {}).get("seat"): (event.detail or {}).get("reason")
        for event in _session()
        .query(rdb.StrategyRunEvent)
        .filter_by(run_id=run.id, kind="member_not_let_in")
        .order_by(rdb.StrategyRunEvent.id)
        if (event.detail or {}).get("day") == day
    }
    now = datetime.now(IST)
    out = {}
    for member in _members(version):
        settings = member.settings or {}
        host_id, config = entries.get(member.seat, (None, None))
        if config is not None and host._is_strategy_running(host_id, config):
            state, message = "running", "Running"
        elif config is None or config.get("run_day") != day:
            state = "not_let_in"
            message = _not_let_in(run, day, opened, refused.get(member.seat))
        elif config.get("is_error"):
            state, message = (
                "error",
                (
                    f"{member.label} stopped with an error. Its log on the server has the details. "
                    "It is let in again at the next open."
                ),
            )
        elif str(config.get("last_started") or "").startswith(day):
            state, message = (
                "stopped",
                ("Ran today and has stopped. It is let in again at the next open."),
            )
        else:
            state, message = "waiting", f"Starts at {settings['schedule']['start']}."
        launcher = bool(settings.get("launcher"))
        # Not the entry's id: stopping the Run takes its entries off the host, and
        # what its strategies last reported stays where they wrote it.
        state_dir = host.SOURCE_STATE_DIR / _member_host_id(run, member)
        out[member.seat] = {
            "state": state,
            "state_message": message,
            "launcher": launcher,
            "env": settings.get("env") or {},
            # A plain script reports no health: None, not unknown.
            "runtime_status": run_status.read_strategy(_ledger(settings), now, state_dir)
            if launcher
            else None,
        }
    return out


def _add_money(total: dict, part: dict) -> None:
    for field in ("capital", "equity", "cash", "margin_used", "unrealized"):
        total[field] += part[field]
    for period in ("today", "total"):
        for field in ("gross", "charges", "net"):
            total[period][field] += part[period][field]


def _run_money(run, today: date) -> dict:
    """A Run's money over every account it ever opened, a removed member's too.

    PR #9's per-account reader, summed: what was put in, what it is worth now,
    and today's and the total gross, charges and net, open P&L included.
    """
    from services import strategy_runs_service as srs

    total = {
        "capital": 0.0,
        "equity": 0.0,
        "cash": 0.0,
        "margin_used": 0.0,
        "unrealized": 0.0,
        "today": {"gross": 0.0, "charges": 0.0, "net": 0.0},
        "total": {"gross": 0.0, "charges": 0.0, "net": 0.0},
    }
    for held in _session().query(rdb.StrategyRunAccount).filter_by(run_id=run.id):
        _add_money(total, srs.money(held.principal, today, srs.days(held.principal, today)))
    return {**total, "initial_capital": total.pop("capital")}


def _open_positions_count(run) -> int:
    """How many positions the Run's accounts hold now, without pricing them."""
    from sandbox.position_manager import PositionManager

    count = 0
    for held in _session().query(rdb.StrategyRunAccount).filter_by(run_id=run.id):
        ok, response, _status = PositionManager(held.principal).get_open_positions(update_mtm=False)
        count += sum(1 for p in (response.get("data") or []) if ok and p.get("quantity"))
    return count


def _split(run, version, today: date) -> dict:
    """A Shared direct Run's figures by strategy, and what no strategy's name claims.

    Today: each strategy's fills are today's trades of the account carrying its
    label (and its share of the square-off), booked at the account's own last
    prices; "Not attributed" is the account's own figure minus their sum. Each
    booked day: the existing day-by-day attribution, and the day's row minus it.
    """
    import blueprints.python_strategy as host
    from portfolio.strategy_pnl import SQUARE_OFF_TAG, attribute, book, daily_results
    from services import strategy_runs_service as srs
    from services.strategy_performance_service import sandbox_trades

    held = _account(run, SHARED_SEAT)
    if held is None:
        return {"today": None, "days": []}
    day = today.isoformat()
    trades = [t for t in sandbox_trades(held.principal) if t["timestamp"].date() == today]
    positions = srs._open_positions(held.principal)
    ltp = {(p["symbol"], p["exchange"], p["product"]): p.get("ltp") or 0.0 for p in positions}
    labels = {m.label for m in _members(version)}
    started = {
        e.get("name")
        for _sid, e in host.run_member_entries(run.id)
        if str(e.get("last_started") or "").startswith(day)
    }
    members, sums = [], {"gross": 0.0, "charges": 0.0}
    held_by_members: dict[tuple, int] = defaultdict(int)
    for member in _members(version):
        fills = attribute(trades, {member.label})
        booked = book(fills, ltp, today)
        charges = next((d["charges"] for d in daily_results(fills, today) if d["date"] == day), 0.0)
        gross = booked["summary"]["today_total_mtm"]
        open_ = [p for p in booked["positions"] if p["quantity"]]
        for p in open_:
            held_by_members[(p["symbol"], p["exchange"], p["product"])] += p["quantity"]
        sums["gross"] += gross
        sums["charges"] += charges
        members.append(
            {
                "label": member.label,
                "gross": gross,
                "charges": charges,
                "net": gross - charges,
                "positions": [
                    {k: p[k] for k in ("symbol", "exchange", "product", "quantity")} for p in open_
                ],
                "fills": sum(1 for f in fills if f.get("reason") == "signal"),
            }
        )
    account = srs.money(held.principal, today, srs.days(held.principal, today))["today"]
    unclaimed = [t for t in trades if t["strategy"] not in labels | {SQUARE_OFF_TAG}]
    not_attributed = {
        "gross": account["gross"] - sums["gross"],
        "charges": account["charges"] - sums["charges"],
        "net": account["net"] - (sums["gross"] - sums["charges"]),
        "positions": [
            {
                "symbol": p["symbol"],
                "exchange": p["exchange"],
                "product": p["product"],
                "quantity": p["quantity"]
                - held_by_members[(p["symbol"], p["exchange"], p["product"])],
            }
            for p in positions
            if p.get("quantity")
            and p["quantity"] != held_by_members[(p["symbol"], p["exchange"], p["product"])]
        ],
        "fills": len(unclaimed),
    }
    flagged = [
        m["label"] for m in members if m["label"] in started and not m["fills"] and unclaimed
    ]
    booked_days = []
    rows = {
        r.trade_date: r
        for r in _session().query(rdb.StrategyRunDay).filter_by(run_id=run.id, seat=SHARED_SEAT)
        if r.closed_at is not None
    }
    per_member = {
        m.label: {d["date"]: d for d in _shared_member_daily(run, m.seat, None, None)}
        for m in _members(version)
    }
    for date_, row in sorted(rows.items()):
        parts = [
            {
                "label": label,
                **{f: d.get(date_, {}).get(f, 0.0) for f in ("gross", "charges", "net")},
            }
            for label, d in per_member.items()
        ]
        booked_days.append(
            {
                "date": date_,
                "members": parts,
                "not_attributed": {
                    f: (getattr(row, f) or 0.0) - sum(p[f] for p in parts)
                    for f in ("gross", "charges", "net")
                },
            }
        )
    return {
        "today": {"members": members, "not_attributed": not_attributed, "flagged": flagged},
        "days": booked_days,
    }


def list_runs(owner: str) -> list[dict]:
    """Every Run of ``owner``, newest first, with its money, open positions and Health."""
    from services import run_status

    session = _session()
    out = []
    for run in (
        session.query(rdb.StrategyRun)
        .filter_by(owner=owner)
        .order_by(rdb.StrategyRun.created_at.desc())
    ):
        answer = get(run.id, owner)
        states = [
            m["runtime_status"]["state"]
            for m in answer["version"]["members"]
            if m.get("runtime_status")
        ]
        answer["open_positions"] = _open_positions_count(run)
        answer["health"] = run_status.worst(states)
        out.append(answer)
    return out


# --------------------------------------------------------------------------- #
# P&L: every Run, one strategy in a Run, the main account, standalone strategies
# --------------------------------------------------------------------------- #


def _in_window(day: str, start: str | None, end: str | None) -> bool:
    return (start is None or day >= start) and (end is None or day <= end)


def _run_daily(run, seat: str | None, start, end) -> list[dict]:
    """A Run's days (or one seat's), summed by date; today's read live from the account."""
    session = _session()
    query = session.query(rdb.StrategyRunDay).filter_by(run_id=run.id)
    if seat is not None:
        query = query.filter_by(seat=seat)
    today = _today().isoformat()
    by_day: dict[str, dict] = {}
    for row in query.order_by(rdb.StrategyRunDay.trade_date):
        if not _in_window(row.trade_date, start, end):
            continue
        booked = None
        if row.closed_at is not None:
            booked = {
                "gross": row.gross,
                "charges": row.charges,
                "net": row.net,
                "trades": row.trades,
            }
        elif row.trade_date == today:
            held = (
                session.query(rdb.StrategyRunAccount)
                .filter_by(run_id=run.id, seat=row.seat)
                .first()
            )
            booked = _book(held.principal, _today(), row.opening_capital) if held else None
        if booked is None:
            continue  # a past day left unbooked: catch_up books it
        day = by_day.setdefault(
            row.trade_date,
            {"date": row.trade_date, "opening": 0.0, "transfer": 0.0, "pnl": 0.0,
             "charges": 0.0, "net": 0.0, "trades": 0},
        )  # fmt: skip
        day["opening"] += row.opening_capital
        day["transfer"] += row.transfer or 0.0
        day["pnl"] += booked["gross"] or 0.0
        day["charges"] += booked["charges"] or 0.0
        day["net"] += booked["net"] or 0.0
        day["trades"] += booked["trades"] or 0
    return [by_day[d] for d in sorted(by_day)]


def _seat_members(run, seat: str) -> list:
    """A seat's member row in every version that has it, oldest first."""
    return [m for version in _versions(run.id) for m in _members(version) if m.seat == seat]


def _shared_member_daily(run, seat: str, start, end) -> list[dict]:
    """One strategy's days inside a shared Run: its own orders and its square-off share."""
    from portfolio.strategy_pnl import attribute, daily_results
    from services.strategy_performance_service import sandbox_trades

    held = _account(run, SHARED_SEAT)
    if held is None:
        return []
    names = {m.order_name for m in _seat_members(run, seat)}
    results = []
    # Day by day, as Runs are intraday: what a netted square-off leaves a
    # member holding by its order name alone must not carry into the next day.
    for _day, trades in groupby(sandbox_trades(held.principal), lambda t: t["timestamp"].date()):
        results += daily_results(attribute(trades, names), _today())
    openings = {
        row.trade_date: row
        for row in _session().query(rdb.StrategyRunDay).filter_by(run_id=run.id, seat=SHARED_SEAT)
    }
    out = []
    for day in results:
        if not _in_window(day["date"], start, end) or day["date"] not in openings:
            continue
        row = openings[day["date"]]
        version = _session().get(rdb.StrategyRunVersion, row.version_id)
        group = _members(version)  # the allocations that day traded on
        total = sum(
            (rc.allocation(version.capital, m.allocation_kind, m.allocation_value) for m in group),
            Decimal("0"),
        )
        mine = next((m for m in group if m.seat == seat), None)
        share = (
            rc.allocation(version.capital, mine.allocation_kind, mine.allocation_value)
            if mine
            else Decimal("0")
        )
        out.append(
            {
                "date": day["date"],
                "opening": float(Decimal(str(row.opening_capital)) * share / total)
                if total
                else 0.0,
                "transfer": 0.0,
                "pnl": day["pnl"],
                "charges": day["charges"],
                "net": day["net"],
                "trades": day["trades"],
            }
        )
    return out


#: The book of the main Sandbox account: the account itself and every strategy
#: outside Runs, which all trade it. Strategy accounts of their own are retired.
MAIN_BOOK = "main"


def _series(
    key: str,
    name: str,
    kind: str,
    daily: list[dict],
    basis: float,
    *,
    book: str | None = None,
    part_of: str | None = None,
    charged: bool | None = True,
    capital_now: float | None = None,
) -> dict:
    """One line of the P&L report.

    ``book`` names the money the line is drawn from: lines of one book share
    one capital, which the combined line counts once. ``part_of`` is the key of
    the line this one is a part of (a strategy of the main account, a strategy
    of a Run), so a combined line holding both counts its P&L once. ``charged``
    says whether the account paid the charges (a Run's accounts) or they are only
    modelled (the main account is never charged); None when it is a mix.

    Return, drawdown, days won and the best and worst day follow ``account``,
    what the balance moved by, so they agree with ``capital_now``; ``total_pnl``
    stays the net after charges and ``net_return_pct`` its return.
    """
    from services.strategy_performance_service import daily_summary

    total = 0.0
    for day in daily:
        total += day["net"]
        day["cumulative"] = total
        # What the account's balance moved by: after charges only if it paid them.
        day.setdefault("account", day["net"] if charged else day["pnl"])
    net = daily_summary(daily, basis)
    moved = daily_summary([{**day, "net": day["account"]} for day in daily], basis)
    if capital_now is None:  # a Run's own rows: the last opening is the stored balance
        capital_now = daily[-1]["opening"] + daily[-1]["account"] if daily else basis
    return {
        "key": key,
        "name": name,
        "kind": kind,
        "book": book or key,
        "part_of": part_of,
        "charged": charged,
        "daily": daily,
        "summary": {
            **net,
            **{field: moved[field] for field in ACCOUNT_FIGURES},
            "net_return_pct": net["return_pct"],
            "basis": basis,
            "account_pnl": sum(day["account"] for day in daily),
            "capital_now": capital_now,
        },
    }


#: The figures of a line that follow its account's balance rather than its net.
ACCOUNT_FIGURES = (
    "return_pct",
    "max_drawdown",
    "max_drawdown_pct",
    "winning_days",
    "best_day",
    "worst_day",
)


class _MainBook:
    """The main Sandbox account's money, recomputed from every trade it ever made.

    The account is never charged, so its balance moves by the gross. Its
    opening on a day is its starting capital plus everything it made before
    that day, whatever window the page shows: cut to a window first, it
    restarted at the starting capital.
    """

    def __init__(self, owner: str, capital: float):
        from portfolio.strategy_pnl import attribute, daily_results
        from services.strategy_performance_service import sandbox_trades

        trades = sandbox_trades(owner)
        tags = {t["strategy"] for t in trades}
        self.capital = capital
        self.days = daily_results(attribute(trades, tags), _today())

    def opening(self, day: str) -> float:
        """Its balance before ``day``; before any trade, its starting capital."""
        return self.capital + sum(d["pnl"] for d in self.days if d["date"] < day)

    def closing(self, day: str) -> float:
        """Its balance at the end of ``day``."""
        return self.capital + sum(d["pnl"] for d in self.days if d["date"] <= day)

    def opened(self, daily: list[dict]) -> list[dict]:
        """``daily`` with each day's opening set to the account's that day."""
        for day in daily:
            day["opening"] = self.opening(day["date"])
            day["transfer"] = 0.0
        return daily


def _combined(series: list[dict], main_book, start, end) -> tuple[dict, str | None]:
    """Everything chosen, added up: each P&L once and each account's capital once.

    A line that is part of another chosen line (a strategy of the main account
    chosen with the account, a strategy of a Run chosen with the Run) is left
    out, or its P&L would be counted twice; the note says so. The main
    account's lines share its one capital. The capital each day, and now, is
    every account's own, carried forward on the days it did not trade: summing
    only the accounts that traded on the last day left the others out.
    """
    keys = {one["key"] for one in series}
    counted = [one for one in series if one["part_of"] not in keys]
    left_out: dict[str, list[str]] = {}
    for one in series:
        if one["part_of"] in keys:
            left_out.setdefault(one["part_of"], []).append(one["name"])
    names = {one["key"]: one["name"] for one in series}
    note = " ".join(
        f"{', '.join(parts)} {'is' if len(parts) == 1 else 'are'} already part of "
        f"{names[whole]}, so {'it is' if len(parts) == 1 else 'they are'} counted once, in it."
        for whole, parts in left_out.items()
    )

    fields = ("pnl", "charges", "net", "trades", "account")
    books: dict[str, list[dict]] = {}
    for one in counted:
        books.setdefault(one["book"], []).append(one)
    dates = sorted({day["date"] for one in counted for day in one["daily"]})
    combined = {
        date_: {"date": date_, "opening": 0.0, "transfer": 0.0, **dict.fromkeys(fields, 0)}
        for date_ in dates
    }
    basis = capital_now = 0.0
    for book, lines in books.items():
        rows: dict[str, dict] = {}
        for one in lines:
            for day in one["daily"]:
                row = rows.setdefault(day["date"], {"opening": day["opening"], "transfer": 0.0})
                row["transfer"] += day.get("transfer") or 0
                for field in fields:
                    row[field] = row.get(field, 0) + (day.get(field) or 0)
                    combined[day["date"]][field] += day.get(field) or 0
        if book == MAIN_BOOK:
            basis += main_book.opening(start or "")
            capital_now += main_book.closing(end or _today().isoformat())
            for date_ in dates:
                combined[date_]["opening"] += main_book.opening(date_)
            continue
        (line,) = lines  # a Run or a Run's strategy: one line per book
        basis += line["summary"]["basis"]
        capital_now += line["summary"]["capital_now"]
        carried = None  # before its first day in the window it held nothing here
        for date_ in dates:
            row = rows.get(date_)
            if row is not None:
                combined[date_]["opening"] += row["opening"]
                combined[date_]["transfer"] += row["transfer"]
                carried = row["opening"] + row["account"]
            elif carried is not None:
                combined[date_]["opening"] += carried
    charged = {one["charged"] for one in counted}
    return (
        _series(
            "combined",
            "Combined",
            "combined",
            [combined[date_] for date_ in dates],
            basis,
            charged=charged.pop() if len(charged) == 1 else None,
            capital_now=capital_now,
        ),
        note or None,
    )


def pnl(owner: str, *, runs=(), members=(), main=False, strategies=(), start=None, end=None):
    """Daily net P&L after charges for each thing asked for, and all of them added up.

    Args:
        runs: Run ids, each as a whole.
        members: ``(run id, seat)`` pairs: one strategy within its Run.
        main: the main Sandbox account: everything it traded as one book,
            strategies outside Runs and manual orders alike.
        strategies: keys of strategies outside Runs, as the Strategy Dashboard names them.
        start, end: inclusive YYYY-MM-DD bounds.
    """
    from services.research_hosted_service import sandbox_money
    from services.strategy_performance_service import performance

    series = []
    runs, members = list(dict.fromkeys(runs)), list(dict.fromkeys(members))  # each once
    for run_id in runs:
        run = _run(int(run_id), owner)
        daily = _run_daily(run, None, start, end)
        basis = daily[0]["opening"] if daily else 0.0
        series.append(_series(f"run:{run.id}", run.name, "run", daily, basis))
    for run_id, seat in members:
        run = _run(int(run_id), owner)
        held = _seat_members(run, seat)  # a strategy since removed still has its days
        if not held:
            raise RunError("That strategy is not in this Run.")
        member = held[-1]
        if _versions(run.id)[-1].mode == "shared":
            daily = _shared_member_daily(run, seat, start, end)
        else:
            daily = _run_daily(run, seat, start, end)
        basis = daily[0]["opening"] if daily else 0.0
        series.append(
            _series(
                f"member:{run.id}:{seat}",
                f"{run.name} / {member.label}",
                "member",
                daily,
                basis,
                part_of=f"run:{run.id}",
            )
        )
    capital, _leverage = sandbox_money()
    main_book = _MainBook(owner, capital) if main or strategies else None
    window = {
        "basis": main_book.opening(start or "") if main_book else 0.0,
        "capital_now": main_book.closing(end or _today().isoformat()) if main_book else 0.0,
    }
    if main:
        # The account's own book: untagged orders are in it too, and positions
        # two strategies hold in one symbol net as the account holds them.
        daily = [dict(d) for d in main_book.days if _in_window(d["date"], start, end)]
        series.append(
            _series(
                "main",
                "Main Sandbox account",
                "main",
                main_book.opened(daily),
                window["basis"],
                book=MAIN_BOOK,
                charged=False,
                capital_now=window["capital_now"],
            )
        )
    if strategies:
        # Every strategy outside Runs trades the main account, so each is
        # measured on that account's money: its balance when the window opens
        # and now, never a capital of the strategy's own, which three
        # strategies sharing one account would count three times.
        seen = performance(owner, start, end)
        wanted = set(strategies)
        for row in seen["strategies"]:
            if row["key"] in wanted:
                series.append(
                    _series(
                        row["key"],
                        row["name"],
                        row["kind"],
                        main_book.opened([dict(d) for d in row["daily"]]),
                        window["basis"],
                        book=MAIN_BOOK,
                        part_of="main",
                        charged=False,
                        capital_now=window["capital_now"],
                    )
                )

    combined, note = _combined(series, main_book, start, end)
    return {"series": series, "combined": combined, "note": note}


#: Enough for every Run and strategy an operator could list, and no more.
MAX_HIDDEN_LINES = 500
MAX_LINE_KEY = 200


def page_preferences(owner: str) -> dict:
    """How the Runs pages are set up for ``owner``: everything shown until they choose."""
    row = _session().get(rdb.RunsPagePreference, owner)
    return {
        "pnl_hidden": list(row.pnl_hidden or []) if row else [],
        "pnl_page_hidden": bool(row.pnl_page_hidden) if row else False,
    }


def set_page_preferences(owner: str, *, pnl_hidden=None, pnl_page_hidden=None) -> dict:
    """Change how the Runs pages are set up. Only what is given changes."""
    if pnl_hidden is not None:
        if not isinstance(pnl_hidden, list) or not all(
            isinstance(key, str) and 0 < len(key) <= MAX_LINE_KEY for key in pnl_hidden
        ):
            raise RunError("The lines to hide must be a list of their names.")
        if len(pnl_hidden) > MAX_HIDDEN_LINES:
            raise RunError(f"At most {MAX_HIDDEN_LINES} lines can be hidden.")
    if pnl_page_hidden is not None and not isinstance(pnl_page_hidden, bool):
        raise RunError("Say whether the P&L page is hidden with true or false.")
    from sqlalchemy.exc import IntegrityError

    session = _session()

    def write() -> None:
        row = session.get(rdb.RunsPagePreference, owner)
        if row is None:
            row = rdb.RunsPagePreference(owner=owner, pnl_hidden=[], pnl_page_hidden=False)
            session.add(row)
        if pnl_hidden is not None:
            row.pnl_hidden = sorted(set(pnl_hidden))
        if pnl_page_hidden is not None:
            row.pnl_page_hidden = pnl_page_hidden
        session.commit()

    try:
        write()
    except IntegrityError:
        # Two first saves at once (two tabs under gthread): the other inserted
        # the row between this one's read and its commit. Write over it.
        session.rollback()
        write()
    return page_preferences(owner)


# --------------------------------------------------------------------------- #
# Backtests: each configuration replayed once, then the Run simulated over them
# --------------------------------------------------------------------------- #


def _reference_capital(member, version) -> float:
    """What a member's source trades: the live source's own, else what a new one would."""
    source = (
        _session().query(rdb.StrategyRunSource).filter_by(fingerprint=member.fingerprint).first()
    )
    if source is not None:
        return float(source.reference_capital)
    return _new_reference(
        member, rc.allocation(version.capital, member.allocation_kind, member.allocation_value)
    )


def backtest(run_id: int, owner: str, start: str, end: str) -> dict:
    """Backtest the Run as it is defined now over past days.

    Each configuration among its members is replayed once at its source's
    reference capital, as an ordinary Research backtest that any Run sharing
    the configuration and the days reuses; when every replay is done, the Run
    is simulated over their fills by the Sandbox's own rules (portfolio/run_sim).
    """
    from research.script_replay import ScriptSettings
    from services.research_hosted_service import (
        DEFAULT_STOP,
        HostedError,
        backtest_window,
        enqueue_backtest,
        sandbox_money,
    )

    run = _run(run_id, owner)
    if _is_direct(run):
        raise RunError(
            "Backtests are for copied Runs. Each strategy can be backtested from Research."
        )
    try:
        first, last = backtest_window(start, end)
    except HostedError as e:
        raise RunError(str(e)) from e
    session = _session()
    version = _versions(run.id)[-1]  # as defined now, an edit from tomorrow included
    _capital, leverage = sandbox_money()
    sources = {}
    for member in _members(version):
        if member.fingerprint in sources:
            continue
        settings = member.settings
        schedule = settings["schedule"]
        script = session.get(rdb.ResearchStrategyVersion, member.strategy_version_id)
        link = session.get(rdb.ResearchScriptLink, script.strategy_id) if script else None
        if link is None:
            raise RunError(f"{member.label}'s script could not be found to replay it.")
        reference = _reference_capital(member, version)
        replay = ScriptSettings(
            capital=reference,
            leverage=leverage,
            entry_time=schedule["start"],
            exit_time=schedule.get("stop") or DEFAULT_STOP,
            exchange=settings["exchange"],
            days=tuple(schedule.get("days") or ("mon", "tue", "wed", "thu", "fri")),
            symbols=tuple(settings.get("symbols") or ()),
            fixed_capital=True,
        )
        queued, _created = enqueue_backtest(
            session, owner, link, script, replay, first, last,
            f"{settings['script_name']} #{member.fingerprint[:6]} (Run source), {start} to {end}",
        )  # fmt: skip
        sources[member.fingerprint] = {
            "run_id": queued["id"],
            "reference_capital": reference,
            "exchange": settings["exchange"],
        }
    row = rdb.StrategyRunBacktest(
        run_id=run.id,
        version_id=version.id,
        first_day=first.isoformat(),
        last_day=last.isoformat(),
        sources=sources,
        status="running",
    )
    session.add(row)
    session.flush()
    _event(run.id, "backtest", backtest=row.id, first=row.first_day, last=row.last_day)
    session.commit()
    return _backtest_dict(_finish(row), detail=True)


def _finish(row):
    """Settle a running backtest once its replays have ended: failed, or simulated."""
    from portfolio import run_sim

    if row.status != "running":
        return row
    session = _session()
    replays = [session.get(rdb.ResearchRun, s["run_id"]) for s in row.sources.values()]
    for replay in replays:
        if replay is None or replay.status in (rdb.FAILED, rdb.CANCELLED):
            row.status = "failed"
            row.message = (
                (replay.message if replay is not None else None)
                or "A strategy's replay did not finish, so the Run could not be backtested."
            )[:500]
            row.finished_at = rdb.utc_now()
            session.commit()
            return row
    if any(replay.status != rdb.COMPLETED for replay in replays):
        return row
    sources = {
        fingerprint: run_sim.Source(
            s["reference_capital"],
            s["exchange"],
            [
                (f.ts, f.symbol, f.qty, f.price, f.reason)
                for f in session.query(rdb.LedgerFill)
                .filter_by(run_id=s["run_id"])
                .order_by(rdb.LedgerFill.ts, rdb.LedgerFill.seq)
            ],
        )
        for fingerprint, s in row.sources.items()
    }
    version = session.get(rdb.StrategyRunVersion, row.version_id)
    first, last = date.fromisoformat(row.first_day), date.fromisoformat(row.last_day)
    window = [first + timedelta(days=n) for n in range((last - first).days + 1)]
    simulated = run_sim.simulate(
        sim_definition(version), sources, days=[d for d in window if _is_trading_day(d)]
    )
    labels = {m.seat: m.label for m in _members(version)}
    whole = simulated["days"]
    row.result = {
        "run": _series(
            "backtest", "Backtest", "backtest", whole, whole[0]["opening"] if whole else 0.0
        ),
        "members": [
            _series(
                f"member:{seat}", labels[seat], "member", rows, rows[0]["opening"] if rows else 0.0
            )
            for seat, rows in simulated["members"].items()
        ],
        "refused": simulated["refused"],
        "stopped": simulated["stopped"],
    }
    row.status = "done"
    row.finished_at = rdb.utc_now()
    session.commit()
    return row


def _backtest_dict(row, detail: bool = False) -> dict:
    session = _session()
    version = session.get(rdb.StrategyRunVersion, row.version_id)
    replays = []
    for fingerprint, s in (row.sources or {}).items():
        replay = session.get(rdb.ResearchRun, s["run_id"])
        replays.append(
            {
                "fingerprint": fingerprint,
                "research_run_id": s["run_id"],
                "status": replay.status if replay is not None else None,
                "progress": replay.progress if replay is not None else None,
                "message": replay.message if replay is not None else None,
            }
        )
    data = {
        "id": row.id,
        "run_id": row.run_id,
        "version": version.number if version is not None else None,
        "from": row.first_day,
        "to": row.last_day,
        "status": row.status,
        "message": row.message,
        "replays": replays,
        "summary": ((row.result or {}).get("run") or {}).get("summary"),
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
    }
    if detail:
        data["result"] = row.result
    return data


def backtests(run_id: int, owner: str) -> list[dict]:
    """The Run's backtests, newest first; a running one is settled if its replays ended."""
    run = _run(run_id, owner)
    rows = (
        _session()
        .query(rdb.StrategyRunBacktest)
        .filter_by(run_id=run.id)
        .order_by(rdb.StrategyRunBacktest.id.desc())
    )
    return [_backtest_dict(_finish(row)) for row in rows]


def get_backtest(run_id: int, owner: str, backtest_id: int) -> dict:
    """One backtest with its days, for the Compare page."""
    run = _run(run_id, owner)
    row = _session().get(rdb.StrategyRunBacktest, backtest_id)
    if row is None or row.run_id != run.id:
        raise RunError("That backtest does not exist.")
    return _backtest_dict(_finish(row), detail=True)


# --------------------------------------------------------------------------- #
# Live: what the accounts hold now, what was copied, what the sources are doing
# --------------------------------------------------------------------------- #


def _positions(principal: str) -> list[dict]:
    from database.sandbox_db import SandboxPositions

    return [
        {
            "symbol": p.symbol,
            "exchange": p.exchange,
            "quantity": p.quantity,
            "average_price": float(p.average_price or 0),
            "ltp": float(p.ltp or 0),
            "pnl": float(p.pnl or 0),
        }
        for p in SandboxPositions.query.filter(
            SandboxPositions.user_id == principal, SandboxPositions.quantity != 0
        )
    ]


def _stopped(principal: str) -> bool:
    """Whether the account reached a daily loss limit this session."""
    from database.sandbox_db import SandboxFunds
    from sandbox.squareoff_manager import _session_start_utc

    funds = SandboxFunds.query.filter_by(user_id=principal).first()
    hit = funds.loss_limit_hit_at if funds is not None else None
    return hit is not None and hit >= _session_start_utc()


def _today_state(run, version) -> dict:
    """Each account and member as it stands now: capital, limits, holdings, the day so far."""
    from sandbox import accounts

    day = _today()
    rows = {row.seat: row for row in _days(run.id, day)}
    members = _members(version)
    seats = _seats(version, members)
    share = {
        m.seat: rc.allocation(version.capital, m.allocation_kind, m.allocation_value)
        for m in members
    }
    out = []
    for seat, group in seats.items():
        held = _account(run, seat)
        row = rows.get(seat)
        booked = _book(held.principal, day, row.opening_capital) if held and row else None
        positions = _positions(held.principal) if held else []
        limit = accounts.daily_loss_limit(held.principal) if held else None
        out.append(
            {
                "seat": seat,
                "label": group[0].label if seat != SHARED_SEAT else "Shared account",
                "opening": row.opening_capital if row else None,
                "transfer": row.transfer if row else None,
                "limit": row.limit_amount if row else None,
                "loss_limit": float(limit) if limit is not None else None,
                "stopped": _stopped(held.principal) if held else False,
                "net": booked["net"] if booked else None,
                "charges": booked["charges"] if booked else None,
                "trades": booked["trades"] if booked else 0,
                "exposure": sum(abs(p["quantity"]) * p["average_price"] for p in positions),
                "positions": positions,
            }
        )
    allocated = {
        seat: sum((share[m.seat] for m in group), Decimal("0")) for seat, group in seats.items()
    }
    member_rows = []
    for m in members:
        seat = SHARED_SEAT if version.mode == "shared" else m.seat
        row = rows.get(seat)
        capital = (
            Decimal(str(row.opening_capital)) * share[m.seat] / allocated[seat]
            if row and allocated[seat]
            else share[m.seat]
        )
        member_rows.append({"seat": m.seat, "label": m.label, "capital": float(capital)})
    return {"date": day.isoformat(), "opened": bool(rows), "seats": out, "members": member_rows}


def _copies(run, day: date) -> list[dict]:
    """What the Run's accounts copied on ``day``, oldest first, at the source's price."""
    from database.sandbox_db import SandboxCopy, SandboxFollow, SandboxTrades

    follows = {f.id: f for f in SandboxFollow.query.filter_by(run_id=run.id)}
    if not follows:
        return []
    labels = {m.id: m.label for v in _versions(run.id) for m in _members(v)}
    # Copies are stamped by SQLite in UTC; an IST day starts at 18:30 UTC before it.
    start = datetime.combine(day, datetime.min.time()) - timedelta(hours=5, minutes=30)
    copies = (
        SandboxCopy.query.filter(
            SandboxCopy.follow_id.in_(list(follows)),
            SandboxCopy.created_at >= start,
            SandboxCopy.created_at < start + timedelta(days=1),
        )
        .order_by(SandboxCopy.id)
        .all()
    )
    trades = {
        t.tradeid: t
        for t in SandboxTrades.query.filter(
            SandboxTrades.tradeid.in_([c.source_tradeid for c in copies])
        )
    }
    out = []
    for c in copies:
        follow, trade = follows[c.follow_id], trades.get(c.source_tradeid)
        out.append(
            {
                "time": trade.trade_timestamp.strftime("%H:%M:%S") if trade else None,
                "member": labels.get(follow.member_id) or follow.order_name,
                "seat": next(
                    (
                        m.seat
                        for v in _versions(run.id)
                        for m in _members(v)
                        if m.id == follow.member_id
                    ),
                    None,
                ),
                "symbol": trade.symbol if trade else None,
                "action": "BUY" if (c.quantity or 0) > 0 else "SELL",
                "quantity": abs(c.quantity or 0),
                "price": float(trade.price) if trade else None,
                "status": c.status,
                "reason": c.reason,
            }
        )
    return out


def _sources(fingerprints=None, owner: str | None = None) -> list[dict]:
    """The sources trading these configurations (or all of ``owner``'s), and who copies them."""
    import blueprints.python_strategy as host

    session = _session()
    query = session.query(rdb.StrategyRunSource)
    if fingerprints is not None:
        query = query.filter(rdb.StrategyRunSource.fingerprint.in_(list(fingerprints)))
    if owner is not None:
        query = query.filter_by(owner=owner)
    copied_by: dict[str, list[str]] = {}
    for run in session.query(rdb.StrategyRun).filter(
        rdb.StrategyRun.status.in_(("active", "paused"))
    ):
        version = version_in_force(run.id, _today())
        if version is None or version.execution == DIRECT:
            continue
        for m in _members(version):
            copied_by.setdefault(m.fingerprint, []).append(run.name)
    out = []
    for source in query.order_by(rdb.StrategyRunSource.id):
        config = host.get_strategy_config(source.host_id) or {}
        out.append(
            {
                "name": source.name,
                "fingerprint": source.fingerprint,
                "status": source.status,
                "running": bool(config.get("is_running")),
                "reference_capital": source.reference_capital,
                "schedule": (source.settings or {}).get("schedule"),
                "runs": sorted(set(copied_by.get(source.fingerprint, []))),
            }
        )
    return out


def sources(owner: str) -> list[dict]:
    """Every source trading for the owner's Runs: one process per configuration."""
    return _sources(owner=owner)


def _events(run, limit: int = 100) -> list[dict]:
    return [
        {
            "kind": e.kind,
            "detail": e.detail,
            "at": e.created_at.isoformat() if e.created_at else None,
        }
        for e in _session()
        .query(rdb.StrategyRunEvent)
        .filter_by(run_id=run.id)
        .order_by(rdb.StrategyRunEvent.id.desc())
        .limit(limit)
    ]


# --------------------------------------------------------------------------- #
# Accounts: every Sandbox account the user holds, for the Accounts page
# --------------------------------------------------------------------------- #


def accounts_overview(owner: str) -> dict:
    """The main Sandbox account and every account of the owner's, with its money now."""
    from database.sandbox_db import SandboxAccount
    from sandbox import accounts
    from services.research_hosted_service import sandbox_money

    session = _session()
    runs = {a.principal: a.run_id for a in session.query(rdb.StrategyRunAccount)}
    names = {r.id: r.name for r in session.query(rdb.StrategyRun).filter_by(owner=owner)}
    today = _today()
    capital, _leverage = sandbox_money()
    main = accounts.equity(owner)
    rows = []
    for a in SandboxAccount.query.filter_by(owner=owner).order_by(SandboxAccount.id.desc()):
        value = accounts.equity(a.principal)
        run_id = runs.get(a.principal)
        rows.append(
            {
                "token": a.principal.rsplit("~", 1)[1],
                "kind": a.kind,
                "label": a.label,
                "status": a.status,
                "starting_capital": float(a.starting_capital),
                "equity": float(value) if value is not None else None,
                "charges_today": float(accounts.day_charges(a.principal, today)),
                "daily_loss_limit": float(a.daily_loss_limit)
                if a.daily_loss_limit is not None
                else None,
                "run": {"id": run_id, "name": names.get(run_id)} if run_id else None,
                "opened": a.created_at.isoformat() if a.created_at else None,
            }
        )
    return {
        "main": {
            "label": "Main Sandbox account",
            "starting_capital": capital,
            "equity": float(main) if main is not None else None,
        },
        "accounts": rows,
    }


def account_events(owner: str, token: str, limit: int = 200) -> list[dict]:
    """Money moved in or out of one of the owner's accounts, newest first."""
    from database.sandbox_db import SandboxAccount, SandboxAccountEvent

    principal = f"{owner}~{token}"
    if SandboxAccount.query.filter_by(principal=principal, owner=owner).first() is None:
        raise RunError("That Sandbox account does not exist.")
    return [
        {
            "date": e.trade_date.isoformat() if e.trade_date else None,
            "kind": e.kind,
            "amount": float(e.amount),
            "reason": e.reason,
            "reference": e.reference,
        }
        for e in SandboxAccountEvent.query.filter_by(principal=principal)
        .order_by(SandboxAccountEvent.id.desc())
        .limit(limit)
    ]
