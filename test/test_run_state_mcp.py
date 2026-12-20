"""What the Runs did, over MCP: six read-only tools over a copy of OpenAlgo's state.

Through the tools an assistant calls, envelope included, over a state directory
made here. Never the operator's own: OPENALGO_STATE points at it throughout.
"""

import json
import os
import sqlite3
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from utils import mcp_tool_registry

TOOLS = {
    "runs_status", "run_ledger", "run_audit", "run_events", "deploy_status", "snapshot_status",
}  # fmt: skip
MEMBER = "mbr_d2"


def _today() -> str:
    return datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = value if isinstance(value, list) else [value]
    path.write_text("\n".join(map(json.dumps, rows)) + "\n", encoding="utf-8")


def _report(now, **changed):
    return {
        "schema": 1,
        "run": "d2",
        "written_at": (now - timedelta(minutes=1)).isoformat(),
        "valid_until": (now + timedelta(minutes=2)).isoformat(),
        "health": "ok",
        "message": "Waiting for the universe.",
        **changed,
    }


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setenv("OPENALGO_MCP_HTTP_BOOT", "1")
    return mcp_tool_registry._load_mcpserver_module()


@pytest.fixture
def state(tmp_path, monkeypatch, server):
    """Four Runs: d2 with one strategy, pair with two, gone (stopped) and fresh with none to show."""
    monkeypatch.setenv("OPENALGO_STATE", str(tmp_path))
    cap = server.run_state.ROW_CAP
    today = datetime.now(server.run_state.IST)
    (tmp_path / "db").mkdir()
    db = sqlite3.connect(tmp_path / "db" / "research.db")
    db.executescript(
        """CREATE TABLE strategy_runs (id INTEGER PRIMARY KEY, name TEXT, status TEXT);
        CREATE TABLE strategy_run_events
            (id INTEGER PRIMARY KEY, run_id INT, kind TEXT, detail TEXT, created_at TEXT);
        INSERT INTO strategy_runs VALUES
            (1,'d2','active'),(2,'pair','active'),(3,'gone','stopped'),(4,'fresh','active');
        INSERT INTO strategy_run_events VALUES (0,1,'started','{}','t');"""
    )
    event = json.dumps({"day": "2026-12-18", "api_token": "private-value"})
    db.executemany(
        "INSERT INTO strategy_run_events VALUES (?,1,'day_opened',?,'t')",
        [(i, event) for i in range(1, cap + 6)],
    )
    db.commit()
    db.close()

    def entry(name, run_id):
        return {"name": name, "kind": "run_member", "run_id": run_id, "account_token": "private"}

    _write(
        tmp_path / "strategies" / "strategy_configs.json",
        {
            MEMBER: entry("D2", 1),
            "mbr_a": entry("A", 2),
            "mbr_b": entry("B", 2),
            "mbr_new": entry("New", 4),
            "upload": {"name": "gone", "kind": None, "run_id": None},
        },
    )
    records = tmp_path / "strategies" / "state" / MEMBER
    ledger = [
        {"session": f"s{n}", "status": "VALID_TRADE", "gross_bps": n, "net_costed_bps": n - 1,
         "explicit_cost_bps": 1, "signal": {"symbol": "ABC.NS"}, "provenance": "left out"}
        for n in range(1, cap + 6)
    ]  # fmt: skip
    _write(records / "paper_ledger_d2.jsonl", ledger)
    audit = [
        {"run": "d2", "event_type": "SESSION_CREATED", "seq": 1, "detail": {"api_key": "private-value"}},
        {"run": "d2", "event_type": "UNIVERSE_READY", "seq": 2, "detail": {"closes_source": "SNAPSHOT"}},
        {"run": "other", "event_type": "UNIVERSE_READY", "seq": 3, "detail": {}},
        {"run": "d2", "event_type": "TERMINATED_FAIL_CLOSED", "seq": 4, "error_code": "DATA_STALE"},
    ]  # fmt: skip
    _write(records / "paper_audit" / f"{_today()}-abc.jsonl", audit)
    _write(records / "paper_audit" / "2026-01-01-old.jsonl", audit[:1])
    _write(records / "runs_status" / "d2.json", _report(today))
    (records.parent / "mbr_new").mkdir()
    # Of a strategy named as the stopped Run was, from before there were Runs.
    _write(tmp_path / "paper_data" / "paper_ledger_gone.jsonl", ledger[:1])
    return tmp_path


def _ask(server, tool, *args):
    answer = json.loads(getattr(server, tool)(*args))
    assert answer["_openalgo_mcp_security"]["trust"] == "untrusted_tool_output"
    assert "private" not in json.dumps(answer), "a secret was shown"
    return answer["data"]


def _refused(server, tool, *args):
    error = _ask(server, tool, *args)["error"]
    return error["error_type"], error["message"]


def test_the_runs_records_are_read_through_the_tools(server, state):
    status = _ask(server, "runs_status")
    assert "not checked here" in status["not_included"]
    runs = {row["run"]: row for row in status["rows"]}
    assert {run: row["state"] for run, row in runs.items()} == {
        "d2": "active", "pair": "active", "gone": "stopped", "fresh": "active",
    }  # fmt: skip
    (d2,) = runs["d2"]["strategies"]
    assert d2["strategy"] == "D2"
    assert (d2["status"]["health"], d2["status"]["message"]) == ("ok", "Waiting for the universe.")
    assert d2["last_session"] == {
        "day": _today(), "stage": "TERMINATED_FAIL_CLOSED", "ended": True, "error_code": "DATA_STALE",
    }  # fmt: skip

    ledger = _ask(server, "run_ledger", "d2", 2)
    cap = server.run_state.ROW_CAP
    assert [row["session"] for row in ledger["rows"]] == [f"s{cap + 4}", f"s{cap + 5}"]
    assert set(ledger["rows"][0]) == {*server.run_state.LEDGER_FIELDS, "symbol"}
    assert ledger["rows"][0]["symbol"] == "ABC.NS"

    audit = _ask(server, "run_audit", "d2", _today())
    assert [row["seq"] for row in audit["rows"]] == [1, 2, 4], "another Run's event is left out"
    assert audit["rows"][0]["detail"] == {"api_key": "<redacted>"}
    only = _ask(server, "run_audit", "d2", _today(), ["UNIVERSE_READY"])
    assert [row["seq"] for row in only["rows"]] == [2]

    events = _ask(server, "run_events", "d2", 1)
    assert events["rows"][0]["detail"] == {"day": "2026-12-18", "api_token": "<redacted>"}

    _write(state / "paper_data" / "deploy_status.json", {"live": "v1", "token": "private-value"})
    deploy = _ask(server, "deploy_status")
    assert deploy["deploy"] == {"live": "v1", "token": "<redacted>"} and deploy["written"]

    closes = state / "paper_data" / "d2_closes_1514.csv"
    closes.write_text("# trade\n# sessions\n# source\n# unavailable=ABC,XYZ\nname,close\n")
    snapshot = _ask(server, "snapshot_status")
    assert snapshot["snapshot"]["unavailable_name_count"] == 2
    ((used,),) = [snapshot["sources_used_today"]["d2"]]
    assert used["closes_source"] == "SNAPSHOT"


def test_a_long_answer_is_cut_and_says_so(server, state):
    cap = server.run_state.ROW_CAP
    for tool in ("run_ledger", "run_events"):
        answer = _ask(server, tool, "d2", cap + 5)
        assert (len(answer["rows"]), answer["truncated"], answer["total"]) == (cap, True, cap + 5)
    assert _ask(server, "run_ledger", "d2", cap + 5)["rows"][-1]["session"] == f"s{cap + 5}", (
        "the newest rows are the ones kept"
    )


def test_a_wrong_argument_is_refused_not_answered_with_nothing(server, state):
    for run in ("../../etc/passwd", "nope", ""):
        for tool, args in (("run_ledger", ()), ("run_audit", (_today(),)), ("run_events", ())):
            error_type, message = _refused(server, tool, run, *args)
            assert error_type == "invalid" and "There is no Run named" in message
    assert _refused(server, "run_audit", "d2", "../../x")[0] == "invalid"
    assert _refused(server, "run_ledger", "d2", 0)[0] == "invalid"


def test_what_cannot_be_read_is_unavailable_never_empty_or_fine(server, state, monkeypatch):
    def d2():
        (strategy,) = _ask(server, "runs_status")["rows"][0]["strategies"]
        return strategy

    # A stopped Run is not given the older ledger of the same name.
    kind, why = _refused(server, "run_ledger", "gone")
    assert kind == "unavailable" and "older ones of the same name" in why
    rows = {row["run"]: row["strategies"] for row in _ask(server, "runs_status")["rows"]}
    assert "unavailable" in rows["gone"]
    # Nor does a Run of two strategies get one's records as its own.
    assert "A, B" in _refused(server, "run_ledger", "pair")[1]
    assert "unavailable" in rows["pair"][0]["last_session"], "its directory is not there"
    # No ledger yet, no events that day: said, and never [].
    assert _refused(server, "run_ledger", "fresh")[0] == "unavailable"
    assert _refused(server, "run_audit", "d2", "2026-01-02")[0] == "unavailable"
    assert rows["fresh"][0]["last_session"] == "none yet"
    assert "unavailable" in rows["fresh"][0]["status"]

    # A report that no longer holds, or is not this strategy's, is never ok.
    now = datetime.now(server.run_state.IST)
    file = state / "strategies" / "state" / MEMBER / "runs_status" / "d2.json"
    _write(file, _report(now, valid_until=(now - timedelta(seconds=1)).isoformat()))
    assert (d2()["status"]["health"], d2()["status"]["last_health"]) == ("unknown", "ok")
    _write(file, _report(now, written_at=(now + timedelta(minutes=1)).isoformat()))
    assert d2()["status"]["health"] == "unknown"
    for wrong in ({"run": "res1"}, {"schema": 2}, {"health": "great"}, {"valid_until": "soon"}):
        _write(file, _report(now, **wrong))
        assert set(d2()["status"]) == {"unavailable"}, wrong

    # A directory that cannot be listed is not one with no sessions in it.
    audit = state / "strategies" / "state" / MEMBER / "paper_audit"
    audit.rename(audit.with_name("moved"))
    audit.write_text("not a directory")
    assert set(d2()["last_session"]) == {"unavailable"}
    audit.unlink()
    audit.with_name("moved").rename(audit)
    log = audit / f"{_today()}-abc.jsonl"
    log.write_text(log.read_text() + '{"run": "d2", "event_')
    assert _refused(server, "run_audit", "d2", _today())[0] == "unavailable", "cut mid-line"

    # A file the container does not have is named, with the first directory missing.
    kind, why = _refused(server, "deploy_status")
    assert kind == "unavailable" and "deploy_status.json" in why
    assert "unavailable" in _ask(server, "snapshot_status")["snapshot"]
    (state / "paper_data").rename(state / "elsewhere")
    assert f"{state / 'paper_data'} does not exist" in _refused(server, "deploy_status")[1]

    # With no database nothing is known of any Run.
    monkeypatch.setenv("OPENALGO_STATE", str(state / "nowhere"))
    for tool, args in (("runs_status", ()), ("run_events", ()), ("run_ledger", ("d2",))):
        assert _refused(server, tool, *args)[0] == "unavailable", tool
    monkeypatch.delenv("OPENALGO_STATE")
    monkeypatch.setattr(server.run_state, "INSTALL", state / "nowhere")
    monkeypatch.setattr(server.run_state, "HOST_STATE", state / "nowhere")
    assert "OPENALGO_STATE" in _refused(server, "runs_status")[1]


def test_nothing_here_can_write(server, state):
    connection = server.run_state.open_readonly(state)
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        connection.execute("DELETE FROM strategy_runs")
    connection.close()
    before = {p: p.stat().st_mtime_ns for p in state.rglob("*")}
    for tool in TOOLS:
        _ask(server, tool, *{"run_ledger": ("d2",), "run_audit": ("d2", _today())}.get(tool, ()))
    assert {p: p.stat().st_mtime_ns for p in state.rglob("*")} == before
    for tool in TOOLS:
        assert mcp_tool_registry.TOOL_SCOPES[tool] == mcp_tool_registry.SCOPE_READ_RUNS
        assert server.TOOL_META[tool].read_only and server.TOOL_META[tool].toolset == "runs"


def test_the_server_never_loads_the_apps_logging(tmp_path):
    """Importing it rewrites log/errors.jsonl, which the running app is writing to."""
    import subprocess
    import sys

    code = (
        "import runpy, sys; runpy.run_path('mcp/mcpserver.py');"
        "print([m for m in sys.modules if m.split('.')[0] in ('utils', 'services', 'database')])"
    )
    env = {**os.environ, "OPENALGO_MCP_HTTP_BOOT": "1"}
    out = subprocess.run(
        [sys.executable, "-P", "-c", code], capture_output=True, text=True, env=env, timeout=50
    )
    assert out.stdout.strip().splitlines()[-1] == "[]", out.stderr[-500:]
