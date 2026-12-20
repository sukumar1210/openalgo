"""Direct Runs: each member trades the Run's own Sandbox account itself (services/run_service.py).

The host is recorded (conftest.RecordedHost): no process starts, but every
entry the Run puts in place, every stamp, every stop and their order are kept.
Everything else is real: the research database and the Sandbox accounts.
"""

import json
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from database.sandbox_db import SandboxCopy, SandboxFollow

DAY1 = date(2026, 10, 15)  # a Thursday
DAY2 = date(2026, 10, 16)
SATURDAY = date(2026, 10, 17)
SCHEDULE = {"start": "09:20", "stop": "15:10", "days": ["mon", "tue", "wed", "thu", "fri"]}
LAUNCHER = 'import runpy\nrunpy.run_module("_pytest.config", run_name="__main__")\n'


def _member(script_id, label=None, schedule=None, env=None, allocation=("fixed", 300000)):
    kind, value = allocation
    return {
        "script_id": script_id,
        "label": label,
        "allocation_kind": kind,
        "allocation_value": value,
        "schedule": dict(SCHEDULE if schedule is None else schedule),
        "env": env,
    }


def _two():
    return [_member("alpha", "Alpha"), _member("beta", "Beta", allocation=("fixed", 200000))]


def _create(world, name="Direct", mode="isolated", capital=500000, members=None):
    from services import run_service

    return run_service.create(
        world.owner,
        name,
        capital=capital,
        mode=mode,
        policy="reset",  # ignored for a direct Run
        limit="fixed",  # ignored for a direct Run
        members=_two() if members is None else members,
        execution="direct",
    )


def _clock(monkeypatch, day, hour=10, minute=0):
    from services import run_service

    monkeypatch.setattr("sandbox.engines.ensure_running", lambda: None)
    monkeypatch.setattr(run_service, "_today", lambda: day)

    class Clock(run_service.datetime):
        @classmethod
        def now(cls, tz=None):
            return run_service.datetime(day.year, day.month, day.day, hour, minute, tzinfo=tz)

    monkeypatch.setattr(run_service, "datetime", Clock)


def _start(world, run, monkeypatch, day=DAY1):
    from services import run_service

    _clock(monkeypatch, day)
    return run_service.start(run["id"], world.owner)


def _entries(world):
    return {e["seat"]: (sid, e) for sid, e in world.host.entries.items()}


def _events(run_id, kind):
    from database import research_db as rdb

    return [
        e.detail
        for e in rdb.db_session.query(rdb.StrategyRunEvent)
        .filter_by(run_id=run_id, kind=kind)
        .order_by(rdb.StrategyRunEvent.id)
    ]


def _launchers(world):
    for script_id in ("alpha", "beta"):
        (world.scripts / f"{script_id}.py").write_text(LAUNCHER + f"# {script_id}\n")


# --------------------------------------------------------------------------- #
# What the open does
# --------------------------------------------------------------------------- #


def test_the_open_puts_each_member_in_place_and_lets_it_in(world, monkeypatch):
    from sandbox import accounts
    from services import run_service

    run = _create(world)
    run = _start(world, run, monkeypatch)
    entries = _entries(world)
    members = {m["seat"]: m for m in run["version"]["members"]}

    assert set(entries) == set(members)
    for seat, (host_id, entry) in entries.items():
        member = members[seat]
        assert host_id.startswith("mbr_") and len(host_id) == 20
        assert (entry["kind"], entry["run_id"], entry["seat"]) == ("run_member", run["id"], seat)
        assert entry["run_day"] == "2026-10-15"
        assert entry["name"] == member["label"] == member["order_name"]
        assert entry["schedule"] == SCHEDULE
        token = run["accounts"][seat].rsplit(accounts.SEPARATOR, 1)[1]
        assert entry["account_token"] == token
    # Each its own account, with its allocation; no copying at all.
    opened = {seat: float(accounts.starting_capital(p)) for seat, p in run["accounts"].items()}
    assert sorted(opened.values()) == [200000.0, 300000.0]
    assert SandboxFollow.query.filter_by(run_id=run["id"]).count() == 0
    assert SandboxCopy.query.count() == 0
    version = run["version"]
    assert (version["execution"], version["policy"], version["limit"]) == (
        "direct",
        "own",
        "capital",
    )
    assert {m["sizing"] for m in version["members"]} == {"self"}
    assert run_service._needed_fingerprints(DAY1) == set()


def test_a_shared_run_opens_one_account_with_the_runs_capital(world, monkeypatch):
    from sandbox import accounts

    members = [_member("alpha", "A", allocation=("percent", 100)), _member("beta", "B")]
    run = _start(
        world, _create(world, mode="shared", capital=1000000, members=members), monkeypatch
    )

    assert list(run["accounts"]) == ["run"]
    assert float(accounts.starting_capital(run["accounts"]["run"])) == 1000000.0
    # Stored as equal fixed shares adding up to the capital, whatever was sent.
    assert [(m["allocation_kind"], m["allocation_value"]) for m in run["version"]["members"]] == [
        ("fixed", 500000.0),
        ("fixed", 500000.0),
    ]
    tokens = {e["account_token"] for _sid, e in _entries(world).values()}
    assert len(tokens) == 1


def test_keep_results_moves_no_money_at_the_next_open(world, monkeypatch):
    from services import run_service

    run = _start(world, _create(world), monkeypatch)
    run_service.close_day(run["id"], DAY1)
    _clock(monkeypatch, DAY2, 9, 5)
    assert run_service.open_day(run["id"], DAY2) is run_service.DayOpen.RECORDED
    rows = run_service._days(run["id"], DAY2)
    assert rows and all(row.transfer == 0 for row in rows)


def test_a_second_open_the_same_day_changes_no_entry(world, monkeypatch):
    """A restart's catch-up: what the host restores, and a member stopped by hand stays stopped."""
    from services import run_service

    run = _start(world, _create(world), monkeypatch)
    added = list(world.host.add)
    assert run_service.open_day(run["id"], DAY1) is run_service.DayOpen.ALREADY
    _clock(monkeypatch, DAY1, 11, 30)
    run_service.catch_up(run_service.datetime.now(run_service.IST))
    assert world.host.add == added
    assert {e["run_day"] for _sid, e in _entries(world).values()} == {"2026-10-15"}


def test_an_edit_removes_a_dropped_member_and_pins_a_new_version(world, monkeypatch):
    from services import run_service

    run = _start(world, _create(world), monkeypatch)
    beta_id = _entries(world)[run["version"]["members"][1]["seat"]][0]
    (world.scripts / "alpha.py").write_text("print('alpha, version two')\n")
    run_service.edit(
        run["id"],
        world.owner,
        capital=500000,
        mode="isolated",
        policy="own",
        limit="capital",
        members=[_member("alpha", "Alpha")],
    )
    run_service.close_day(run["id"], DAY1)
    _clock(monkeypatch, DAY2, 9, 5)
    run_service.open_day(run["id"], DAY2)

    assert beta_id in world.host.remove
    ((alpha_id, alpha),) = _entries(world).values()
    new = run_service.version_in_force(run["id"], DAY2)
    code_hash = run_service._members(new)[0].settings["code_hash"]
    assert code_hash in str(alpha["script_file"]) and alpha["run_day"] == "2026-10-16"


def test_a_pause_during_the_open_lets_nobody_in(world, monkeypatch):
    from database import research_db as rdb
    from services import run_service

    real = run_service._enter_members

    def paused_meanwhile(run, version, day):
        # Another request pauses the Run after the day's rows and before the members.
        with rdb.engine.begin() as other:
            other.execute(
                text("UPDATE strategy_runs SET status = 'paused' WHERE id = :id"), {"id": run.id}
            )
        real(run, version, day)

    monkeypatch.setattr(run_service, "_enter_members", paused_meanwhile)
    _start(world, _create(world), monkeypatch)
    assert world.host.add == []


def test_a_member_whose_setting_up_fails_is_left_out_and_the_others_let_in(world, monkeypatch):
    run = _create(world)
    real_add = world.host.add_source

    def failing(host_id, **kw):
        if kw["name"] == "Alpha":
            raise OSError("the pinned copy is missing")
        real_add(host_id, **kw)

    import blueprints.python_strategy as host_module

    monkeypatch.setattr(host_module, "add_source", failing)
    run = _start(world, run, monkeypatch)

    assert [kw["name"] for _sid, kw in world.host.add] == ["Beta"]
    (event,) = _events(run["id"], "member_not_let_in")
    assert event["label"] == "Alpha"
    assert event["reason"] == (
        "Today's open could not set up Alpha. Pause the Run, then Start it, to try again."
    )
    states = {m["label"]: m for m in run["version"]["members"]}
    assert states["Alpha"]["state"] == "not_let_in"
    assert states["Alpha"]["state_message"] == event["reason"]


def test_a_release_mismatch_refuses_only_that_member(world, monkeypatch):
    import research.script_replay as script_replay

    _launchers(world)
    run = _create(
        world,
        members=[
            _member("alpha", "Alpha", env={"ALGO_PAPER_RUN": "a1"}),
            _member("beta", "Beta", env={"ALGO_PAPER_RUN": "b1"}),
        ],
    )
    real = script_replay.launcher_release
    monkeypatch.setattr(
        script_replay,
        "launcher_release",
        lambda path: "algo-trading 9.9.9" if "alpha" in path.read_text() else real(path),
    )
    run = _start(world, run, monkeypatch)
    assert [kw["name"] for _sid, kw in world.host.add] == ["Beta"]
    (event,) = _events(run["id"], "member_not_let_in")
    assert event["label"] == "Alpha" and "is installed now" in event["reason"]


# --------------------------------------------------------------------------- #
# Refusals, each with its sentence
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "schedule, sentence",
    [
        ({**SCHEDULE, "start": "9:20"}, "Give Alpha a start time as HH:MM, for example 09:15."),
        (
            {**SCHEDULE, "start": "09:10"},
            "Start Alpha at 09:15 or later. A Run's strategies trade from the session's open "
            "at 09:15, after the Run has opened for the day.",
        ),
        ({**SCHEDULE, "stop": None}, "Give Alpha a stop time, 15:30 or earlier."),
        ({**SCHEDULE, "stop": "15:31"}, "Give Alpha a stop time, 15:30 or earlier."),
        ({**SCHEDULE, "stop": "09:20"}, "Stop Alpha after its start time."),
        ({**SCHEDULE, "days": []}, "Pick at least one day from Monday to Friday for Alpha."),
        (
            {**SCHEDULE, "days": ["mon", "sat"]},
            "Pick at least one day from Monday to Friday for Alpha.",
        ),
    ],
    ids=[
        "start-format",
        "start-early",
        "no-stop",
        "stop-late",
        "stop-before-start",
        "no-days",
        "weekend",
    ],
)
def test_a_member_schedule_is_refused_with_its_sentence(world, schedule, sentence):
    from services.run_service import RunError

    with pytest.raises(RunError) as refused:
        _create(world, members=[_member("alpha", "Alpha", schedule=schedule)])
    assert str(refused.value) == sentence


def test_a_stop_at_1530_is_allowed(world):
    run = _create(
        world, members=[_member("alpha", "Alpha", schedule={**SCHEDULE, "stop": "15:30"})]
    )
    assert run["version"]["members"][0]["settings"]["schedule"]["stop"] == "15:30"


def test_two_members_with_one_label_are_refused(world):
    from services.run_service import RunError

    with pytest.raises(RunError) as refused:
        _create(world, members=[_member("alpha", "Same"), _member("beta", "Same")])
    assert (
        str(refused.value) == "Two strategies in this Run are named Same. Give each its own name."
    )


def test_a_setting_the_rules_refuse_names_the_member(world):
    from services.run_service import RunError

    with pytest.raises(RunError) as refused:
        _create(world, members=[_member("alpha", "Alpha", env={"ALGO_FOO": "1"})])
    assert str(refused.value).startswith(
        "Alpha: ALGO_FOO is not a setting a strategy can be given."
    )


@pytest.mark.parametrize("ledger", ["res 1", "x" * 65])
def test_a_ledger_name_outside_the_pattern_is_refused(world, ledger):
    from services.run_service import RunError

    _launchers(world)
    with pytest.raises(RunError) as refused:
        _create(world, members=[_member("alpha", "Alpha", env={"ALGO_PAPER_RUN": ledger})])
    assert "ALGO_PAPER_RUN may use only letters, digits, _ and -, up to 64 characters." in str(
        refused.value
    )


def test_two_launchers_on_one_ledger_are_refused(world, monkeypatch):
    from services.run_service import RunError

    _launchers(world)
    _create(world, name="res1", members=[_member("alpha", "RES-1", env={"ALGO_PAPER_RUN": "res1"})])

    with pytest.raises(RunError) as refused:  # its own value
        _create(
            world, name="late", members=[_member("beta", "Late", env={"ALGO_PAPER_RUN": "res1"})]
        )
    assert str(refused.value) == (
        "Late would write to the ledger res1, which RES-1 in the Run res1 already writes to. "
        "Give this one a different ALGO_PAPER_RUN."
    )
    monkeypatch.setenv("ALGO_PAPER_RUN", "res1")
    with pytest.raises(RunError):  # unset, inheriting the same value from .env
        _create(world, name="late", members=[_member("beta", "Late")])
    with pytest.raises(RunError) as within:  # two in the Run being saved
        _create(
            world,
            name="pair",
            members=[
                _member("alpha", "A", env={"ALGO_PAPER_RUN": "x1"}),
                _member("beta", "B", env={"ALGO_PAPER_RUN": "x1"}),
            ],
        )
    assert "which A in this Run already writes to" in str(within.value)


def test_a_ledger_in_an_upcoming_version_is_compared(world, monkeypatch):
    from services import run_service
    from services.run_service import RunError

    _launchers(world)
    first = _start(
        world,
        _create(world, name="first", members=[_member("alpha", "A", env={"ALGO_PAPER_RUN": "a1"})]),
        monkeypatch,
    )
    run_service.edit(
        first["id"],
        world.owner,
        capital=500000,
        mode="isolated",
        policy="own",
        limit="capital",
        members=[_member("alpha", "A", env={"ALGO_PAPER_RUN": "next"})],
    )
    with pytest.raises(RunError):
        _create(
            world, name="second", members=[_member("beta", "B", env={"ALGO_PAPER_RUN": "next"})]
        )


def test_plain_scripts_are_not_compared_and_have_no_health(world, monkeypatch):
    monkeypatch.setenv("ALGO_PAPER_RUN", "shared_value")
    one = _create(world, name="one")
    two = _create(world, name="two")
    for run in (one, two):
        assert all(m["settings"]["launcher"] is False for m in run["version"]["members"])


def test_a_run_cannot_change_between_direct_and_copied(world):
    from services import run_service
    from services.run_service import RunError

    run = _create(world)
    with pytest.raises(RunError) as refused:
        run_service.edit(
            run["id"],
            world.owner,
            capital=500000,
            mode="isolated",
            policy="own",
            limit="capital",
            members=_two(),
            execution="copy",
        )
    assert str(refused.value) == (
        "A Run cannot change between Direct and Copied. Create a new Run instead."
    )


def test_a_direct_run_is_not_backtested(world):
    from services import run_service
    from services.run_service import RunError

    run = _create(world)
    with pytest.raises(RunError) as refused:
        run_service.backtest(run["id"], world.owner, "2026-10-01", "2026-10-14")
    assert str(refused.value) == (
        "Backtests are for copied Runs. Each strategy can be backtested from Research."
    )


def test_a_run_created_without_saying_is_copied_as_before(world):
    from services import run_service

    run = run_service.create(
        world.owner,
        "Old way",
        capital=500000,
        mode="isolated",
        policy="own",
        limit="capital",
        members=[{"script_id": "alpha", "allocation_kind": "fixed", "allocation_value": 300000}],
    )
    assert run["version"]["execution"] == "copy"


# --------------------------------------------------------------------------- #
# Pause, Kill switch and Stop
# --------------------------------------------------------------------------- #


def _status_at_each_clear(world, run_id, monkeypatch):
    """The Run's committed status each time a stamp is cleared, read from another connection."""
    from database import research_db as rdb

    seen = []
    real = world.host.clear_run_day

    def clear(host_id):
        with rdb.engine.connect() as other:
            seen.append(
                other.execute(
                    text("SELECT status FROM strategy_runs WHERE id = :id"), {"id": run_id}
                ).scalar()
            )
        return real(host_id)

    import blueprints.python_strategy as host_module

    monkeypatch.setattr(host_module, "clear_run_day", clear)
    return seen


def test_pause_saves_the_status_then_clears_every_stamp_then_stops(world, monkeypatch):
    from services import run_service

    run = _start(world, _create(world), monkeypatch)
    seen = _status_at_each_clear(world, run["id"], monkeypatch)
    world.host.log.clear()
    answer = run_service.pause(run["id"], world.owner)

    assert seen == ["paused", "paused"]
    kinds = [kind for kind, _sid in world.host.log]
    assert kinds == ["clear", "clear", "stop", "stop"]
    assert answer["status"] == "paused" and answer["did_not_stop"] == []
    assert all(e["run_day"] is None for _sid, e in _entries(world).values())
    assert {m["state"] for m in answer["version"]["members"]} == {"not_let_in"}
    assert {m["state_message"] for m in answer["version"]["members"]} == {
        "The Run is paused. Press Start to let it in."
    }


def test_start_on_a_paused_run_lets_the_members_in_again(world, monkeypatch):
    from services import run_service

    run = _start(world, _create(world), monkeypatch)
    run_service.pause(run["id"], world.owner)
    run_service.start(run["id"], world.owner)
    assert {e["run_day"] for _sid, e in _entries(world).values()} == {"2026-10-15"}


def test_start_on_a_saturday_lets_nobody_in(world, monkeypatch):
    from services import run_service

    run = _start(world, _create(world), monkeypatch)
    run_service.pause(run["id"], world.owner)
    _clock(monkeypatch, SATURDAY)
    run_service.start(run["id"], world.owner)
    assert {e["run_day"] for _sid, e in _entries(world).values()} == {None}


def test_a_process_that_does_not_stop_is_named_kept_and_asked_again(world, monkeypatch):
    from services import run_service

    run = _start(world, _create(world), monkeypatch)
    alpha_id = next(sid for sid, e in world.host.entries.items() if e["name"] == "Alpha")
    world.host.stop_result = (False, "Strategy did not exit")
    world.host.alive = {alpha_id}

    paused = run_service.pause(run["id"], world.owner)
    assert paused["did_not_stop"] == ["Alpha"]  # Beta stopped; only Alpha is still alive
    world.host.log.clear()
    again = run_service.pause(run["id"], world.owner)  # a paused direct Run: asked again
    assert ("stop", alpha_id) in world.host.log and again["did_not_stop"] == ["Alpha"]

    stopped = run_service.stop(run["id"], world.owner)
    assert stopped["did_not_stop"] == ["Alpha"]
    assert alpha_id in world.host.entries  # kept, so it can still be found and stopped
    assert all(e["name"] == "Alpha" for e in world.host.entries.values())
    world.host.alive = set()
    world.host.stop_result = (True, "Strategy stopped")
    run_service.stop(run["id"], world.owner)  # the stopped Run, stopped again
    assert world.host.entries == {}
    events = _events(run["id"], "member_did_not_stop")
    assert [(e["label"], e["action"]) for e in events] == [
        ("Alpha", "pause"),
        ("Alpha", "pause"),
        ("Alpha", "stop"),
    ]


def test_a_stop_that_finds_nothing_running_is_not_a_process_left_running(world, monkeypatch):
    from services import run_service

    run = _start(world, _create(world), monkeypatch)
    world.host.stop_result = (False, "Strategy not running")  # nothing alive: it stopped
    assert run_service.pause(run["id"], world.owner)["did_not_stop"] == []


def test_the_kill_switch_holds_the_members_and_flattens_even_when_paused(world, monkeypatch):
    from sandbox.squareoff_manager import SquareOffManager
    from services import run_service

    flattened = []
    monkeypatch.setattr(SquareOffManager, "_flatten_mis", lambda self, p: flattened.append(p))
    run = _start(world, _create(world), monkeypatch)
    run_service.pause(run["id"], world.owner)
    world.host.log.clear()
    answer = run_service.kill(run["id"], world.owner)
    assert [kind for kind, _sid in world.host.log] == ["clear", "clear", "stop", "stop"]
    assert sorted(flattened) == sorted(run["accounts"].values())
    assert answer["did_not_stop"] == []


# --------------------------------------------------------------------------- #
# Deleting a Run that never traded
# --------------------------------------------------------------------------- #


def _account_status(principals):
    from database.sandbox_db import SandboxAccount, db_session

    db_session.expire_all()
    return {a.status for a in SandboxAccount.query.filter(SandboxAccount.principal.in_(principals))}


@pytest.mark.parametrize("then", [None, "pause", "stop"])
def test_a_direct_run_that_never_traded_is_deleted_whatever_its_status(world, monkeypatch, then):
    from database import research_db as rdb
    from services import run_service

    run = _start(world, _create(world), monkeypatch)
    assert len(world.host.entries) == 2
    if then:
        getattr(run_service, then)(run["id"], world.owner)
    principals = list(run["accounts"].values())
    assert run_service.pnl(world.owner, runs=[run["id"]])["series"]  # counted until deleted
    world.host.log.clear()

    assert run_service.delete(run["id"], world.owner) == {
        "id": run["id"], "name": "Direct", "deleted": True,
    }  # fmt: skip
    assert world.host.entries == {}  # every member's entry, and its pinned copy, removed
    if then != "stop":  # a stopped Run's entries were already removed by its Stop
        assert {kind for kind, _ in world.host.log} >= {"clear", "stop", "remove"}
    assert _account_status(principals) == {"closed"}
    for model in (rdb.StrategyRunDay, rdb.StrategyRunAccount, rdb.StrategyRunEvent):
        assert rdb.db_session.query(model).filter_by(run_id=run["id"]).count() == 0
    assert run_service.list_runs(world.owner) == []
    assert _create(world)["name"] == "Direct"  # the name is free again


def test_a_direct_run_with_an_order_keeps_its_record(world, monkeypatch):
    import uuid

    from database.sandbox_db import SandboxOrders, db_session
    from services import run_service
    from services.run_service import RunError

    run = _start(world, _create(world), monkeypatch)
    run_service.stop(run["id"], world.owner)
    principal = list(run["accounts"].values())[-1]
    db_session.add(
        SandboxOrders(
            orderid=uuid.uuid4().hex, user_id=principal, symbol="RELIANCE", exchange="NSE",
            action="BUY", quantity=1, price_type="MARKET", product="MIS",
            order_status="cancelled", pending_quantity=0,
        )
    )  # fmt: skip
    db_session.commit()
    with pytest.raises(RunError, match="Direct has placed orders, so it keeps its record"):
        run_service.delete(run["id"], world.owner)
    assert run_service.get(run["id"], world.owner)["status"] == "stopped"
    assert _account_status(run["accounts"].values()) == {"active"}


def test_a_member_that_will_not_stop_leaves_the_run_stopped_and_not_deleted(world, monkeypatch):
    from services import run_service
    from services.run_service import RunError

    run = _start(world, _create(world), monkeypatch)
    alpha_id = next(sid for sid, e in world.host.entries.items() if e["name"] == "Alpha")
    world.host.stop_result = (False, "Strategy did not exit")
    world.host.alive = {alpha_id}
    with pytest.raises(RunError, match="Alpha did not stop, so Direct was stopped but not deleted"):
        run_service.delete(run["id"], world.owner)
    assert run_service.get(run["id"], world.owner)["status"] == "stopped"
    assert _account_status(run["accounts"].values()) == {"active"}
    world.host.alive = set()
    world.host.stop_result = (True, "Strategy stopped")
    assert run_service.delete(run["id"], world.owner)["deleted"] is True


# --------------------------------------------------------------------------- #
# Member states
# --------------------------------------------------------------------------- #


def _states(world, run_id):
    from services import run_service

    run = run_service.get(run_id, world.owner)
    return {m["label"]: (m["state"], m["state_message"]) for m in run["version"]["members"]}


def test_each_member_state_with_its_sentence(world, monkeypatch):
    run = _create(world)
    assert _states(world, run["id"])["Alpha"] == ("not_let_in", "The Run has not been started yet.")
    run = _start(world, run, monkeypatch)
    ids = {e["name"]: sid for sid, e in world.host.entries.items()}

    assert _states(world, run["id"])["Alpha"] == ("waiting", "Starts at 09:20.")
    world.host.running = {ids["Alpha"]}
    assert _states(world, run["id"])["Alpha"] == ("running", "Running")
    world.host.running = set()
    world.host.entries[ids["Alpha"]]["last_started"] = "2026-10-15T09:20:01+05:30"
    assert _states(world, run["id"])["Alpha"] == (
        "stopped",
        "Ran today and has stopped. It is let in again at the next open.",
    )
    world.host.entries[ids["Alpha"]]["is_error"] = True
    assert _states(world, run["id"])["Alpha"] == (
        "error",
        "Alpha stopped with an error. Its log on the server has the details. It is let in "
        "again at the next open.",
    )
    world.host.entries[ids["Beta"]]["run_day"] = "2026-10-14"  # yesterday's stamp
    assert _states(world, run["id"])["Beta"] == (
        "not_let_in",
        "Today's open did not finish setting this strategy up. Pause the Run, then Start it, "
        "to try again.",
    )


def _report(world, monkeypatch, label, name, health, message="Said."):
    """What ``label`` writes of itself, in the state directory the host gave it."""
    import blueprints.python_strategy as host
    from services import run_service

    states = world.scripts.parent / "state"
    monkeypatch.setattr(host, "SOURCE_STATE_DIR", states)
    host_id = next(sid for sid, entry in _entries(world).values() if entry["name"] == label)
    file = states / host_id / "runs_status" / f"{name}.json"
    file.parent.mkdir(parents=True)
    now = run_service.datetime.now(run_service.IST)  # the test's clock
    report = {
        "schema": 1,
        "run": name,
        "written_at": (now - timedelta(minutes=1)).isoformat(),
        "valid_until": (now + timedelta(minutes=5)).isoformat(),
        "health": health,
        "message": message,
    }
    file.write_text(json.dumps(report))


def test_a_launcher_member_shows_the_health_it_reports(world, monkeypatch, tmp_path):
    """From its own state directory, which the Run's stop leaves where it is. A plain
    script writes no report, so it shows none, whatever is in its directory."""
    from services import run_service, run_status

    _launchers(world)
    (world.scripts / "gamma.py").write_text("print('no launcher')\n")
    world.configs["gamma"] = {**world.configs["beta"], "name": "gamma", "file_path": str(world.scripts / "gamma.py")}  # fmt: skip
    monkeypatch.setattr(run_status, "STATUS_DIR", tmp_path / "runs_status")
    run = _start(
        world,
        _create(
            world,
            members=[
                _member("alpha", "Alpha", env={"ALGO_PAPER_RUN": "a1"}),
                _member("beta", "Beta"),  # keeps its script's own ledger name
                _member("gamma", "Plain"),
            ],
        ),
        monkeypatch,
    )

    def health():
        members = run_service.get(run["id"], world.owner)["version"]["members"]
        assert [m["launcher"] for m in members] == [True, True, False]
        return {m["label"]: (m["runtime_status"] or {}).get("message") for m in members}

    nothing = "Unknown: no status reported"
    assert health() == {"Alpha": nothing, "Beta": nothing, "Plain": None}
    _report(world, monkeypatch, "Alpha", "a1", "warning", "The entry was late.")
    _report(world, monkeypatch, "Beta", "b_own", "ok", "Waiting.")
    _report(world, monkeypatch, "Plain", "plain", "ok", "Not one it wrote.")
    reported = {
        "Alpha": "Warning: The entry was late.",
        "Beta": "Healthy: Waiting.",
        "Plain": None,
    }
    assert health() == reported
    run_service.stop(run["id"], world.owner)
    assert not _entries(world), "its strategies are off the host"
    assert health() == reported


# --------------------------------------------------------------------------- #
# Kept apart
# --------------------------------------------------------------------------- #


def test_one_library_entry_in_two_runs_is_two_entries(world, monkeypatch):
    first = _create(world, name="first", members=[_member("alpha", "A")])
    second = _create(
        world,
        name="second",
        members=[_member("alpha", "A", schedule={**SCHEDULE, "start": "13:30", "stop": "15:20"})],
    )
    _start(world, first, monkeypatch)
    _start(world, second, monkeypatch)
    starts = sorted(e["schedule"]["start"] for e in world.host.entries.values())
    assert len(world.host.entries) == 2 and starts == ["09:20", "13:30"]
    assert len({e["account_token"] for e in world.host.entries.values()}) == 2


def test_no_answer_carries_a_key(world, monkeypatch):
    from services import run_service

    run = _start(world, _create(world), monkeypatch)
    for answer in (
        run,
        run_service.get(run["id"], world.owner, detail=True),
        run_service.form_options(world.owner),
    ):
        dumped = json.dumps(answer, default=str)
        assert "sandbox-" not in dumped and '"key"' not in dumped


def test_the_form_is_offered_the_setting_names_and_the_launchers(world):
    from blueprints.python_strategy import STRATEGY_SETTING_NAMES
    from services import run_service

    (world.scripts / "alpha.py").write_text(LAUNCHER)
    world.configs["alpha"]["file_path"] = str(world.scripts / "alpha.py")
    world.configs["beta"]["file_path"] = str(world.scripts / "beta.py")
    options = run_service.form_options(world.owner)
    assert options == {"setting_names": sorted(STRATEGY_SETTING_NAMES), "launchers": ["alpha"]}


# --------------------------------------------------------------------------- #
# Actions that land while the open is letting members in
# --------------------------------------------------------------------------- #


def _act_during_the_first_add(world, monkeypatch, action):
    """Run ``action(run_id)`` from inside the first member's add_source, as a request landing then."""
    import blueprints.python_strategy as host_module

    real = world.host.add_source
    fired = []

    def add(host_id, **kw):
        if not fired:
            fired.append(host_id)
            action(kw["run_id"])
        real(host_id, **kw)

    monkeypatch.setattr(host_module, "add_source", add)
    return fired


@pytest.mark.parametrize("action", ["pause", "kill", "stop"])
def test_an_action_during_the_open_leaves_no_member_let_in(world, monkeypatch, action):
    from sandbox.squareoff_manager import SquareOffManager
    from services import run_service

    monkeypatch.setattr(SquareOffManager, "_flatten_mis", lambda self, p: None)
    run = _create(world)
    fired = _act_during_the_first_add(
        world, monkeypatch, lambda run_id: getattr(run_service, action)(run_id, world.owner)
    )
    answer = _start(world, run, monkeypatch)

    assert fired, "the action did land during the open"
    assert answer["status"] == ("stopped" if action == "stop" else "paused")
    assert [kw["name"] for _sid, kw in world.host.add] == ["Alpha"]  # Beta was never let in
    assert all(e["run_day"] is None for e in world.host.entries.values())


def test_an_edit_during_the_open_does_not_change_todays_members(world, monkeypatch):
    from services import run_service

    run = _create(world)
    _act_during_the_first_add(
        world,
        monkeypatch,
        lambda run_id: run_service.edit(
            run_id, world.owner, capital=500000, mode="isolated", policy="own",
            limit="capital", members=[_member("alpha", "Alpha")],
        ),
    )  # fmt: skip
    _start(world, run, monkeypatch)
    assert sorted(kw["name"] for _sid, kw in world.host.add) == ["Alpha", "Beta"]
    assert {e["run_day"] for e in world.host.entries.values()} == {"2026-10-15"}


def test_a_dropped_member_that_will_not_stop_is_kept_named_and_tried_again(world, monkeypatch):
    from services import run_service

    run = _start(world, _create(world), monkeypatch)
    beta_id = next(sid for sid, e in world.host.entries.items() if e["name"] == "Beta")
    run_service.edit(
        run["id"], world.owner, capital=500000, mode="isolated", policy="own",
        limit="capital", members=[_member("alpha", "Alpha")],
    )  # fmt: skip
    run_service.close_day(run["id"], DAY1)
    world.host.stop_result = (False, "Strategy did not exit")
    world.host.alive = {beta_id}
    _clock(monkeypatch, DAY2, 9, 5)
    run_service.open_day(run["id"], DAY2)

    assert beta_id in world.host.entries  # not forgotten while it still runs
    assert world.host.entries[beta_id]["run_day"] is None
    (event,) = _events(run["id"], "member_did_not_stop")
    assert (event["label"], event["action"]) == ("Beta", "edit")
    # A Pause holds it with the rest, and names it while it still runs.
    assert run_service.pause(run["id"], world.owner)["did_not_stop"] == ["Beta"]


# --------------------------------------------------------------------------- #
# What the definition refuses, and money exact to the paisa
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("capital", ["nan", "inf", 1e300, -5, "a lot"])
def test_a_capital_that_is_not_an_amount_is_refused(world, capital):
    from services.run_service import RunError

    with pytest.raises(RunError):
        _create(world, capital=capital)


@pytest.mark.parametrize("value", ["nan", "inf", 1e300])
def test_an_allocation_that_is_not_an_amount_is_refused(world, value):
    from services.run_service import RunError

    with pytest.raises(RunError):
        _create(world, members=[_member("alpha", "Alpha", allocation=("fixed", value))])


@pytest.mark.parametrize(
    "schedule, sentence",
    [
        ({**SCHEDULE, "days": 5}, "Pick at least one day from Monday to Friday for Alpha."),
        ("09:20-15:10", "Give Alpha a schedule: a start, a stop and its days."),
    ],
    ids=["days-not-a-list", "schedule-not-an-object"],
)
def test_a_schedule_of_the_wrong_shape_is_refused_not_replaced(world, schedule, sentence):
    from services.run_service import RunError

    with pytest.raises(RunError) as refused:
        _create(world, members=[{**_member("alpha", "Alpha"), "schedule": schedule}])
    assert str(refused.value) == sentence


@pytest.mark.parametrize("capital", [1000000, 1000000.01, 999999.99, 333333.33, 100, 12345678.9])
@pytest.mark.parametrize("count", [2, 3, 7])
def test_shared_shares_add_up_to_the_capital_exactly(capital, count):
    from decimal import Decimal

    from services.run_service import _equal_shares

    shares = _equal_shares(capital, count)
    assert all(Decimal(str(s)) == Decimal(str(s)).quantize(Decimal("0.01")) for s in shares)
    assert sum(Decimal(str(s)) for s in shares) == Decimal(str(capital)).quantize(Decimal("0.01"))
    assert max(shares) - min(shares) < 0.01 * count  # equal, the last taking the paise left


def test_an_unreadable_balance_puts_the_open_off_instead_of_guessing(world, monkeypatch):
    from sandbox import accounts
    from services import run_service

    run = _start(world, _create(world), monkeypatch)
    run_service.close_day(run["id"], DAY1)
    monkeypatch.setattr(accounts, "equity", lambda principal: None)
    _clock(monkeypatch, DAY2, 9, 5)
    run_service.open_days(run_service.datetime.now(run_service.IST))

    assert run_service._days(run["id"], DAY2) == []  # no capital recorded from nothing
    (event,) = _events(run["id"], "not_opened")
    assert "could not be read" in event["reason"]


def test_a_missing_holiday_calendar_is_said_loudly(world, monkeypatch):
    import database.market_calendar_db as calendar
    from services import run_service

    warned = []
    monkeypatch.setattr(run_service.logger, "warning", lambda *a: warned.append(a))
    monkeypatch.setattr(
        calendar, "get_holidays_by_year", lambda year: [] if year == 2027 else [{"date": "x"}]
    )
    monkeypatch.setattr(run_service, "_calendar_warned", {})
    run_service._calendar_warning(date(2026, 11, 30))
    assert warned == []  # November: next year is not checked yet
    run_service._calendar_warning(date(2026, 12, 1))
    run_service._calendar_warning(date(2026, 12, 1))  # the catch-up, the same day
    assert len(warned) == 1 and warned[0][1] == 2027
    run_service._calendar_warning(date(2026, 12, 2))
    assert len(warned) == 2  # and again the next day


def test_a_stop_landing_during_a_start_is_not_undone(world, monkeypatch):
    """Two requests on two real threads: a Start under way, and a Stop that lands meanwhile.

    The Start is held just after it decided to start and before it saved that.
    Without the Run's lock the Stop finishes in that gap, and the Start then
    saves the stale "active" and lets every member in again under a stopped Run.
    """
    import threading

    from database import research_db as rdb
    from services import run_service

    run = _start(world, _create(world), monkeypatch)
    run_service.pause(run["id"], world.owner)
    real_event = run_service._event
    deciding, stopped = threading.Event(), threading.Event()

    def event(run_id, kind, **detail):
        real_event(run_id, kind, **detail)
        if kind == "started" and threading.current_thread() is not threading.main_thread():
            deciding.set()
            stopped.wait(2)  # under the lock the Stop cannot finish: this times out

    monkeypatch.setattr(run_service, "_event", event)
    errors = []

    def starter():
        try:
            run_service.start(run["id"], world.owner)
        except Exception as error:  # noqa: BLE001 - reported below
            errors.append(error)
        finally:
            rdb.db_session.remove()

    def stopper():
        deciding.wait(5)
        try:
            run_service.stop(run["id"], world.owner)
        except Exception as error:  # noqa: BLE001 - reported below
            errors.append(error)
        finally:
            stopped.set()
            rdb.db_session.remove()

    threads = [threading.Thread(target=starter), threading.Thread(target=stopper)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(20)
    assert errors == []
    rdb.db_session.expire_all()
    assert run_service.get(run["id"], world.owner)["status"] == "stopped"
    assert all(entry["run_day"] is None for entry in world.host.entries.values())


def test_a_member_still_running_after_the_hold_at_the_end_of_the_open_is_named(world, monkeypatch):
    from services import run_service

    class Everyone:
        def __contains__(self, _host_id):
            return True

    run = _create(world)
    world.host.stop_result = (False, "Strategy did not exit")
    world.host.alive = Everyone()
    _act_during_the_first_add(
        world, monkeypatch, lambda run_id: run_service.pause(run_id, world.owner)
    )
    _start(world, run, monkeypatch)
    events = _events(run["id"], "member_did_not_stop")
    assert [(e["label"], e["action"]) for e in events] == [("Alpha", "pause")]


# --------------------------------------------------------------------------- #
# /runs: each Run's money, and a Shared Run split by strategy
# --------------------------------------------------------------------------- #


def _trade(principal, strategy, action, quantity, price):
    import uuid
    from datetime import datetime, time
    from decimal import Decimal

    from database.sandbox_db import SandboxTrades, db_session

    db_session.add(
        SandboxTrades(
            tradeid=uuid.uuid4().hex, orderid=uuid.uuid4().hex, user_id=principal,
            symbol="RELIANCE", exchange="NSE", action=action, quantity=quantity,
            price=Decimal(str(price)), product="MIS", strategy=strategy,
            trade_timestamp=datetime.combine(DAY1, time(11, 0)),
        )
    )  # fmt: skip
    db_session.commit()


def test_a_runs_money_counts_every_account_it_opened(world, monkeypatch):
    from services import run_service

    run = _start(world, _create(world), monkeypatch)
    money = run_service.get(run["id"], world.owner)["money"]
    assert money["initial_capital"] == pytest.approx(500000.0)  # 3,00,000 and 2,00,000
    assert money["equity"] == pytest.approx(500000.0)
    assert money["today"]["net"] == pytest.approx(0.0)


def test_the_runs_list_carries_open_positions_and_the_worst_health(world, monkeypatch):
    from services import run_service

    _launchers(world)
    _start(world, _create(world, members=[
        _member("alpha", "Alpha", env={"ALGO_PAPER_RUN": "a1"}),
        _member("beta", "Beta", env={"ALGO_PAPER_RUN": "b1"}),
    ]), monkeypatch)  # fmt: skip
    _report(world, monkeypatch, "Alpha", "a1", "ok")
    _report(world, monkeypatch, "Beta", "b1", "warning")
    from sandbox.position_manager import PositionManager

    # Each account holds one position and one it has closed (quantity 0).
    monkeypatch.setattr(
        PositionManager,
        "get_open_positions",
        lambda self, update_mtm=False: (True, {"data": [{"quantity": 10}, {"quantity": 0}]}, 200),
    )
    (row,) = run_service.list_runs(world.owner)
    assert row["health"] == "warning"
    assert row["open_positions"] == 2  # one held in each member's account


def test_a_shared_runs_day_is_split_by_strategy_and_what_no_name_claims(world, monkeypatch):
    from services import run_service

    members = [_member("alpha", "A", allocation=("percent", 100)), _member("beta", "B")]
    run = _start(
        world, _create(world, mode="shared", capital=1000000, members=members), monkeypatch
    )
    account = run["accounts"]["run"]
    _trade(account, "A", "BUY", 10, 100)
    _trade(account, "A", "SELL", 10, 110)  # +100
    _trade(account, "B", "BUY", 10, 100)
    _trade(account, "B", "SELL", 10, 105)  # +50
    _trade(account, "", "BUY", 10, 100)
    _trade(account, "", "SELL", 10, 103)  # +30, placed by hand: no strategy's name

    split = run_service.get(run["id"], world.owner)["split"]["today"]
    gross = {m["label"]: m["gross"] for m in split["members"]}
    assert gross == pytest.approx({"A": 100.0, "B": 50.0})
    assert split["not_attributed"]["gross"] == pytest.approx(30.0)
    assert split["not_attributed"]["fills"] == 2
    whole = run_service.get(run["id"], world.owner)["money"]["today"]
    for field in ("gross", "charges", "net"):
        assert sum(m[field] for m in split["members"]) + split["not_attributed"][field] == (
            pytest.approx(whole[field])
        )


def test_a_strategy_that_ran_but_named_none_of_the_trades_is_flagged(world, monkeypatch):
    from services import run_service

    members = [_member("alpha", "A", allocation=("percent", 100)), _member("beta", "B")]
    run = _start(
        world, _create(world, mode="shared", capital=1000000, members=members), monkeypatch
    )
    for _sid, entry in world.host.entries.items():
        entry["last_started"] = "2026-10-15T09:20:01+05:30"
    account = run["accounts"]["run"]
    _trade(account, "A", "BUY", 10, 100)
    _trade(account, "A", "SELL", 10, 110)
    _trade(account, "mystery", "BUY", 10, 100)  # B's orders, but not named B
    _trade(account, "mystery", "SELL", 10, 101)
    split = run_service.get(run["id"], world.owner)["split"]["today"]
    assert split["flagged"] == ["B"]


def test_what_the_account_holds_beyond_its_strategies_is_not_attributed(world, monkeypatch):
    from services import run_service
    from services import strategy_runs_service as srs

    members = [_member("alpha", "A", allocation=("percent", 100)), _member("beta", "B")]
    run = _start(
        world, _create(world, mode="shared", capital=1000000, members=members), monkeypatch
    )
    account = run["accounts"]["run"]
    _trade(account, "A", "BUY", 10, 100)  # A still holds 10
    real = srs._open_positions
    held = {"symbol": "RELIANCE", "exchange": "NSE", "product": "MIS", "quantity": 15, "ltp": 101.0}
    monkeypatch.setattr(
        srs, "_open_positions", lambda p: [dict(held)] if p == account else real(p)
    )  # the account holds 15: A's 10 and 5 bought by hand

    split = run_service.get(run["id"], world.owner)["split"]["today"]
    (alpha,) = [m for m in split["members"] if m["label"] == "A"]
    where = {"symbol": "RELIANCE", "exchange": "NSE", "product": "MIS"}
    assert alpha["positions"] == [{**where, "quantity": 10}]
    assert split["not_attributed"]["positions"] == [{**where, "quantity": 5}]


# --------------------------------------------------------------------------- #
# A new release: taken when the strategy is the same there, refused when not
# --------------------------------------------------------------------------- #


def _package(
    root,
    *,
    exit_="15:10",
    code="EXIT = 1",
    model="m1",
    monitors=None,
    kind="res1",
    features="f1",
    columns="c1",
    rule="LIMIT = 5",
):
    """A stand-in for an installed release: the adapter, its declaration and its model hash."""
    (root / "_oa").mkdir(parents=True, exist_ok=True)
    (root / "paper").mkdir(exist_ok=True)
    (root / "__init__.py").write_text("")
    (root / "_oa" / "x_adapter.py").write_text(f'"""release notes {model}{exit_}"""\n{code}\n')
    for name in ("d2_rule", "d2_filter", "d2_sizing"):
        (root / "paper" / f"{name}.py").write_text(f'"""notes {exit_}"""\n{rule}\n')
    row = {"launcher": "x_launcher", "model": kind, "exit": exit_, "monitors_from": monitors}
    (root / "paper" / "paper_runs.json").write_text(json.dumps({"runs": [row]}))
    meta = {
        "res1_artifact_sha256": model,
        "res1_feature_version": features,
        "res1_columns_hash": columns,
    }
    (root / "paper" / "RELEASE.json").write_text(json.dumps(meta))


@pytest.fixture
def release(world, monkeypatch, tmp_path):
    """Install a release of the stand-in package; returns ``install(version, **changes)``."""
    import research.script_replay as script_replay

    monkeypatch.syspath_prepend(str(tmp_path / "site"))
    installed = {}
    monkeypatch.setattr(script_replay, "launcher_release", lambda path: installed["version"])

    def install(version, **package):
        installed["version"] = version
        _package(tmp_path / "site" / "relpkg", **package)

    (world.scripts / "alpha.py").write_text(
        'import runpy\nrunpy.run_module("relpkg._oa.x_adapter", run_name="__main__")\n'
    )
    install("algo 1")
    return install


def _release_run(world, monkeypatch):
    run = _create(world, members=[_member("alpha", "Alpha", env={"ALGO_PAPER_RUN": "a1"})])
    return _start(world, run, monkeypatch)


def _next_open(world, monkeypatch, run):
    from services import run_service

    world.host.add.clear()
    _clock(monkeypatch, DAY2, 9, 5)
    run_service.open_days()
    return [kw["name"] for _sid, kw in world.host.add]


def test_a_release_that_leaves_the_strategy_alone_is_taken_the_same_day(
    world, monkeypatch, release
):
    run = _release_run(world, monkeypatch)
    entry = next(iter(world.host.entries))
    release("algo 2", monitors="2026-10-16")  # docstring and monitoring date differ

    assert _next_open(world, monkeypatch, run) == ["Alpha"]
    assert list(world.host.entries) == [entry]  # the same entry: history carries on
    (event,) = _events(run["id"], "release_adopted")
    assert (event["previous"], event["release"]) == ("algo 1", "algo 2")


@pytest.mark.parametrize(
    "change, named",
    [
        ({"exit_": "13:30"}, "declaration"),
        ({"code": "EXIT = 2"}, "code"),
        ({"model": "m2"}, "model"),
        ({"features": "f2"}, "features"),
        ({"columns": "c2"}, "columns"),
    ],
)
def test_PLANTED_a_release_that_changes_the_strategy_is_refused(
    world, monkeypatch, release, change, named
):
    run = _release_run(world, monkeypatch)
    release("algo 2", **change)

    assert _next_open(world, monkeypatch, run) == []
    (event,) = _events(run["id"], "member_not_let_in")
    assert f"its strategy changed ({named})" in event["reason"]
    assert _events(run["id"], "release_adopted") == []


def test_PLANTED_a_strategy_that_cannot_be_read_is_refused(world, monkeypatch, release, tmp_path):
    run = _release_run(world, monkeypatch)
    release("algo 2")
    (tmp_path / "site" / "relpkg" / "paper" / "RELEASE.json").write_text("not json")

    assert _next_open(world, monkeypatch, run) == []
    assert "could not be read" in _events(run["id"], "member_not_let_in")[0]["reason"]


@pytest.mark.parametrize("opened_first", [True, False])
def test_a_member_defined_before_identities_needs_one_open_on_its_own_release(
    world, monkeypatch, release, opened_first
):
    from services import run_service

    with monkeypatch.context() as before:
        before.setattr(run_service, "_identity", lambda script: None)  # none recorded
        run = _create(world, members=[_member("alpha", "Alpha", env={"ALGO_PAPER_RUN": "a1"})])
        if not opened_first:
            release("algo 2")
        run = _start(world, run, monkeypatch) if not opened_first else run
    if opened_first:
        run = _start(world, run, monkeypatch)
        release("algo 2")
        assert _next_open(world, monkeypatch, run) == ["Alpha"]
    else:
        assert world.host.add == []
        assert "was not recorded" in _events(run["id"], "member_not_let_in")[0]["reason"]


def test_PLANTED_a_release_that_changes_the_d2_rule_is_refused(world, monkeypatch, release):
    release("algo 1", kind="d2")
    run = _release_run(world, monkeypatch)
    release("algo 2", kind="d2", rule="LIMIT = 6")

    assert _next_open(world, monkeypatch, run) == []
    assert "its strategy changed (rule)" in _events(run["id"], "member_not_let_in")[0]["reason"]


@pytest.mark.parametrize("change, let_in", [({}, ["Alpha"]), ({"code": "EXIT = 2"}, [])])
def test_a_member_on_a_published_release_is_compared_with_what_it_held(
    world, monkeypatch, release, change, let_in
):
    from services import run_release, run_release_known, run_service

    held = run_release.strategy_identity(world.scripts / "alpha.py")
    monkeypatch.setitem(run_release_known.KNOWN, "algo 1", {"x_launcher": held})
    with monkeypatch.context() as before:
        before.setattr(run_service, "_identity", lambda script: None)  # none recorded
        run = _create(world, members=[_member("alpha", "Alpha", env={"ALGO_PAPER_RUN": "a1"})])
    release("algo 2", **change)
    _start(world, run, monkeypatch)

    assert [kw["name"] for _sid, kw in world.host.add] == let_in


def test_a_member_whose_write_fails_does_not_take_the_next_one_with_it(world, monkeypatch):
    from database import research_db as rdb
    from services import run_service

    def broken(run, member):
        if member.label == "Alpha":  # a write the database refuses, as a locked file would
            rdb.db_session.add(rdb.StrategyRunEvent(run_id=run.id, kind=None))
            rdb.db_session.commit()

    monkeypatch.setattr(run_service, "_release_refusal", broken)
    run = _start(world, _create(world), monkeypatch)

    assert [kw["name"] for _sid, kw in world.host.add] == ["Beta"]
    assert _events(run["id"], "member_not_let_in")[0]["label"] == "Alpha"
