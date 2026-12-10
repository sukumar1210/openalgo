"""The Runs pages: each strategy trading a Sandbox account of its own, read from that account alone.

A run's numbers come from its own account's rows, read on the server by its
principal: its trades, its charges, its days and its positions. A sibling run's
account, and the main book, are never mixed in. Money is shown gross, as
charges, and net. No answer carries an account key or principal, since the
owner never holds one. Alongside: the Strategy Dashboard reads a bound
strategy's account (it read the main book only), and an account can be opened
with its fills uncharged, for comparison with the main book's history.
"""

# ruff: noqa: F811  (pytest fixtures imported from test_strategy_accounts are parameters here)

from __future__ import annotations

import inspect
import json
import subprocess
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
import pytz
from flask import session
from test_gthread_sandbox_support import run_in_thread
from test_strategy_accounts import (
    app,
    bind,
    call,
    host,
    market,
    owner,
    principal_of,
)

IST = pytz.timezone("Asia/Kolkata")


@pytest.fixture
def runs(host, monkeypatch):
    """The Runs service over the host fixture's three strategies, and nothing else in this checkout."""
    from services import strategy_runs_service

    monkeypatch.setattr(host.module, "_copy_strategy_configs", lambda: list(host.configs.items()))
    return strategy_runs_service


def fill(principal, action, quantity, ltp, market, tag="e2e"):
    """A CNC market order on BSE RELIANCE, filled at ``ltp`` at once."""
    from sandbox.order_manager import OrderManager

    market["ltp"] = Decimal(str(ltp))
    order = {
        "symbol": "RELIANCE", "exchange": "BSE", "action": action, "quantity": quantity,
        "price_type": "MARKET", "product": "CNC", "strategy": tag,
    }  # fmt: skip
    ok, response, _ = run_in_thread(lambda: OrderManager(principal).place_order(order))
    assert ok, response


def open_two_runs(app, host, market):
    """alpha: bought and sold at a Rs 1,000 profit, charged. res1: still holds 4, uncharged."""
    bind(app, host, "alpha_1510", "alpha_a_1510")
    status, body = call(
        app,
        host,
        "bind_account_route",
        "res1_1510",
        {"label": "res1_1510", "capital": 500000, "charges": False},
    )
    assert status == 200, body
    a, b = principal_of(host, "alpha_1510"), principal_of(host, "res1_1510")
    fill(a, "BUY", 10, 2500, market)
    fill(b, "BUY", 4, 2500, market)
    fill(a, "SELL", 10, 2600, market)
    return a, b


# ---------------------------------------------------------------- the Runs table


def test_PLANTED_each_run_reads_only_its_own_account(app, host, market, runs):
    from sandbox import accounts

    a, b = open_two_runs(app, host, market)
    fill(host.owner, "BUY", 1, 2600, market)  # the main book's own

    seen = runs.overview(host.owner)
    by_id = {row["id"]: row for row in seen["runs"]}
    assert set(by_id) == {"alpha_1510", "res1_1510"}
    assert [s["id"] for s in seen["without_account"]] == ["plain"]

    alpha, res1 = by_id["alpha_1510"], by_id["res1_1510"]
    charged = float(accounts.day_charges(a, datetime.now(IST).date()))
    assert charged > 0
    assert (alpha["trades_today"], alpha["open_positions"]) == (2, 0)
    assert alpha["money"]["total"] == pytest.approx(
        {"gross": 1000.0, "charges": charged, "net": 1000.0 - charged}
    )
    assert alpha["money"]["today"] == pytest.approx(alpha["money"]["total"])
    assert alpha["account"]["charges"] is True
    assert alpha["account"]["opened"].endswith("+05:30"), "an account's dates are IST"

    assert (res1["trades_today"], res1["open_positions"]) == (1, 1)
    assert res1["account"]["charges"] is False
    # Bought 4 at 2,500, worth 2,600 now: open P&L only, and nothing charged.
    assert res1["money"]["total"] == pytest.approx({"gross": 400.0, "charges": 0.0, "net": 400.0})
    assert res1["money"]["capital"] == 500000.0
    assert res1["money"]["equity"] == pytest.approx(500400.0)

    assert seen["totals"]["trades_today"] == 3
    assert seen["totals"]["total"]["net"] == pytest.approx(1400.0 - charged)
    assert seen["main_book"]["trades_today"] == 1, "a run's trades reached the main book's row"
    assert accounts.equity(b) == pytest.approx(Decimal("500400"))


def test_a_day_that_ended_holding_a_position_is_flagged(app, host, market, runs):
    open_two_runs(app, host, market)
    today = datetime.now(IST).date().isoformat()

    [alpha_day] = runs.run_days(host.owner, "alpha_1510")
    [res1_day] = runs.run_days(host.owner, "res1_1510")

    assert (alpha_day["date"], alpha_day["flat_at_close"]) == (today, True)
    assert alpha_day["gross"] - alpha_day["charges"] == pytest.approx(alpha_day["net"])
    assert (res1_day["flat_at_close"], res1_day["gross"]) == (False, 0.0)


def test_PLANTED_no_answer_carries_an_account_key_or_principal(app, host, market, runs):
    a, b = open_two_runs(app, host, market)
    answers = json.dumps(
        [
            runs.overview(host.owner),
            runs.run(host.owner, "alpha_1510"),
            runs.run(host.owner, "plain"),
            runs.trade_history(host.owner, "alpha_1510"),
            runs.run_days(host.owner, "alpha_1510"),
        ],
        default=str,
    )
    for secret in (a, b, a.split("~")[1], b.split("~")[1], "sandbox-"):
        assert secret not in answers


def test_the_runs_still_show_when_the_main_book_cannot_be_read(
    app, host, market, runs, monkeypatch
):
    open_two_runs(app, host, market)

    def unreadable(*args):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(runs, "_main_book", unreadable)
    monkeypatch.setattr(runs, "closed_accounts", unreadable)

    seen = runs.overview(host.owner)
    assert {r["id"] for r in seen["runs"]} == {"alpha_1510", "res1_1510"}
    assert (seen["main_book"], seen["closed_accounts"]) == (None, [])


def test_PLANTED_a_strategy_of_another_owner_is_not_found(app, host, market, runs):
    from services.run_service import RunError

    host.configs["plain"]["user_id"] = "somebody-else"
    with pytest.raises(RunError, match="does not exist"):
        runs.run(host.owner, "plain")
    assert "plain" not in {s["id"] for s in runs.overview(host.owner)["without_account"]}


# ---------------------------------------------------------------- one run


def test_a_runs_page_holds_its_own_positions_orders_trades_and_settings(
    app, host, market, runs, monkeypatch
):
    open_two_runs(app, host, market)
    host.configs["res1_1510"]["env"] = {
        "ALGO_PAPER_RUN": "res1_1510",
        "ALGO_PAPER_EXIT_TIME": "15:10",
    }
    monkeypatch.setenv("ALGO_PAPER_DISASTER_STOP_PCT", "2")
    monkeypatch.delenv("ALGO_SHADOW", raising=False)
    monkeypatch.delenv("ALGO_PAPER_MODEL", raising=False)

    page = runs.run(host.owner, "res1_1510")

    assert page["account_state"] == "open"
    assert page["order_tag"] == "res1_1510" and page["ledger_run_name"] == "res1_1510"
    assert [(p["symbol"], p["quantity"]) for p in page["positions"]] == [("RELIANCE", 4)]
    assert len(page["orderbook"]) == 1 and len(page["tradebook"]) == 1
    assert page["trades_today"] == 1  # the count, as the table shows it
    assert {s["name"]: (s["value"], s["source"]) for s in page["settings"]} == {
        "ALGO_PAPER_DISASTER_STOP_PCT": ("2", "inherited"),
        "ALGO_PAPER_EXIT_TIME": ("15:10", "own"),
        "ALGO_PAPER_MODEL": (None, "unset"),
        "ALGO_PAPER_RUN": ("res1_1510", "own"),
        "ALGO_SHADOW": (None, "unset"),
    }
    assert [e["kind"] for e in page["events"]] == ["open"]  # uncharged: no charge events


def test_a_strategy_without_an_account_shows_what_opening_one_needs(host, runs, monkeypatch):
    monkeypatch.setattr(
        "services.research_hosted_service.open_sandbox_positions",
        lambda sid, owner: [{"symbol": "SBIN", "quantity": 5}],
    )
    host.configs["plain"]["is_running"] = True

    page = runs.run(host.owner, "plain")

    assert page["account_state"] == "none"
    assert page["before_opening"] == {
        "stopped": False,
        "main_book_readable": True,
        "held": ["SBIN"],
        "resting": [],
    }


def test_trade_history_comes_a_page_at_a_time_newest_first(app, host, market, runs, monkeypatch):
    open_two_runs(app, host, market)
    monkeypatch.setattr(runs, "HISTORY_PAGE", 1)

    first, second = (runs.trade_history(host.owner, "alpha_1510", page) for page in (1, 2))

    assert (first["total"], first["pages"]) == (2, 2)
    assert [t["action"] for t in first["trades"] + second["trades"]] == ["SELL", "BUY"]
    assert runs.trade_history(host.owner, "alpha_1510", 9)["page"] == 2


# ---------------------------------------------------------------- the last session


NOW = IST.localize(datetime(2026, 12, 8, 11, 0))  # a Tuesday
TODAY_RUN = (NOW - timedelta(hours=2)).isoformat()
YESTERDAY = (NOW - timedelta(days=1, hours=2)).isoformat()


@pytest.mark.parametrize(
    "config, ended",
    [
        ({"is_running": True, "last_started": TODAY_RUN}, "running"),
        ({"error_message": "Waiting for master contracts", "last_started": YESTERDAY}, "error"),
        (
            {"last_started": YESTERDAY, "last_exited": TODAY_RUN, "last_exit_code": 1},
            "failed",
        ),
        ({"last_started": YESTERDAY, "last_exited": TODAY_RUN, "last_exit_code": 0}, "ended"),
        (
            {"last_started": TODAY_RUN, "last_exited": YESTERDAY, "last_exit_code": 1},
            "on_schedule",
        ),
        ({"last_started": YESTERDAY, "manually_stopped": True}, "by_hand"),
        ({"last_started": YESTERDAY, "last_stopped": YESTERDAY}, "on_schedule"),
        ({}, "never"),
        ({"manually_stopped": True}, "never"),  # a new upload: saved stopped, never started
    ],
)
def test_how_the_last_session_ended(config, ended):
    from services.strategy_runs_service import session_end

    assert session_end(config).value == ended


@pytest.mark.parametrize(
    "config, today",
    [
        ({"is_scheduled": True, "schedule_days": ["tue"], "last_started": TODAY_RUN}, "ran"),
        ({"is_scheduled": True, "schedule_days": ["tue"], "last_started": YESTERDAY}, "no_session"),
        (
            {"is_scheduled": True, "schedule_days": ["tue"], "schedule_start": "12:00"},
            "not_yet",
        ),
        ({"is_scheduled": True, "schedule_days": ["mon"]}, "not_scheduled"),
        (
            {"is_scheduled": True, "schedule_days": ["tue"], "paused_reason": "holiday"},
            "not_scheduled",
        ),
        ({"is_scheduled": False, "schedule_days": ["tue"]}, "not_scheduled"),
        (  # started before midnight with no stop, still running
            {
                "is_running": True,
                "is_scheduled": True,
                "schedule_days": ["tue"],
                "last_started": YESTERDAY,
            },
            "ran",
        ),
    ],
)
def test_no_session_today_is_told_apart_from_a_session_without_trades(config, today):
    from services.strategy_runs_service import today_state

    assert today_state(config, NOW).value == today


def test_a_process_that_ended_on_its_own_records_how(host, monkeypatch):
    class Exited(subprocess.Popen):
        def __init__(self, code):  # no process: only what cleanup reads
            self._child_created = False
            self.returncode = code

        def poll(self):
            return self.returncode

    module = host.module
    monkeypatch.setattr(module, "save_configs", lambda: True)
    monkeypatch.setitem(module.RUNNING_STRATEGIES, "plain", {"process": Exited(1), "pid": 1})
    host.configs["plain"]["is_running"] = True

    module.cleanup_dead_processes()

    config = host.configs["plain"]
    assert (config["is_running"], config["last_exit_code"]) == (False, 1)
    assert config["last_exited"]


# ---------------------------------------------------------------- the endpoints


def get(app, owner_name, view, *args, query=None):
    from blueprints import runs as blueprint

    with app.test_request_context(query_string=query or {}):
        session["user"] = owner_name
        response, status = inspect.unwrap(getattr(blueprint, view))(*args)
    return status, response.get_json()


def test_each_endpoint_answers_for_the_session_user(app, host, market, runs):
    open_two_runs(app, host, market)

    status, body = get(app, host.owner, "runs_overview")
    assert status == 200 and {r["id"] for r in body["data"]["runs"]} == {"alpha_1510", "res1_1510"}
    status, body = get(app, host.owner, "strategy_run", "alpha_1510")
    assert status == 200 and body["data"]["account_state"] == "open"
    status, body = get(app, host.owner, "strategy_run_trades", "alpha_1510", query={"page": "1"})
    assert status == 200 and body["data"]["total"] == 2
    status, body = get(app, host.owner, "strategy_run_days", "alpha_1510")
    assert status == 200 and len(body["data"]) == 1

    assert get(app, host.owner, "strategy_run", "nothing")[0] == 400
    assert get(app, host.owner, "strategy_run_trades", "alpha_1510", query={"page": "x"})[0] == 400
    assert get(app, "somebody-else", "strategy_run", "alpha_1510")[0] == 400


# ---------------------------------------------------------------- opening an account


def test_an_account_opens_uncharged_only_when_asked(app, host):
    from sandbox import accounts

    bind(app, host, "alpha_1510", "alpha_a_1510")
    assert accounts.get(principal_of(host, "alpha_1510"))["charges"] is True
    status, body = call(
        app,
        host,
        "bind_account_route",
        "res1_1510",
        {"label": "res1_1510", "capital": 500000, "charges": "no"},
    )
    assert status == 400 and "charged" in body["message"]


# ---------------------------------------------------------------- the Strategy Dashboard


def test_PLANTED_the_strategy_dashboard_counts_a_bound_strategys_account(
    app, host, market, monkeypatch
):
    from services import strategy_performance_service as performance

    # The host's strategies, as the dashboard reads them (research links are not under test).
    monkeypatch.setattr(
        performance,
        "_python_strategies",
        lambda: [
            (sid, c["name"], {c["name"]}, performance.start_capital(c))
            for sid, c in host.configs.items()
        ],
    )
    bind(app, host, "alpha_1510", "alpha_a_1510")
    a = principal_of(host, "alpha_1510")
    fill(a, "BUY", 10, 2500, market, tag="alpha_1510")
    fill(a, "SELL", 10, 2600, market, tag="alpha_1510")

    rows = performance.performance(host.owner)["strategies"]
    [row] = [r for r in rows if r["key"] == "python:alpha_1510"]
    assert row["summary"]["trades"] == 2
    assert row["summary"]["gross_pnl"] == pytest.approx(1000.0)
    assert [f["action"] for f in performance.ledger(host.owner, row["key"])] == ["SELL", "BUY"]
    # Its own declared capital is never moved by its account's P&L, which stays with the account.
    config = host.configs["alpha_1510"]
    tomorrow = datetime.now(IST).date() + timedelta(days=1)
    assert performance.strategy_capital(host.owner, "alpha_1510", config, tomorrow) == (
        performance.start_capital(config)
    )
