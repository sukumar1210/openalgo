"""Fixtures for the research tests: a fresh research database per test, and a Runs world."""

import importlib
import uuid
from datetime import date

import pytest

#: The day the Runs tests trade (a Thursday), and the next.
DAY1 = date(2026, 10, 15)
DAY2 = date(2026, 10, 16)
SCRIPT = "print('a strategy')\n"


@pytest.fixture
def research_db(tmp_path, monkeypatch):
    """research.db on its own file under tmp_path, with every table created.

    Reloading swaps the module's engine and session in place, so the service
    module, which holds a reference to this module rather than to its engine,
    sees the fresh database without being reloaded itself.
    """
    monkeypatch.setenv("RESEARCH_DATABASE_URL", f"sqlite:///{tmp_path / 'research.db'}")
    import database.research_db as module

    module = importlib.reload(module)
    module.init_db()
    yield module
    module.db_session.remove()
    module.engine.dispose()


@pytest.fixture
def reliance():
    """RELIANCE on NSE in the symbol master, which an order is refused without.

    The test database outlives a run, so without this a test passes where some
    other suite has left the symbol behind and fails in a fresh checkout.
    """
    from database.symbol import SymToken, init_db
    from database.symbol import db_session as symbol_session

    init_db()
    if SymToken.query.filter_by(symbol="RELIANCE", exchange="NSE").first() is None:
        symbol_session.add(
            SymToken(
                symbol="RELIANCE", brsymbol="RELIANCE-EQ", name="RELIANCE INDUSTRIES",
                exchange="NSE", brexchange="NSE", token="2885", lotsize=1,
                instrumenttype="EQ", tick_size=0.05,
            )
        )  # fmt: skip
        symbol_session.commit()


def _config(name, start="09:20"):
    return {
        "name": name,
        "exchange": "NSE",
        "schedule_start": start,
        "schedule_stop": "15:10",
        "schedule_days": ["mon", "tue", "wed", "thu", "fri"],
    }


class RecordedHost:
    """The strategy host, recorded: entries kept in a dict, no process ever started.

    Every call lands in one ordered ``log``, so a test can assert what happened
    before what. ``stop_result`` is what a stop answers, and ``alive`` the
    entries the host would still see as running after one.
    """

    def __init__(self):
        self.entries: dict[str, dict] = {}
        self.log: list[tuple[str, str]] = []
        self.add: list[tuple[str, dict]] = []
        self.remove: list[str] = []
        self.stop_result = (True, "Strategy stopped")
        self.alive: set[str] = set()
        self.running: set[str] = set()

    def add_source(self, host_id, **kw):
        self.log.append(("add", host_id))
        self.add.append((host_id, kw))
        entry = self.entries.setdefault(host_id, {"is_running": False})
        entry.update(kw)
        entry.pop("manually_stopped", None)
        for key in ("is_error", "error_message", "error_time"):
            entry.pop(key, None)

    def remove_source(self, host_id):
        """As the host's: an entry whose process would not stop is kept, unstamped."""
        self.log.append(("remove", host_id))
        self.remove.append(host_id)
        stopped, _message = self.stop_result
        if not stopped and host_id in self.alive and host_id in self.entries:
            self.entries[host_id]["run_day"] = None
            return False
        self.entries.pop(host_id, None)
        return True

    def run_member_entries(self, run_id):
        return [
            (sid, dict(entry))
            for sid, entry in self.entries.items()
            if entry.get("kind") == "run_member" and entry.get("run_id") == run_id
        ]

    def clear_run_day(self, host_id):
        self.log.append(("clear", host_id))
        if host_id not in self.entries:
            return False
        self.entries[host_id]["run_day"] = None
        return True

    def stop_strategy_process(self, host_id, keep_record=False):
        self.log.append(("stop", host_id))
        return self.stop_result

    def may_still_be_running(self, host_id):
        return host_id in self.alive

    def is_running(self, host_id, config):
        return host_id in self.running


@pytest.fixture
def world(research_db, reliance, tmp_path, monkeypatch):
    """A research database, two scripts at /python, and a recorded host."""
    import blueprints.python_strategy as host_module
    import services.research_hosted_service as hosted
    from database.sandbox_db import (
        SandboxAccount,
        SandboxAccountEvent,
        SandboxCopy,
        SandboxFollow,
        SandboxFunds,
        SandboxOrders,
        SandboxPositions,
        SandboxTrades,
        db_session,
        init_db,
    )
    from sandbox import accounts
    from services import run_service

    monkeypatch.setenv("SANDBOX_ACCOUNTS_ENABLED", "true")
    monkeypatch.setenv("RESEARCH_DATA_DIR", str(tmp_path / "data"))
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    for script_id in ("alpha", "beta"):
        (scripts / f"{script_id}.py").write_text(SCRIPT + f"# {script_id}\n")
    monkeypatch.setattr(hosted, "SCRIPT_DIR", scripts)
    configs = {"alpha": _config("Alpha"), "beta": _config("Beta")}
    monkeypatch.setattr(hosted, "_host_configs", lambda: {k: dict(v) for k, v in configs.items()})
    monkeypatch.setattr("database.auth_db.get_api_key_for_tradingview", lambda user: "key")
    monkeypatch.setattr(run_service, "_is_trading_day", lambda day: day.weekday() < 5)
    monkeypatch.setattr(run_service, "_today", lambda: DAY1)  # the day the tests trade

    host = RecordedHost()
    for name in (
        "add_source",
        "remove_source",
        "run_member_entries",
        "clear_run_day",
        "stop_strategy_process",
    ):
        monkeypatch.setattr(host_module, name, getattr(host, name))
    monkeypatch.setattr(host_module, "_strategy_may_still_be_running", host.may_still_be_running)
    monkeypatch.setattr(host_module, "_is_strategy_running", host.is_running)

    init_db()
    accounts._info.clear()
    owner = f"runs-{uuid.uuid4().hex[:6]}"
    world = type(
        "World",
        (),
        {
            "owner": owner,
            "calls": {"add": host.add, "remove": host.remove},
            "configs": configs,
            "config": staticmethod(_config),  # a host configuration for a new strategy
            "host": host,
            "scripts": scripts,
        },
    )
    yield world
    principals = [owner] + [a.principal for a in SandboxAccount.query.filter_by(owner=owner)]
    follows = SandboxFollow.query.filter(SandboxFollow.follower.in_(principals)).all()
    SandboxCopy.query.filter(SandboxCopy.follow_id.in_([f.id for f in follows])).delete(
        synchronize_session=False
    )
    for model in (SandboxFollow,):
        model.query.filter(model.follower.in_(principals)).delete(synchronize_session=False)
    for model in (SandboxOrders, SandboxTrades, SandboxPositions, SandboxFunds):
        model.query.filter(model.user_id.in_(principals)).delete(synchronize_session=False)
    SandboxAccountEvent.query.filter(SandboxAccountEvent.principal.in_(principals)).delete(
        synchronize_session=False
    )
    SandboxAccount.query.filter_by(owner=owner).delete()
    db_session.commit()
    accounts._info.clear()
