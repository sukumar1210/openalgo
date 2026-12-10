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
from datetime import date, datetime, timedelta
from decimal import Decimal
from itertools import groupby

import pytz

from database import research_db as rdb
from portfolio import run_capital as rc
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
        raise RunError("That Run does not exist.")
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


def _definition(owner: str, name: str, capital, mode, policy, limit, members, loss_limit_pct):
    """Check a Run's definition and freeze each member's configuration."""
    from services.research_hosted_service import _host_configs, _latest_version, follow
    from services.symbol_list_service import get_list

    name = (name or "").strip()
    if not name or len(name) > 60:
        raise RunError("Give the Run a name of up to 60 characters.")
    try:
        capital = float(capital)
    except (TypeError, ValueError):
        capital = 0.0
    if capital <= 0:
        raise RunError("Give the Run some capital.")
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
        loss_limit_pct = float(loss_limit_pct)
        if not 0 < loss_limit_pct <= 100:
            raise RunError("A daily loss limit is a percentage between 0 and 100.")
    if not members:
        raise RunError("Add at least one strategy to the Run.")

    hosted = _host_configs()
    frozen, seats = [], set()
    session = _session()
    for raw in members:
        script_id = raw.get("script_id")
        config = hosted.get(script_id)
        if config is None:
            raise RunError("A strategy in this Run no longer exists at Python Strategies.")
        label = (raw.get("label") or config.get("name") or script_id).strip()[:60]
        seat = _seat(script_id, label)
        if seat in seats:
            raise RunError(f"{label} is in the Run twice. Give the second one another label.")
        seats.add(seat)
        exchange = (config.get("exchange") or "NSE").upper()
        if exchange not in EXCHANGES:
            raise RunError(f"{label} trades {exchange}. Runs take NSE and BSE strategies for now.")
        if not config.get("schedule_start"):
            raise RunError(f"Give {label} a schedule on its Schedule tab first.")
        kind = raw.get("allocation_kind")
        try:
            value = float(raw.get("allocation_value"))
        except (TypeError, ValueError):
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
            "schedule": {
                "start": config["schedule_start"],
                "stop": config.get("schedule_stop"),
                "days": [d.lower()[:3] for d in config.get("schedule_days") or []],
            },
            "symbols": list(chosen["symbols"]) if chosen else [],
            "script_name": config.get("name") or script_id,
            "file_name": version.dist_name,
            "code_hash": version.code_hash,
        }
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
                "order_name": f"{name} / {label}"[:100],
            }
        )
    return name, capital, loss_limit_pct, frozen


def _add_version(run, effective_from: date, capital, mode, policy, limit, loss_limit_pct, members):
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
    )
    session = _session()
    session.add(version)
    session.flush()
    for member in members:
        session.add(rdb.StrategyRunMember(version_id=version.id, **member))
    return version


def create(owner, name, *, capital, mode, policy, limit, members, loss_limit_pct=None) -> dict:
    """Define a Run. It trades once started."""
    from sandbox.accounts import enabled

    if not enabled():
        raise RunError("Runs need Sandbox accounts. Set SANDBOX_ACCOUNTS_ENABLED to true.")
    session = _session()
    name, capital, loss_limit_pct, frozen = _definition(
        owner, name, capital, mode, policy, limit, members, loss_limit_pct
    )
    if session.query(rdb.StrategyRun).filter_by(owner=owner, name=name).first():
        raise RunError(f"A Run named {name} already exists.")
    try:
        run = rdb.StrategyRun(owner=owner, name=name, status="draft")
        session.add(run)
        session.flush()
        _add_version(run, _today(), capital, mode, policy, limit, loss_limit_pct, frozen)
        _event(run.id, "created")
        session.commit()
    except Exception:
        session.rollback()
        raise
    return get(run.id, owner)


def edit(run_id, owner, *, capital, mode, policy, limit, members, loss_limit_pct=None) -> dict:
    """Change a Run. A draft changes at once; a trading Run from its next trading day."""
    session = _session()
    run = _run(run_id, owner)
    if run.status == "stopped":
        raise RunError("This Run has stopped. Start a new one instead.")
    current = version_in_force(run.id, _today()) or _versions(run.id)[-1]
    if mode != current.mode:
        raise RunError("A Run cannot change between Isolated and Shared. Start a new Run.")
    _name, capital, loss_limit_pct, frozen = _definition(
        owner, run.name, capital, mode, policy, limit, members, loss_limit_pct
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
        _add_version(run, effective, capital, mode, policy, limit, loss_limit_pct, frozen)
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


def _ensure_source(run, member, allocated: Decimal) -> rdb.StrategyRunSource:
    """The source trading this member's configuration, started if it was not."""
    import blueprints.python_strategy as host
    from database.auth_db import get_api_key_for_tradingview
    from research.script_replay import launcher_release
    from sandbox import accounts
    from services.research_hosted_service import version_copy

    session = _session()
    source = session.query(rdb.StrategyRunSource).filter_by(fingerprint=member.fingerprint).first()
    settings = member.settings
    # A launcher runs whichever release is installed; the Run froze the one it was defined on.
    script = session.get(rdb.ResearchStrategyVersion, member.strategy_version_id)
    if script is not None and script.dist_version:
        installed = launcher_release(version_copy(settings["code_hash"], settings["file_name"]))
        if installed != script.dist_version:
            raise RunError(
                f"{member.label} was added to this Run on {script.dist_version}, and {installed} "
                "is installed now. Edit the Run and save it to take the installed release; it "
                "trades from the next trading day."
            )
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


def open_day(run_id: int, day: date) -> None:
    """Set every seat's capital for ``day`` and point its follows at today's scale.

    Idempotent: the decision is recorded once, as the day's rows, and each
    transfer carries a reference, so running it again repeats nothing.
    """
    from sandbox import accounts

    session = _session()
    run = session.get(rdb.StrategyRun, run_id)
    if run is None or run.status != "active" or not _is_trading_day(day):
        return
    version = version_in_force(run.id, day)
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
    if not rows:
        closing = {}
        for seat in seats:
            held = _account(run, seat)
            value = accounts.equity(held.principal) if held else None
            if value is not None:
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
        for member in group:
            share = rc.allocation(version.capital, member.allocation_kind, member.allocation_value)
            capital = Decimal(str(row.opening_capital)) * share / allocated[seat]
            source = _ensure_source(run, member, share)
            _follow_member(run, version, member, source, principal, capital, row.limit_amount)
            keep.add((principal, member.order_name))
    _stop_following(run, keep)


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
        if version is not None:
            needed |= {m.fingerprint for m in _members(version)}
    return needed


def retire_sources(day: date) -> None:
    """Stop the sources no active Run trades on ``day``; they start again if needed."""
    import blueprints.python_strategy as host

    needed = _needed_fingerprints(day)
    session = _session()
    for source in session.query(rdb.StrategyRunSource).filter_by(status="active"):
        if source.fingerprint not in needed:
            host.remove_source(source.host_id)
            source.status = "stopped"
            logger.info("Run source %s retired: no Run trades it from %s", source.name, day)
    session.commit()


def open_days(now: datetime | None = None) -> None:
    """Open today's day for every active Run (the 09:05 job, and at start-up)."""
    day = (now or datetime.now(IST)).date()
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
        open_day(run.id, now.date())
    return get(run.id, owner)


def pause(run_id: int, owner: str) -> dict:
    """Stop copying into the Run's accounts. What they hold stays until the square-off."""
    session = _session()
    run = _run(run_id, owner)
    if run.status != "active":
        raise RunError("Only a trading Run can be paused.")
    _stop_following(run)
    run.status = "paused"
    _event(run.id, "paused")
    session.commit()
    return get(run.id, owner)


def kill(run_id: int, owner: str) -> dict:
    """Pause the Run and close everything its accounts hold, now."""
    from sandbox.squareoff_manager import SquareOffManager

    run = _run(run_id, owner)
    if run.status == "active":
        pause(run_id, owner)
    manager = SquareOffManager()
    for held in _session().query(rdb.StrategyRunAccount).filter_by(run_id=run.id):
        manager._flatten_mis(held.principal)
    _event(run.id, "killed")
    _session().commit()
    return get(run.id, owner)


def stop(run_id: int, owner: str) -> dict:
    """End a Run for good. Its accounts keep their history; nothing new is copied."""
    session = _session()
    run = _run(run_id, owner)
    if run.status == "stopped":
        return get(run.id, owner)
    _stop_following(run)
    run.status = "stopped"
    _event(run.id, "stopped")
    session.commit()
    return get(run.id, owner)


def delete(run_id: int, owner: str) -> None:
    """Delete a Run that never traded. One that did is stopped instead, keeping its record."""
    session = _session()
    run = _run(run_id, owner)
    if run.status != "draft":
        raise RunError("A Run that has traded keeps its record. Stop it instead.")
    session.query(rdb.StrategyRunBacktest).filter_by(run_id=run.id).delete()
    for version in _versions(run.id):
        session.query(rdb.StrategyRunMember).filter_by(version_id=version.id).delete()
        session.delete(version)
    session.query(rdb.StrategyRunEvent).filter_by(run_id=run.id).delete()
    session.delete(run)
    session.commit()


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
    return {
        "id": run.id,
        "name": run.name,
        "status": run.status,
        "version": _version_dict(current),
        "upcoming": _version_dict(upcoming[-1]) if upcoming else None,
        "accounts": {
            a.seat: a.principal
            for a in session.query(rdb.StrategyRunAccount).filter_by(run_id=run.id)
        },
        "days": days,
        "today": _today_state(run, current),
        **(
            {
                "copies": _copies(run, today),
                "sources": _sources({m.fingerprint for m in _members(current)}),
                "events": _events(run),
            }
            if detail
            else {}
        ),
    }


def list_runs(owner: str) -> list[dict]:
    session = _session()
    return [
        get(run.id, owner)
        for run in session.query(rdb.StrategyRun)
        .filter_by(owner=owner)
        .order_by(rdb.StrategyRun.created_at.desc())
    ]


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
        for m in _members(version) if version else []:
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
