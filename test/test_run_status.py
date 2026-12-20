"""The runtime status reader: a runtime is never healthy by default.

Each case is one row of the state table in docs/design/63-runs/README.md
("Runtime status"). The files are written as algo-trading writes them; the
reader is pointed at a temporary directory.

Run inside the project root:
    uv run pytest test/test_run_status.py -v
"""

import json
import os
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import run_status  # noqa: E402
from services.run_status import Reason, Source, State  # noqa: E402

IST = ZoneInfo("Asia/Kolkata")
#: Tuesday 8 Dec 2026, 10:16 IST.
NOW = datetime(2026, 12, 8, 10, 16, tzinfo=IST)


@pytest.fixture()
def status_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(run_status, "STATUS_DIR", tmp_path)
    return tmp_path


def _live(**overrides) -> dict:
    """A live file written at 10:15:02, valid for 180 seconds."""
    written = datetime(2026, 12, 8, 10, 15, 2, tzinfo=IST)
    report = {
        "schema": 1,
        "run": "res1",
        "written_at": written.isoformat(),
        "valid_until": (written + timedelta(seconds=180)).isoformat(),
        "health": "ok",
        "message": "Holding SBIN 10 MIS. Disaster stop at 2%.",
        "since": datetime(2026, 12, 8, 10, 2, tzinfo=IST).isoformat(),
    }
    report.update(overrides)
    return report


def _write(status_dir, report, name="res1"):
    if isinstance(report, bytes):
        (status_dir / f"{name}.json").write_bytes(report)
        return
    text = report if isinstance(report, str) else json.dumps(report)
    (status_dir / f"{name}.json").write_text(text)


# --------------------------------------------------------------------------- #
# The three verdicts, fresh
# --------------------------------------------------------------------------- #


def test_a_fresh_ok_reads_healthy(status_dir):
    _write(status_dir, _live())
    assert run_status.read("res1", NOW) == {
        "state": State.HEALTHY,
        "reason": Reason.REPORTED,
        "message": "Healthy: Holding SBIN 10 MIS. Disaster stop at 2%.",
        "as_of": "2026-12-08T10:15:02+05:30",
    }


@pytest.mark.parametrize(
    "health, state, label",
    [("warning", State.WARNING, "Warning"), ("fault", State.FAULT, "Fault")],
)
def test_a_fresh_warning_or_fault_says_since_when(status_dir, health, state, label):
    _write(status_dir, _live(health=health, message="No order sent yet."))
    answer = run_status.read("res1", NOW)
    assert answer["state"] is state
    assert answer["message"] == f"{label} since 10:02: No order sent yet."


@pytest.mark.parametrize("since", [None, "yesterday", "2026-12-08T10:02:00"])
def test_a_missing_or_unreadable_since_is_left_out(status_dir, since):
    report = _live(health="warning", message="No order sent yet.")
    if since is None:
        del report["since"]
    else:
        report["since"] = since  # not a time, or a time without its offset
    _write(status_dir, report)
    answer = run_status.read("res1", NOW)
    assert answer["state"] is State.WARNING
    assert answer["message"] == "Warning: No order sent yet."


def test_a_since_on_an_earlier_day_carries_its_date(status_dir):
    since = datetime(2026, 12, 7, 15, 10, tzinfo=IST).isoformat()
    _write(status_dir, _live(health="fault", message="Exit not filled.", since=since))
    assert run_status.read("res1", NOW)["message"] == "Fault since 7 Dec 15:10: Exit not filled."


def test_a_long_message_is_cut_to_200_characters(status_dir):
    _write(status_dir, _live(message="x" * 250))
    message = run_status.read("res1", NOW)["message"]
    assert message == "Healthy: " + "x" * 197 + "..."


def test_times_are_shown_in_ist_whatever_offset_the_file_uses(status_dir):
    since = datetime(2026, 12, 8, 4, 32, tzinfo=ZoneInfo("UTC")).isoformat()  # 10:02 IST
    _write(status_dir, _live(health="warning", message="Slow fills.", since=since))
    assert run_status.read("res1", NOW)["message"] == "Warning since 10:02: Slow fills."


# --------------------------------------------------------------------------- #
# Late: past its own expiry
# --------------------------------------------------------------------------- #


def test_a_live_file_past_its_expiry_reads_unknown_with_its_time(status_dir):
    _write(status_dir, _live())
    later = datetime(2026, 12, 8, 10, 19, tzinfo=IST)
    assert run_status.read("res1", later) == {
        "state": State.UNKNOWN,
        "reason": Reason.LATE,
        "message": "Unknown: last report 10:15",
        "as_of": "2026-12-08T10:15:02+05:30",
    }


def test_a_report_is_current_up_to_and_including_its_valid_until(status_dir):
    _write(status_dir, _live())
    valid_until = datetime(2026, 12, 8, 10, 18, 2, tzinfo=IST)
    assert run_status.read("res1", valid_until)["state"] is State.HEALTHY
    after = valid_until + timedelta(microseconds=1)
    assert run_status.read("res1", after)["reason"] is Reason.LATE


def test_a_late_report_from_an_earlier_day_carries_its_date(status_dir):
    written = datetime(2026, 12, 8, 15, 10, tzinfo=IST)
    _write(
        status_dir,
        _live(
            written_at=written.isoformat(),
            valid_until=datetime(2026, 12, 9, 9, 17, tzinfo=IST).isoformat(),
            message="Session complete on 8 Dec, exit filled 15:10.",
        ),
    )
    next_day = datetime(2026, 12, 9, 9, 20, tzinfo=IST)
    assert run_status.read("res1", next_day)["message"] == "Unknown: last report 8 Dec 15:10"


def test_a_final_file_stays_valid_across_a_weekend(status_dir):
    friday_close = datetime(2026, 12, 11, 15, 25, tzinfo=IST)
    monday_open = datetime(2026, 12, 14, 9, 17, tzinfo=IST)
    _write(
        status_dir,
        _live(
            written_at=friday_close.isoformat(),
            valid_until=monday_open.isoformat(),
            message="Session complete on 11 Dec, exit filled 15:10.",
        ),
    )
    sunday = datetime(2026, 12, 13, 12, 0, tzinfo=IST)
    assert run_status.read("res1", sunday)["state"] is State.HEALTHY
    assert run_status.read("res1", monday_open + timedelta(minutes=1))["state"] is State.UNKNOWN


def test_a_validity_beyond_seven_days_is_a_writer_fault(status_dir):
    _write(status_dir, _live(valid_until=(NOW + timedelta(days=8)).isoformat()))
    answer = run_status.read("res1", NOW)
    assert (answer["state"], answer["reason"]) == (State.UNKNOWN, Reason.OVER_LONG)
    assert answer["message"] == "Unknown: the status file claims to be valid for more than a week"


# --------------------------------------------------------------------------- #
# Nothing to vouch for: unknown, each with its reason
# --------------------------------------------------------------------------- #


def _unknown(answer, reason):
    assert answer == {
        "state": State.UNKNOWN,
        "reason": reason,
        "message": run_status.UNKNOWN_TEXT[reason],
        "as_of": None,
    }
    return True


def test_no_file(status_dir):
    assert _unknown(run_status.read("res1", NOW), Reason.ABSENT)
    assert run_status.read("res1", NOW)["message"] == "Unknown: no status reported"


def test_no_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(run_status, "STATUS_DIR", tmp_path / "missing")
    assert _unknown(run_status.read("res1", NOW), Reason.ABSENT)


def test_a_file_that_cannot_be_read(status_dir):
    (status_dir / "res1.json").mkdir()  # a directory where the file should be
    assert _unknown(run_status.read("res1", NOW), Reason.UNREADABLE)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no FIFOs on this platform")
def test_a_fifo_where_the_file_should_be_never_blocks(status_dir):
    os.mkfifo(status_dir / "res1.json")  # nothing will ever write to it
    assert _unknown(run_status.read("res1", NOW), Reason.UNREADABLE)


def _padded(size: int) -> bytes:
    """A valid report, padded with spaces to exactly ``size`` bytes."""
    text = json.dumps(_live()).encode()
    return text[:-1] + b" " * (size - len(text)) + b"}"


def test_a_valid_report_of_exactly_4096_bytes_is_read(status_dir):
    _write(status_dir, _padded(4096))
    assert run_status.read("res1", NOW)["state"] is State.HEALTHY


def test_a_valid_report_of_4097_bytes_is_too_large(status_dir):
    _write(status_dir, _padded(4097))
    assert _unknown(run_status.read("res1", NOW), Reason.TOO_LARGE)


@pytest.mark.parametrize(
    "text",
    [
        "",  # created, not yet written
        json.dumps(_live())[:60],  # cut off mid-object
        "not json",
        "[1, 2]",  # JSON, not an object
        b'{"schema": 1, "run": "\xff"}',  # not UTF-8
        "[" * 2048 + "]" * 2048,  # 4 KB nested as deep as it goes
    ],
    ids=["empty", "cut-off", "not-json", "not-an-object", "not-utf8", "nested"],
)
def test_a_file_that_is_not_a_report(status_dir, text):
    _write(status_dir, text if isinstance(text, bytes) else text[: run_status.MAX_BYTES])
    assert _unknown(run_status.read("res1", NOW), Reason.MALFORMED)


@pytest.mark.parametrize(
    "overrides, reason",
    [
        ({"schema": 2}, Reason.WRONG_SCHEMA),
        ({"schema": True}, Reason.MALFORMED),
        ({"schema": "1"}, Reason.MALFORMED),
        ({"run": "res2"}, Reason.RUN_MISMATCH),
        ({"health": "good"}, Reason.MALFORMED),
        ({"health": "unknown"}, Reason.MALFORMED),
        ({"message": None}, Reason.MALFORMED),
        ({"written_at": "2026-12-08T10:15:02"}, Reason.MALFORMED),  # no offset
        ({"valid_until": "2026-12-08T10:18:02"}, Reason.MALFORMED),  # no offset
        ({"written_at": "08/12/2026 10:15"}, Reason.MALFORMED),
        ({"written_at": "0001-01-01T00:00:00+05:30"}, Reason.MALFORMED),  # before year 1 in UTC
        ({"valid_until": "9999-12-31T23:59:59-05:00"}, Reason.MALFORMED),  # past year 9999
        ({"written_at": (NOW + timedelta(minutes=1)).isoformat()}, Reason.FUTURE),
    ],
    ids=[
        "schema-2",
        "schema-bool",
        "schema-str",
        "run-differs",
        "health-good",
        "health-unknown",
        "no-message",
        "written-no-offset",
        "valid-no-offset",
        "written-not-iso",
        "written-overflows",
        "valid-overflows",
        "written-in-future",
    ],
)
def test_a_report_outside_the_contract(status_dir, overrides, reason):
    _write(status_dir, _live(**overrides))
    assert _unknown(run_status.read("res1", NOW), reason)


def test_a_file_nested_past_the_parsers_limit_never_raises(status_dir, monkeypatch):
    """Python 3.12's parser gives up on 4 KB of nesting with RecursionError."""

    def too_deep(*args, **kwargs):
        raise RecursionError("maximum recursion depth exceeded")

    _write(status_dir, _live())
    monkeypatch.setattr(run_status.json, "loads", too_deep)
    assert _unknown(run_status.read("res1", NOW), Reason.MALFORMED)


def test_unknown_is_never_a_verdict_a_file_can_give():
    assert "unknown" not in run_status.HEALTH
    assert State.UNKNOWN not in run_status.HEALTH.values()


@pytest.mark.parametrize("field", list(run_status.REQUIRED))
def test_a_missing_field(status_dir, field):
    report = _live()
    del report[field]
    _write(status_dir, report)
    assert _unknown(run_status.read("res1", NOW), Reason.MALFORMED)


@pytest.mark.parametrize(
    "name", ["../res1", "a/b", "res 1", "", "x" * 65, ".hidden", None, "res1.json"]
)
def test_a_name_outside_the_pattern_is_refused_before_any_path_is_built(
    status_dir, monkeypatch, name
):
    def no_path(*args, **kwargs):
        raise AssertionError("a path was built")

    monkeypatch.setattr(run_status, "STATUS_DIR", type("Dir", (), {"__truediv__": no_path})())
    assert _unknown(run_status.read(name, NOW), Reason.MALFORMED)


def test_each_fault_is_warned_about_once(status_dir, monkeypatch):
    warnings = []
    monkeypatch.setattr(run_status.logger, "warning", lambda *a: warnings.append(a))
    monkeypatch.setattr(run_status, "_warned_at", {})
    _write(status_dir, _live(schema=2))
    for _ in range(3):
        run_status.read("res1", NOW)
    run_status.read("absent_one", NOW)  # a missing file is expected, not a fault
    assert len(warnings) == 1 and warnings[0][2] is Reason.WRONG_SCHEMA
    monkeypatch.setattr(run_status, "WARN_AGAIN_SECONDS", 0)
    run_status.read("res1", NOW)
    assert len(warnings) == 2, "and again after a while"


# --------------------------------------------------------------------------- #
# What a message may show
# --------------------------------------------------------------------------- #


def test_a_message_shows_as_one_line_of_plain_text(status_dir):
    message = "Holding\nSBIN\x00 10\t\x1b[31mMIS\x1b[0m \u202eevil\u202c done"
    _write(status_dir, _live(message=message))
    assert run_status.read("res1", NOW)["message"] == "Healthy: Holding SBIN 10 MIS evil done"


def test_an_empty_message_shows_the_state_alone(status_dir):
    _write(status_dir, _live(message=" \u202e\x00 "))
    assert run_status.read("res1", NOW)["message"] == "Healthy"


def test_a_since_after_the_report_is_ignored(status_dir):
    since = datetime(2026, 12, 8, 10, 15, 3, tzinfo=IST).isoformat()  # a second after written_at
    _write(status_dir, _live(health="warning", message="Slow fills.", since=since))
    assert run_status.read("res1", NOW)["message"] == "Warning: Slow fills."


@pytest.mark.parametrize("since", ["0001-01-01T00:00:00+05:30", "9999-12-31T23:59:59-05:00"])
def test_a_since_out_of_range_never_raises(status_dir, since):
    _write(status_dir, _live(health="fault", message="Exit not filled.", since=since))
    assert run_status.read("res1", NOW)["message"] == "Fault: Exit not filled."


def test_now_without_an_offset_is_a_caller_error(status_dir):
    with pytest.raises(ValueError):
        run_status.read("res1", datetime(2026, 12, 8, 10, 16))


# --------------------------------------------------------------------------- #
# A Run's row: the worst of its members
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "states, expected",
    [
        ([], None),
        ([State.HEALTHY], State.HEALTHY),
        ([State.HEALTHY, State.UNKNOWN], State.UNKNOWN),
        ([State.UNKNOWN, State.WARNING, State.HEALTHY], State.WARNING),
        ([State.WARNING, State.FAULT, State.UNKNOWN], State.FAULT),
    ],
)
def test_worst(states, expected):
    assert run_status.worst(states) == expected


# --------------------------------------------------------------------------- #
# A strategy in a Run: its own directory, then the shared one
# --------------------------------------------------------------------------- #


@pytest.fixture()
def state_dir(status_dir, tmp_path_factory):
    """A strategy's own state directory, with an old healthy report of its name in the shared one."""
    _write(status_dir, _live(message="An older report."))
    own = tmp_path_factory.mktemp("mbr_1")
    (own / "runs_status").mkdir()
    return own


def test_a_strategys_own_report_comes_before_the_shared_one(state_dir):
    _write(state_dir / "runs_status", _live(health="warning", message="The entry was late."))
    for name in ("res1", None):  # None: a launcher that keeps its script's own ledger name
        answer = run_status.read_strategy(name, NOW, state_dir)
        assert (answer["state"], answer["source"]) == (State.WARNING, Source.OWN)
        assert answer["message"].endswith("The entry was late.")


@pytest.mark.parametrize("own", ["{cut", _live(valid_until="soon"), _live(run="res2")])
def test_an_own_report_that_cannot_be_vouched_for_is_unknown_not_the_shared_ones(state_dir, own):
    _write(state_dir / "runs_status", own)
    answer = run_status.read_strategy("res1", NOW, state_dir)
    assert (answer["state"], answer["source"]) == (State.UNKNOWN, Source.OWN)


def test_the_shared_report_is_used_only_without_one_of_its_own_and_is_named(state_dir):
    for where in (state_dir, state_dir / "nowhere"):
        answer = run_status.read_strategy("res1", NOW, where)
        assert (answer["state"], answer["source"]) == (State.HEALTHY, Source.SHARED)


def test_an_own_directory_that_cannot_be_listed_is_unknown_and_not_one_without_reports(state_dir):
    directory = state_dir / "runs_status"
    _write(directory, _live())
    if os.geteuid() != 0:  # root reads it all the same
        directory.chmod(0)
        unreadable = [run_status.read_strategy(name, NOW, state_dir) for name in ("res1", None)]
        directory.chmod(0o700)
        assert {(a["reason"], a["source"]) for a in unreadable} == {(Reason.UNREADABLE, Source.OWN)}
    directory.rename(state_dir / "moved")
    directory.write_text("a file where the directory should be")
    for name in ("res1", None):
        answer = run_status.read_strategy(name, NOW, state_dir)
        assert (answer["reason"], answer["source"]) == (Reason.UNREADABLE, Source.OWN)
        assert answer["message"] == "Unknown: the status file could not be read"


def test_the_newest_report_is_found_past_a_link_to_nothing_and_the_same_way_every_time(state_dir):
    directory = state_dir / "runs_status"
    names = ["b", "c", "a"]
    for name in names:
        _write(directory, _live(run=name), name)
        os.utime(directory / f"{name}.json", (1, 1))
    (directory / "z.json").symlink_to(directory / "gone.json")
    assert run_status.newest_name(state_dir) == "c", "of several written at once, the last by name"
    os.utime(directory / "a.json", (2, 2))
    assert run_status.newest_name(state_dir) == "a"
    # The newest is still held to its own name: one copied in from another strategy is not its.
    _write(directory, _live(run="c"), "a")
    assert run_status.read_strategy(None, NOW, state_dir)["reason"] is Reason.RUN_MISMATCH


def test_no_report_anywhere_is_unknown(state_dir):
    for name in ("res9", None):
        answer = run_status.read_strategy(name, NOW, state_dir)
        assert (answer["state"], answer["reason"]) == (State.UNKNOWN, Reason.ABSENT)
        assert answer["source"] is None
