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

import copy
import io
import os
import sys
from datetime import datetime
from unittest.mock import patch

import pytest
import pytz

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

IST = pytz.timezone("Asia/Kolkata")

#: A strategy uploaded before this change and running on its schedule, shaped
#: like the res1 family in production.
RES1 = {
    "name": "Res-1",
    "file_path": "/app/strategies/scripts/res1_launcher_1510.py",
    "file_name": "res1_launcher_1510.py",
    "exchange": "NSE",
    "is_running": True,
    "pid": 4242,
    "is_scheduled": True,
    "created_at": "2026-10-25T21:10:00+05:30",
    "user_id": "u",
    "schedule_start": "09:00",
    "schedule_stop": "15:30",
    "schedule_days": ["mon", "tue", "wed", "thu", "fri"],
    "mode": "sandbox",
    "last_started": "2026-12-08T09:00:01+05:30",
}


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

    ps.STRATEGY_CONFIGS["res1_launcher_1510"] = copy.deepcopy(RES1)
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
    (strategy_id,) = set(ps.STRATEGY_CONFIGS) - {"res1_launcher_1510"}
    return strategy_id, scheduler, starts


def _at(hour, minute):
    """Tuesday 8 Dec 2026 at hour:minute IST, for the host's clock."""
    patcher = patch("blueprints.python_strategy.datetime")
    clock = patcher.start()
    clock.now.return_value = IST.localize(datetime(2026, 12, 8, hour, minute))
    clock.combine = datetime.combine
    clock.fromisoformat = datetime.fromisoformat
    return patcher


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

    assert starts == []


def test_a_strategy_uploaded_before_is_untouched_by_an_upload(ps, uploaded):
    assert ps.STRATEGY_CONFIGS["res1_launcher_1510"] == RES1


def test_start_clears_the_flag_and_the_schedule_then_starts_it(ps, uploaded, monkeypatch):
    """The only way a new upload runs on its schedule: Start, then its next start time."""
    from flask import Flask, session

    strategy_id, _scheduler, starts = uploaded
    monkeypatch.setattr(ps, "is_trading_day", lambda exchange=None: True)
    monkeypatch.setattr(ps, "is_trading_day_enforcement_enabled", lambda: False)

    app = Flask(__name__)
    app.secret_key = "test"
    before_the_window = _at(8, 0)
    try:
        with app.test_request_context(f"/python/start/{strategy_id}", method="POST"):
            session["user"] = "u"
            ps.start_strategy.__wrapped__(strategy_id)
    finally:
        before_the_window.stop()
    assert "manually_stopped" not in ps.STRATEGY_CONFIGS[strategy_id]
    assert starts == []  # outside its window: it waits for its start time

    at_the_start = _at(9, 0)
    try:
        ps.scheduled_start_strategy(strategy_id)
    finally:
        at_the_start.stop()
    assert starts == [strategy_id]
