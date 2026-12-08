"""
Runs: each Python strategy that trades a Sandbox account of its own, as the Runs pages show it.

A run is a strategy bound to an account (blueprints/python_strategy.py, POST
/python/account/<id>). This module only reads. Every number comes from the
account's own rows, read on the server by its principal, so no page ever holds
the account's key: the owner never has one, and these pages must not hand one
out.

Money is shown three ways: gross (what the trades made), the charges the
account paid on its fills, and net (gross less charges). Gross is what
compares with the main book's history, which is never charged; net compares
with the Strategy Dashboard's net, which deducts the same modelled charges
(portfolio/strategy_pnl.fill_charges).

The planned runs are intraday (flat by the 15:15 square-off), so a day's
result is its closed trades. A day that ended holding a position is flagged
rather than valued, since its open P&L at that close was never recorded.
"""

from __future__ import annotations

import os
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from enum import Enum

import pytz

from services.run_service import RunError
from utils.logging import get_logger

logger = get_logger(__name__)

IST = pytz.timezone("Asia/Kolkata")

#: Account events that move capital in or out (sandbox_db.SandboxAccountEvent.kind).
#: Charges are the other kind, and they are a cost, not capital.
CAPITAL_EVENTS = frozenset({"open", "deposit", "withdraw", "transfer"})
CHARGE_EVENT = "charges"
#: A trade-history page: enough for a month of a busy intraday run.
HISTORY_PAGE = 100
#: Exchange-closed pauses the host records (blueprints/python_strategy.get_schedule_status).
CLOSED_DAY_PAUSES = frozenset({"holiday", "weekend"})
#: The schedule start the host assumes when none is saved.
DEFAULT_START = "09:00"

NOT_FOUND = "That strategy does not exist."
ACCOUNT_UNREADABLE = "This run's account could not be read just now. Refresh in a minute."


class SessionEnd(Enum):
    """How a run's last session ended, as the Runs pages say it."""

    RUNNING = "running"
    ERROR = "error"  # the host refused or stopped it with a message of its own
    FAILED = "failed"  # the script exited with a failure code before its stop
    ENDED = "ended"  # the script exited by itself before its stop
    BY_HAND = "by_hand"
    ON_SCHEDULE = "on_schedule"
    NEVER = "never"


class Today(Enum):
    """Whether a run has had a session today: 'no session' is kept apart from 'ran, no trade'."""

    RAN = "ran"
    NOT_YET = "not_yet"  # a trading day, before its start time
    NO_SESSION = "no_session"  # a trading day past its start time, and it never started
    NOT_SCHEDULED = "not_scheduled"  # not one of its days, or the exchange is closed


def _moment(value) -> datetime | None:
    """A host timestamp (ISO text) as an IST datetime; naive ones are IST already."""
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return IST.localize(moment) if moment.tzinfo is None else moment.astimezone(IST)


def _exited_after_start(config: dict) -> bool:
    exited, started = _moment(config.get("last_exited")), _moment(config.get("last_started"))
    return exited is not None and (started is None or exited >= started)


#: Checked in order; the first that holds says how the last session ended.
#: A table, so a new way to end is a new row, not another branch.
SESSION_END_RULES = (
    (lambda c: bool(c.get("is_running")), SessionEnd.RUNNING),
    (lambda c: bool(c.get("error_message")), SessionEnd.ERROR),
    (
        lambda c: _exited_after_start(c) and c.get("last_exit_code") not in (0, None),
        SessionEnd.FAILED,
    ),
    (_exited_after_start, SessionEnd.ENDED),
    # A new upload is saved stopped: one that never started was stopped by nobody.
    (lambda c: not c.get("last_started"), SessionEnd.NEVER),
    (lambda c: bool(c.get("manually_stopped")), SessionEnd.BY_HAND),
    (lambda c: bool(c.get("last_started")), SessionEnd.ON_SCHEDULE),
)


def session_end(config: dict) -> SessionEnd:
    return next((end for holds, end in SESSION_END_RULES if holds(config)), SessionEnd.NEVER)


def today_state(config: dict, now: datetime) -> Today:
    started = _moment(config.get("last_started"))
    # Running counts as today's session, even one started before midnight with no stop.
    if config.get("is_running") or (started is not None and started.date() == now.date()):
        return Today.RAN
    days = [d.lower() for d in config.get("schedule_days") or []]
    weekday = now.strftime("%a").lower()
    if (
        not config.get("is_scheduled")
        or config.get("paused_reason") in CLOSED_DAY_PAUSES
        or (days and weekday not in days)
    ):
        return Today.NOT_SCHEDULED
    if now.strftime("%H:%M") < (config.get("schedule_start") or DEFAULT_START):
        return Today.NOT_YET
    return Today.NO_SESSION


# --------------------------------------------------------------------------- #
# One account's money and days
# --------------------------------------------------------------------------- #


def _trades(principal: str) -> list[dict]:
    from services.strategy_performance_service import sandbox_trades

    return sandbox_trades(principal)


def _fills(trades: list[dict]) -> list[dict]:
    """Every trade in an account is its run's own: no order name has to claim it."""
    from portfolio.strategy_pnl import attribute

    return attribute(trades, {t["strategy"] for t in trades})


def _events(principal: str) -> list:
    from database.sandbox_db import SandboxAccountEvent

    return SandboxAccountEvent.query.filter_by(principal=principal).all()


def _flat_at_close(fills: list[dict]) -> dict[str, bool]:
    """Each trading day: whether the account held nothing once its last fill of the day was in."""
    held: dict[tuple, int] = defaultdict(int)
    flat: dict[str, bool] = {}
    for fill in sorted(fills, key=lambda f: f["timestamp"]):
        held[(fill["symbol"], fill["exchange"], fill["product"])] += int(fill["qty"])
        flat[fill["timestamp"].date().isoformat()] = not any(held.values())
    return flat


def days(principal: str, today: date, trades: list[dict] | None = None) -> list[dict]:
    """The account's trading days, oldest first: gross, the charges it paid, net, and whether it closed flat."""
    from portfolio.strategy_pnl import daily_results

    fills = _fills(_trades(principal) if trades is None else trades)
    paid: dict[str, Decimal] = defaultdict(Decimal)
    for event in _events(principal):
        if event.kind == CHARGE_EVENT and event.trade_date is not None:
            paid[event.trade_date.isoformat()] -= Decimal(str(event.amount))
    flat = _flat_at_close(fills)
    out, gross_total, net_total = [], 0.0, 0.0
    for day in daily_results(fills, today):
        charges = float(paid.get(day["date"], Decimal("0")))
        gross, net = day["pnl"], day["pnl"] - charges
        gross_total, net_total = gross_total + gross, net_total + net
        out.append(
            {
                "date": day["date"],
                "gross": gross,
                "charges": charges,
                "net": net,
                "trades": day["trades"],
                "flat_at_close": flat.get(day["date"], True),
                "cumulative_gross": gross_total,
                "cumulative_net": net_total,
            }
        )
    return out


def money(principal: str, today: date, daily: list[dict]) -> dict:
    """What the account holds and has made, today and in all, gross, charges and net.

    Totals are measured from the account's worth against the capital put in, so
    they include the open P&L of anything held now; today is today's closed
    trades plus that open P&L.
    """
    from sandbox import accounts
    from sandbox.fund_manager import read_funds_snapshot

    snapshot = read_funds_snapshot(principal)
    values = snapshot.values if snapshot is not None else {}
    capital_in = Decimal("0")
    charges_total = Decimal("0")
    for event in _events(principal):
        amount = Decimal(str(event.amount))
        if event.kind in CAPITAL_EVENTS:
            capital_in += amount
        elif event.kind == CHARGE_EVENT:
            charges_total -= amount
    worth = accounts.equity(principal) or Decimal("0")
    unrealized = float(values.get("unrealized_pnl") or 0)
    net_total = float(worth - capital_in)
    charges_today = float(accounts.day_charges(principal, today))
    closed_today = next((d["gross"] for d in daily if d["date"] == today.isoformat()), 0.0)
    gross_today = closed_today + unrealized
    return {
        "capital": float(capital_in),
        "equity": float(worth),
        "cash": float(values.get("available_balance") or 0),
        "margin_used": float(values.get("used_margin") or 0),
        "unrealized": unrealized,
        "today": {
            "gross": gross_today,
            "charges": charges_today,
            "net": gross_today - charges_today,
        },
        "total": {
            "gross": net_total + float(charges_total),
            "charges": float(charges_total),
            "net": net_total,
        },
    }


def _open_positions(principal: str) -> list[dict]:
    """The account's positions, valued at live prices (the positionbook's own path)."""
    from sandbox.position_manager import PositionManager

    ok, response, _status = PositionManager(principal).get_open_positions(update_mtm=True)
    return list(response.get("data") or []) if ok else []


# --------------------------------------------------------------------------- #
# Strategies and their accounts
# --------------------------------------------------------------------------- #


def _host():
    import blueprints.python_strategy as host

    return host


def _settings(config: dict) -> list[dict]:
    """The per-run settings: the strategy's own value, or the .env value its run inherits.

    Only the names in STRATEGY_SETTING_NAMES are ever read from the environment.
    """
    own = config.get("env") if isinstance(config.get("env"), dict) else {}
    out = []
    for name in sorted(_host().STRATEGY_SETTING_NAMES):
        if name in own:
            out.append({"name": name, "value": own[name], "source": "own"})
        elif os.environ.get(name):
            out.append({"name": name, "value": os.environ[name], "source": "inherited"})
        else:
            out.append({"name": name, "value": None, "source": "unset"})
    return out


def _identity(strategy_id: str, config: dict) -> dict:
    host = _host()
    status, message = host.strategy_status(config)
    return {
        "id": strategy_id,
        "name": config.get("name") or strategy_id,
        "order_tag": config.get("name") or strategy_id,  # what its orders are tagged with
        "file_name": config.get("file_name", ""),
        "exchange": config.get("exchange"),
        "mode": host.mode_of(config),
        "status": status,
        "status_message": message,
        "is_running": bool(config.get("is_running")),
        "schedule": {
            "start": config.get("schedule_start"),
            "stop": config.get("schedule_stop"),
            "days": config.get("schedule_days") or [],
            "on": bool(config.get("is_scheduled")),
        },
    }


def _last_session(config: dict, daily: list[dict], now: datetime) -> dict:
    """The last session: when, how it ended, what it made; and whether today had one."""
    started = _moment(config.get("last_started"))
    day = started.date().isoformat() if started else None
    result = next((d for d in daily if d["date"] == day), None)
    return {
        "date": day,
        "ended": session_end(config).value,
        "error": config.get("error_message") or None,
        "exit_code": config.get("last_exit_code"),
        "traded": result is not None,
        "gross": result["gross"] if result else 0.0,
        "charges": result["charges"] if result else 0.0,
        "net": result["net"] if result else 0.0,
        "today": today_state(config, now).value,
    }


def _owned(owner: str) -> list[tuple[str, dict]]:
    """The owner's Python strategies (a Run's sources are shown with their Run, not here)."""
    from utils.strategy_mode import is_run_entry

    return [
        (sid, config)
        for sid, config in _host()._copy_strategy_configs()
        if not is_run_entry(config) and config.get("user_id") in (owner, None)
    ]


def _config(owner: str, strategy_id: str) -> dict:
    found = dict(_owned(owner)).get(strategy_id)
    if found is None:
        raise RunError(NOT_FOUND)
    return found


def _row(strategy_id: str, config: dict, principal: str, account: dict, now: datetime) -> dict:
    """One run as the Runs table lists it."""
    today = now.date()
    trades = _trades(principal)
    daily = days(principal, today, trades)
    held = [p for p in _open_positions(principal) if p.get("quantity")]
    return {
        **_identity(strategy_id, config),
        "account": {
            "label": account["label"],
            "starting_capital": account["starting_capital"],
            "charges": account["charges"],
            "opened": account.get("opened"),
            "status": account["status"],
        },
        "money": money(principal, today, daily),
        "open_positions": len(held),
        "trades_today": sum(1 for t in trades if t["timestamp"].date() == today),
        "last_session": _last_session(config, daily, now),
        "curve": [
            {"date": d["date"], "net": d["cumulative_net"], "gross": d["cumulative_gross"]}
            for d in daily
        ],
    }


def _main_book(owner: str, now: datetime) -> dict | None:
    """The main Sandbox book, beside the runs for comparison: never charged."""
    from sandbox.fund_manager import read_funds_snapshot

    snapshot = read_funds_snapshot(owner)
    if snapshot is None:
        return None
    today = now.date()
    trades = _trades(owner)
    daily = days(owner, today, trades)  # a main book has no events: its charges are 0
    values = snapshot.values
    capital = float(values.get("total_capital") or 0)
    unrealized = float(values.get("unrealized_pnl") or 0)
    worth = (
        float(values.get("available_balance") or 0)
        + float(values.get("used_margin") or 0)
        + unrealized
    )
    closed_today = next((d["gross"] for d in daily if d["date"] == today.isoformat()), 0.0)
    return {
        "capital": capital,
        "equity": worth,
        "today": closed_today + unrealized,
        "total": worth - capital,
        "trades_today": sum(1 for t in trades if t["timestamp"].date() == today),
    }


def overview(owner: str, now: datetime | None = None) -> dict:
    """Every run with an account of its own, the totals, the main book, and the strategies without one."""
    host = _host()
    from sandbox import accounts

    now = now or datetime.now(IST)
    rows, unavailable, unbound = [], [], []
    for sid, config in _owned(owner):
        bound = host._bound_account(config)
        if bound.state is host.AccountState.OPEN:
            try:
                rows.append(_row(sid, config, bound.principal, accounts.get(bound.principal), now))
            except Exception:  # one unreadable account must not hide every other run
                logger.exception("Runs: the account of strategy %s could not be read", sid)
                unavailable.append(
                    {"id": sid, "name": config.get("name") or sid, "message": ACCOUNT_UNREADABLE}
                )
        elif bound.state is host.AccountState.UNAVAILABLE:
            unavailable.append(
                {
                    "id": sid,
                    "name": config.get("name") or sid,
                    "message": bound.unavailable_because,
                }
            )
        else:
            unbound.append({"id": sid, "name": config.get("name") or sid})
    totals = {
        "capital": sum(r["money"]["capital"] for r in rows),
        "equity": sum(r["money"]["equity"] for r in rows),
        "open_positions": sum(r["open_positions"] for r in rows),
        "trades_today": sum(r["trades_today"] for r in rows),
        **{
            period: {
                part: sum(r["money"][period][part] for r in rows)
                for part in ("gross", "charges", "net")
            }
            for period in ("today", "total")
        },
    }
    return {
        "runs": rows,
        "totals": totals,
        "main_book": _or_else(lambda: _main_book(owner, now), None, "the main book"),
        "unavailable": unavailable,
        "without_account": unbound,
        "closed_accounts": _or_else(lambda: closed_accounts(owner), [], "the closed accounts"),
    }


def _or_else(read, fallback, what: str):
    """A part of the Runs table beside the runs themselves: when it cannot be read, the runs still show."""
    try:
        return read()
    except Exception:
        logger.exception("Runs: %s could not be read", what)
        return fallback


def closed_accounts(owner: str) -> list[dict]:
    """Strategy accounts closed since, with what each ended on."""
    from database.sandbox_db import SandboxAccount
    from sandbox import accounts

    out = []
    for row in SandboxAccount.query.filter_by(owner=owner, kind="strategy", status="closed"):
        account = accounts.get(row.principal)
        worth = accounts.equity(row.principal)
        capital_in = sum(
            (Decimal(str(e.amount)) for e in _events(row.principal) if e.kind in CAPITAL_EVENTS),
            Decimal("0"),
        )
        out.append(
            {
                "label": account["label"],
                "opened": account["opened"],
                "closed": account["closed"],
                "starting_capital": account["starting_capital"],
                "net": float(worth - capital_in) if worth is not None else None,
            }
        )
    return out


def run(owner: str, strategy_id: str, now: datetime | None = None) -> dict:
    """One strategy's run page: its account and everything in it, or what opening one needs."""
    host = _host()
    from sandbox import accounts
    from sandbox.order_manager import OrderManager
    from sandbox.position_manager import PositionManager

    now = now or datetime.now(IST)
    config = _config(owner, strategy_id)
    settings = _settings(config)
    ledger_run = next(s["value"] for s in settings if s["name"] == "ALGO_PAPER_RUN")
    base = {
        **_identity(strategy_id, config),
        "settings": settings,
        "ledger_run_name": ledger_run,
    }
    bound = host._bound_account(config)
    if bound.state is host.AccountState.UNAVAILABLE:
        return {**base, "account_state": "unavailable", "message": bound.unavailable_because}
    if bound.state is not host.AccountState.OPEN:
        return {
            **base,
            "account_state": "none",
            "before_opening": before_opening(owner, strategy_id, config),
        }

    principal = bound.principal
    account = accounts.get(principal)
    row = _row(strategy_id, config, principal, account, now)
    _ok, orders, _ = OrderManager(principal).get_orderbook()
    _ok, trades, _ = PositionManager(principal).get_tradebook()
    return {
        **row,
        "settings": settings,
        "ledger_run_name": ledger_run,
        "account_state": "open",
        "positions": _open_positions(principal),
        "orderbook": list(((orders or {}).get("data") or {}).get("orders") or []),
        "tradebook": list((trades or {}).get("data") or []),
        "events": _money_events(principal),
    }


def before_opening(owner: str, strategy_id: str, config: dict) -> dict:
    """What has to be true before an account can be opened, checked now.

    The same checks the bind refuses on (blueprints/python_strategy.bind_account_route),
    shown before the button rather than after it.
    """
    from services.research_hosted_service import open_sandbox_orders, open_sandbox_positions

    try:
        held = open_sandbox_positions(strategy_id, owner=owner)
        resting = open_sandbox_orders(strategy_id, owner=owner)
        readable = True
    except Exception:
        logger.exception("Runs: the main book of strategy %s could not be read", strategy_id)
        held, resting, readable = [], [], False
    return {
        "stopped": not config.get("is_running"),
        "main_book_readable": readable,
        "held": sorted({p["symbol"] for p in held}),
        "resting": sorted({o["symbol"] for o in resting}),
    }


def _money_events(principal: str) -> list[dict]:
    """Money moved in or out of the account, newest first: openings, deposits, withdrawals, charges."""
    from database.sandbox_db import SandboxAccountEvent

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
        .limit(500)
    ]


def trade_history(owner: str, strategy_id: str, page: int = 1) -> dict:
    """The run's account's trades, newest first, a page at a time."""
    host = _host()
    config = _config(owner, strategy_id)
    bound = host._bound_account(config)
    if bound.state is not host.AccountState.OPEN:
        return {"trades": [], "page": 1, "pages": 0, "total": 0}
    trades = list(reversed(_trades(bound.principal)))
    pages = max(1, -(-len(trades) // HISTORY_PAGE))
    page = min(max(1, page), pages)
    chunk = trades[(page - 1) * HISTORY_PAGE : page * HISTORY_PAGE]
    return {
        "trades": [{**t, "timestamp": t["timestamp"].strftime("%Y-%m-%d %H:%M:%S")} for t in chunk],
        "page": page,
        "pages": pages,
        "total": len(trades),
    }


def run_days(owner: str, strategy_id: str, now: datetime | None = None) -> list[dict]:
    """The run's account's days, oldest first: gross, charges, net, flat at close, cumulative."""
    host = _host()
    config = _config(owner, strategy_id)
    bound = host._bound_account(config)
    if bound.state is not host.AccountState.OPEN:
        return []
    return days(bound.principal, (now or datetime.now(IST)).date())
