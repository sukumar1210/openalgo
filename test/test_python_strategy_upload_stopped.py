"""A strategy uploaded at /python starts nothing until Start is pressed.

Before: an upload was saved scheduled and running-eligible, so it started at its
default time on the next weekday without anyone pressing Start. A Run now gives
each membership a schedule of its own (docs/design/63-runs/README.md), so a
library entry must stay put. The upload keeps its cron jobs, as upstream's
mandatory scheduler requires; ``manually_stopped`` is what every automatic start
path already honours.

Run inside the project root:
    uv run pytest test/test_python_strategy_upload_stopped.py -v
"""

import io
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")


@pytest.fixture()
def ps():
    from blueprints import python_strategy as module

    module.STRATEGY_CONFIGS.clear()
    module.RUNNING_STRATEGIES.clear()
    yield module
    module.STRATEGY_CONFIGS.clear()
    module.RUNNING_STRATEGIES.clear()


class FakeScheduler:
    """Records the jobs schedule_strategy creates, without running any."""

    def __init__(self):
        self.jobs = {}

    def get_job(self, job_id):
        return self.jobs.get(job_id)

    def remove_job(self, job_id):
        self.jobs.pop(job_id, None)

    def add_job(self, func=None, trigger=None, id=None, replace_existing=False):
        self.jobs[id] = trigger


@pytest.fixture()
def uploaded(ps, monkeypatch, tmp_path):
    """Upload one NSE strategy through the real route; return (its id, the scheduler, starts)."""
    from flask import Flask, session

    scheduler = FakeScheduler()
    monkeypatch.setattr(ps, "SCHEDULER", scheduler)
    monkeypatch.setattr(ps, "save_configs", lambda: None)
    monkeypatch.setattr(ps, "STRATEGIES_DIR", tmp_path)
    starts = []
    monkeypatch.setattr(
        ps, "start_strategy_process", lambda sid: starts.append(sid) or (True, "started")
    )

    app = Flask(__name__)
    app.secret_key = "test"
    data = {
        "strategy_name": "bot",
        "exchange": "NSE",
        "strategy_file": (io.BytesIO(b"print(1)"), "bot.py"),
    }
    with app.test_request_context(
        "/python/new", method="POST", data=data, content_type="multipart/form-data"
    ):
        session["user"] = "u"
        response = ps.new_strategy.__wrapped__()

    assert response.get_json()["status"] == "success"
    (strategy_id,) = ps.STRATEGY_CONFIGS
    return strategy_id, scheduler, starts


def test_an_upload_is_saved_stopped_with_its_schedule_kept(ps, uploaded):
    strategy_id, scheduler, _starts = uploaded

    config = ps.STRATEGY_CONFIGS[strategy_id]
    assert config["manually_stopped"] is True
    assert config["is_scheduled"] is True
    assert f"start_{strategy_id}" in scheduler.jobs
    assert f"stop_{strategy_id}" in scheduler.jobs


def test_no_automatic_start_path_starts_an_upload(ps, uploaded, monkeypatch):
    strategy_id, _scheduler, starts = uploaded

    # The scheduled start (its cron job).
    ps.scheduled_start_strategy(strategy_id)

    # The market-hours enforcer, on a trading day inside the window, after a
    # closed-market pause: the case where it resumes a strategy.
    ps.STRATEGY_CONFIGS[strategy_id]["paused_reason"] = "before_market"
    monkeypatch.setattr(ps, "is_trading_day_enforcement_enabled", lambda: True)
    monkeypatch.setattr(ps, "get_market_status", lambda exch: {"is_trading": True})
    monkeypatch.setattr(ps, "is_within_schedule_time", lambda sid: True)
    ps.market_hours_enforcer()

    # The enforcer's own start call, refused by name.
    assert ps._start_unless_stopped_by_trader(strategy_id) == (False, ps.MANUAL_STOP_REFUSAL)

    # The restore pass after a restart.
    monkeypatch.setattr(ps, "check_master_contract_ready", lambda *a, **k: (True, "ready"))
    ps.restore_strategy_states()

    assert starts == []
