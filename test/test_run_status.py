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
from services.run_status import State  # noqa: E402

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
        "message": "Unknown: last report 10:15",
        "as_of": "2026-12-08T10:15:02+05:30",
    }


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
    assert answer["state"] is State.UNKNOWN
    assert answer["message"] == "Unknown: last report 10:15"


# --------------------------------------------------------------------------- #
# Nothing to vouch for: no status reported
# --------------------------------------------------------------------------- #


def _no_status(answer):
    return answer == {"state": State.UNKNOWN, "message": run_status.NO_STATUS, "as_of": None}


def test_no_file(status_dir):
    assert _no_status(run_status.read("res1", NOW))


def test_no_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(run_status, "STATUS_DIR", tmp_path / "missing")
    assert _no_status(run_status.read("res1", NOW))


@pytest.mark.parametrize(
    "text",
    [
        "",  # created, not yet written
        json.dumps(_live())[:60],  # cut off mid-object by a killed writer
        "not json",
        "[1, 2]",  # JSON, not an object
        '{"schema": 1, "run": "res1", "pad": "' + "x" * 4100 + '"}',  # over 4 KB
        b'{"schema": 1, "run": "\xff"}',  # not UTF-8
    ],
    ids=["empty", "cut-off", "not-json", "not-an-object", "over-4kb", "not-utf8"],
)
def test_an_unreadable_file(status_dir, text):
    _write(status_dir, text)
    assert _no_status(run_status.read("res1", NOW))


@pytest.mark.parametrize(
    "overrides",
    [
        {"schema": 2},
        {"schema": True},
        {"schema": "1"},
        {"run": "res2"},
        {"health": "good"},
        {"message": None},
        {"written_at": "2026-12-08T10:15:02"},  # no offset
        {"valid_until": "2026-12-08T10:18:02"},  # no offset
        {"written_at": "08/12/2026 10:15"},
        {"written_at": (NOW + timedelta(minutes=1)).isoformat()},  # from the future
    ],
    ids=[
        "schema-2",
        "schema-bool",
        "schema-str",
        "run-differs",
        "unknown-health",
        "no-message",
        "written-no-offset",
        "valid-no-offset",
        "written-not-iso",
        "written-in-future",
    ],
)
def test_a_report_outside_the_contract(status_dir, overrides):
    _write(status_dir, _live(**overrides))
    assert _no_status(run_status.read("res1", NOW))


@pytest.mark.parametrize("field", list(run_status.REQUIRED))
def test_a_missing_field(status_dir, field):
    report = _live()
    del report[field]
    _write(status_dir, report)
    assert _no_status(run_status.read("res1", NOW))


@pytest.mark.parametrize(
    "name", ["../res1", "a/b", "res 1", "", "x" * 65, ".hidden", None, "res1.json"]
)
def test_a_name_outside_the_pattern_is_refused_before_any_path_is_built(
    status_dir, monkeypatch, name
):
    def no_path(*args, **kwargs):
        raise AssertionError("a path was built")

    monkeypatch.setattr(run_status, "STATUS_DIR", type("Dir", (), {"__truediv__": no_path})())
    assert _no_status(run_status.read(name, NOW))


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
