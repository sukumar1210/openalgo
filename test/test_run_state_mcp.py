"""What the Runs did, over MCP: six read-only tools over a copy of OpenAlgo's state.

Through the tools an assistant calls, envelope included, over a state directory
made here. Never the operator's own: OPENALGO_STATE points at it throughout. The
Runs API, which says whose Runs these are, is answered by the fixture; its own
owner rule is tested in research/test_runs_mcp.py.
"""

import importlib.util
import json
import os
import shutil
import socket
import sqlite3
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest
from openalgo import api

from utils import mcp_tool_registry

TOOLS = {
    "runs_status", "run_ledger", "run_audit", "run_events", "deploy_status", "snapshot_status",
}  # fmt: skip
MEMBER = "mbr_d2"
#: The caller's Runs. The server also holds another owner's "d2", id 9.
RUNS = [
    {"id": 1, "name": "d2", "state": "active"},
    {"id": 2, "name": "pair", "state": "active"},
    {"id": 3, "name": "gone", "state": "stopped"},
    {"id": 4, "name": "fresh", "state": "active"},
]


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
    _answer_runs(server, monkeypatch, 200, {"status": "success", "data": RUNS})
    cap = server._run_state().ROW_CAP
    today = datetime.now(server._run_state().IST)
    (tmp_path / "db").mkdir()
    db = sqlite3.connect(tmp_path / "db" / "research.db")
    db.executescript(
        """CREATE TABLE strategy_run_events
            (id INTEGER PRIMARY KEY, run_id INT, kind TEXT, detail TEXT, created_at TEXT);
        INSERT INTO strategy_run_events VALUES
            (0,1,'started','{}','t'),(999,9,'day_opened','{"day": "another owner"}','t');"""
    )
    event = json.dumps({"day": "2026-12-18", "api_token": "private-value"})
    db.executemany(
        "INSERT INTO strategy_run_events VALUES (?,1,'day_opened',?,'t')",
        [(i, event) for i in range(1, cap + 6)],
    )
    db.commit()
    db.close()

    def entry(name, run_id, ledger=None):
        env = {"ALGO_PAPER_RUN": ledger} if ledger else {}
        return {"name": name, "kind": "run_member", "run_id": run_id, "env": env}

    _write(
        tmp_path / "strategies" / "strategy_configs.json",
        {
            MEMBER: entry("D2", 1, "d2"),
            "mbr_other": entry("Another owner's", 9, "d2"),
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


def _answer_runs(server, monkeypatch, status, body):
    """Have the Runs API answer this, whatever is asked."""
    sdk = api(api_key="key", host="http://openalgo.test")
    answer = httpx.MockTransport(lambda _request: httpx.Response(status, json=body))
    sdk.client = httpx.Client(transport=answer)
    monkeypatch.setattr(server, "client", sdk)


def _d2(server):
    (strategy,) = _ask(server, "runs_status")["rows"][0]["strategies"]
    return strategy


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
    assert (d2["health"]["state"], d2["health"]["source"]) == ("healthy", "own")
    assert d2["health"]["message"] == "Healthy: Waiting for the universe."
    assert d2["last_session"] == {
        "day": _today(), "stage": "TERMINATED_FAIL_CLOSED", "ended": True, "error_code": "DATA_STALE",
    }  # fmt: skip

    ledger = _ask(server, "run_ledger", "d2", 2)
    cap = server._run_state().ROW_CAP
    assert [row["session"] for row in ledger["rows"]] == [f"s{cap + 4}", f"s{cap + 5}"]
    assert set(ledger["rows"][0]) == {*server._run_state().LEDGER_FIELDS, "symbol"}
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
    assert deploy == {"deploy": {"live": "v1", "token": "<redacted>"}}

    closes = state / "paper_data" / "d2_closes_1514.csv"
    closes.write_text("# trade\n# sessions\n# source\n# unavailable=ABC,XYZ\nname,close\n")
    snapshot = _ask(server, "snapshot_status")
    assert snapshot["snapshot"]["unavailable_name_count"] == 2
    ((used,),) = [snapshot["sources_used_today"]["d2"]]
    assert used["closes_source"] == "SNAPSHOT"
    assert "starts with d2" in snapshot["assumed"]


def test_a_long_answer_is_cut_and_says_so(server, state):
    cap = server._run_state().ROW_CAP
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


def test_only_the_callers_own_runs_are_answered_for(server, state, monkeypatch):
    """Another owner has a "d2" too. Names are unique to an owner, not to the server."""
    theirs = [{"session": "another owner", "status": "VALID_TRADE"}]
    _write(state / "strategies" / "state" / "mbr_other" / "paper_ledger_d2.jsonl", theirs)
    assert "another owner" not in json.dumps(_ask(server, "run_ledger", "d2"))
    assert "another owner" not in json.dumps(_ask(server, "run_events"))
    assert len(_ask(server, "runs_status")["rows"]) == len(RUNS)

    # Not knowing whose they are is not having none.
    refusal = {"status": "error", "error_type": "unavailable", "message": "not known"}
    for status, body in ((503, refusal), (502, "Bad Gateway")):
        _answer_runs(server, monkeypatch, status, body)
        for tool, args in (("runs_status", ()), ("run_events", ()), ("run_ledger", ("d2",))):
            assert _refused(server, tool, *args)[0] == "unavailable"


def test_a_server_that_never_answers_is_not_waited_for(server, state, monkeypatch):
    """The SDK waits two minutes. A read that only needs to know whose Runs these are does not."""
    assert server.RUNS_LOOKUP_SECONDS <= 10
    monkeypatch.setattr(server, "RUNS_LOOKUP_SECONDS", 0.3)
    with socket.create_server(("127.0.0.1", 0)) as silent:  # accepts, and says nothing
        host = f"http://127.0.0.1:{silent.getsockname()[1]}"
        monkeypatch.setattr(server, "client", api(api_key="key", host=host))
        started = time.perf_counter()
        kind, why = _refused(server, "runs_status")
        assert time.perf_counter() - started < 5
        assert kind == "unavailable" and "timed out" in why
        _write(state / "paper_data" / "deploy_status.json", {"live": "v1"})
        assert _ask(server, "deploy_status") == {"deploy": {"live": "v1"}}, "it needs no lookup"


def _server_without(missing, tmp_path, monkeypatch):
    """This server from a copy of its files that lacks one of them."""
    root = Path(mcp_tool_registry.__file__).parents[1]
    copy = tmp_path / "install"
    shutil.copytree(root / "mcp", copy / "mcp")
    (copy / "services").mkdir()
    shutil.copy(root / "services" / "run_status.py", copy / "services")
    (copy / missing).unlink()
    spec = importlib.util.spec_from_file_location("mcp_server_copy", copy / "mcp" / "mcpserver.py")
    server = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(server)
    _answer_runs(server, monkeypatch, 200, {"status": "success", "data": RUNS})
    return server


def test_without_the_status_reader_only_health_is_unavailable(
    server, state, tmp_path, tmp_path_factory, monkeypatch
):
    copy = _server_without("services/run_status.py", tmp_path_factory.mktemp("a"), monkeypatch)
    assert copy.ACTIVE_TOOL_NAMES == server.ACTIVE_TOOL_NAMES
    strategy = _d2(copy)
    assert set(strategy["health"]) == {"unavailable"}
    assert "run_status.py could not be loaded" in strategy["health"]["unavailable"]
    assert strategy["last_session"]["stage"] == "TERMINATED_FAIL_CLOSED"
    assert _ask(copy, "run_ledger", "d2", 1)["total"] == 1
    assert _ask(copy, "run_audit", "d2", _today())["total"] == 3
    assert _ask(copy, "snapshot_status")["sources_used_today"]["d2"][0]["closes_source"]

    copy = _server_without("mcp/run_state.py", tmp_path_factory.mktemp("b"), monkeypatch)
    assert copy.ACTIVE_TOOL_NAMES == server.ACTIVE_TOOL_NAMES
    assert _ask(copy, "runs_list") == RUNS
    kind, why = _refused(copy, "runs_status")
    assert kind == "unavailable" and "run_state.py could not be loaded" in why


def test_records_are_found_under_the_strategys_own_ledger_name(server, state):
    """Its ALGO_PAPER_RUN, which need not be the Run's name."""
    records = state / "strategies" / "state" / MEMBER
    configs = state / "strategies" / "strategy_configs.json"
    log = records / "paper_audit" / f"{_today()}-abc.jsonl"
    log.write_text(log.read_text().replace('"run": "d2"', '"run": "d2_v2"'))
    (records / "paper_ledger_d2.jsonl").rename(records / "paper_ledger_d2_v2.jsonl")

    # Under the name it no longer writes, the day is not an empty one.
    kind, why = _refused(server, "run_audit", "d2", _today())
    assert kind == "unavailable" and str(log) in why and "4 events, none of them" in why
    assert set(_d2(server)["last_session"]) == {"unavailable"}
    assert set(_ask(server, "snapshot_status")["sources_used_today"]["d2"]) == {"unavailable"}

    now = datetime.now(server._run_state().IST)
    for env in (
        {"ALGO_PAPER_RUN": "d2_v2"},
        {},
    ):  # {}: its script's own name, which its report says
        entries = json.loads(configs.read_text())
        entries[MEMBER]["env"] = env
        _write(configs, entries)
        _write(records / "runs_status" / "d2_v2.json", _report(now, run="d2_v2"))
        assert _ask(server, "run_ledger", "d2", 1)["total"] == 1
        assert _ask(server, "run_audit", "d2", _today())["total"] == 3
        assert _d2(server)["last_session"]["stage"] == "TERMINATED_FAIL_CLOSED"
        assert _ask(server, "snapshot_status")["sources_used_today"]["d2"][0]["closes_source"]

    # Reports that cannot be listed leave the name unknown: not a Run with no records.
    entries[MEMBER]["env"] = {}
    _write(configs, entries)
    (records / "runs_status").rename(records / "moved")
    (records / "runs_status").write_text("a file where the directory should be")
    assert _d2(server)["health"]["reason"] == "unreadable"
    assert set(_d2(server)["last_session"]) == {"unavailable"}
    assert "not known" in _refused(server, "run_ledger", "d2")[1]

    assert server._run_state().LEDGER_NAME == server._run_state().status_reader().NAME
    entries[MEMBER]["env"] = {"ALGO_PAPER_RUN": "../../mbr_other/x"}
    _write(configs, entries)
    assert "not known" in _refused(server, "run_ledger", "d2")[1]


def test_no_secret_is_shown_whatever_it_is_called_and_wherever_it_is(server, state):
    path = state / "paper_data" / "deploy_status.json"
    names = (
        "APP_KEY", "api-key", "API_KEY", "apiKey", "Authorization", "pwd", "pass", "db_pass",
        "passphrase", "PRIVATE_KEY", "BROKER_API_SECRET", "API_KEY_PEPPER", "FERNET_SALT",
        "signing-key", "otp", "jwt",
    )  # fmt: skip
    in_a_text = [
        "BROKER_API_SECRET=private", "started with API_KEY='private one', then left",
        '{"password": "private"}', "Authorization: Bearer private.one", "sent Bearer 1private",
        "sent Bearer privatelettersonly", "postgres://me:private@host/db", "https://private@host/x",
        "https://host/x?key=private", "https://host/cb?ok=1&code=private#private",
        "https://host/x?X-Amz-Signature=private&ok=1",
        "APP_KEY = private; next", "https://host/cb?request_token=private&status=ok",
        json.dumps(json.dumps({"API_KEY": "private one"})), "--api-key private", "pwd => private",
        "Cookie: a=private; b=private", "API_KEY=one,private", "API_KEY='private and cut off",
    ]  # fmt: skip
    for name in names:
        _write(path, {name: "private"})
        assert _ask(server, "deploy_status")["deploy"] == {name: "<redacted>"}
    for text in in_a_text:
        for where in ({"env": text}, {"lines": ["plain", text]}, {"a": [{"b": text}]}):
            _write(path, where)
            assert "<redacted>" in json.dumps(_ask(server, "deploy_status")), text
    # A long text must not hold up the one worker that serves every request.
    for text in ("-" * 400_000, "token" * 40_000, "API_KEY='" * 40_000):
        started = time.perf_counter()
        server._run_state().redact(text)
        assert time.perf_counter() - started < 3
    # And what is not one is left as it is.
    plain = {
        "image": "fork:abc",
        "bypass": "yes",
        "note": "token expired, key levels: 3; closes_source=SNAPSHOT, passed=3",
        "n": 1,
    }
    plain |= {"pass_rate": 0.4, "token_count": 3, "credentials_ok": True, "basalt": "rock"}
    plain["told"] = "Bearer of bad news: pass_rate=0.4, http://host:5000/x?page=2, a@b.c"
    _write(path, plain)
    assert _ask(server, "deploy_status")["deploy"] == plain


def test_what_cannot_be_read_is_unavailable_never_empty_or_fine(server, state, monkeypatch):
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
    assert rows["fresh"][0]["health"]["state"] == "unknown"
    assert "not known" in _refused(server, "run_ledger", "fresh")[1]

    # Health is the Runs pages' reader's answer: each of its rules holds here too.
    now = datetime.now(server._run_state().IST)
    file = state / "strategies" / "state" / MEMBER / "runs_status" / "d2.json"
    for changed, reason in (
        ({"valid_until": (now - timedelta(seconds=1)).isoformat()}, "late"),
        ({"valid_until": "2099-01-01T00:00:00+05:30"}, "over_long"),
        ({"written_at": (now + timedelta(minutes=1)).isoformat()}, "future"),
        ({"run": "res1"}, "run_mismatch"),
        ({"schema": 2}, "wrong_schema"),
        ({"health": "great"}, "malformed"),
        ({"message": "x" * 5000}, "too_large"),
    ):
        _write(file, _report(now, **changed))
        health = _d2(server)["health"]
        assert (health["state"], health["reason"]) == ("unknown", reason)
    _write(file, _report(now, message="\x1b[31m" + "x" * 900))
    assert len(_d2(server)["health"]["message"]) < 220, "cleaned and cut"
    file.unlink()
    os.mkfifo(file)  # opening one waits for a writer that never comes
    assert _d2(server)["health"]["reason"] == "unreadable"
    ledger = state / "strategies" / "state" / MEMBER / "paper_ledger_d2.jsonl"
    ledger.unlink()
    os.mkfifo(ledger)
    assert "not a regular file" in _refused(server, "run_ledger", "d2")[1]

    # A directory that cannot be listed is not one with no sessions in it.
    audit = state / "strategies" / "state" / MEMBER / "paper_audit"
    audit.rename(audit.with_name("moved"))
    audit.write_text("not a directory")
    assert set(_d2(server)["last_session"]) == {"unavailable"}
    audit.unlink()
    audit.with_name("moved").rename(audit)
    log = audit / f"{_today()}-abc.jsonl"
    whole = log.read_text()
    log.write_text(whole.replace("UNIVERSE_READY", "SOMETHING_ELSE"))
    assert "no UNIVERSE_READY" in str(_ask(server, "snapshot_status")["sources_used_today"]["d2"])
    log.write_text("")
    assert "is empty" in _refused(server, "run_audit", "d2", _today())[1]
    log.write_text(whole + '{"run": "d2", "event_')
    assert _refused(server, "run_audit", "d2", _today())[0] == "unavailable", "cut mid-line"

    # A file the container does not have is named, with the first directory missing.
    kind, why = _refused(server, "deploy_status")
    assert kind == "unavailable" and "deploy_status.json" in why
    assert "unavailable" in _ask(server, "snapshot_status")["snapshot"]
    (state / "paper_data").rename(state / "elsewhere")
    assert f"{state / 'paper_data'} does not exist" in _refused(server, "deploy_status")[1]

    # With no files nothing is known of any Run but its state.
    monkeypatch.setenv("OPENALGO_STATE", str(state / "nowhere"))
    for tool, args in (
        ("run_events", ()),
        ("run_ledger", ("d2",)),
        ("run_audit", ("d2", _today())),
    ):
        assert _refused(server, tool, *args)[0] == "unavailable", tool
    for row in _ask(server, "runs_status")["rows"]:
        assert set(row["strategies"]) == {"unavailable"}
    monkeypatch.delenv("OPENALGO_STATE")
    monkeypatch.setattr(server._run_state(), "INSTALL", state / "nowhere")
    monkeypatch.setattr(server._run_state(), "HOST_STATE", state / "nowhere")
    assert "OPENALGO_STATE" in _refused(server, "runs_status")[1]


def test_nothing_here_can_write(server, state, tmp_path):
    run_state = server._run_state()
    # A "?" in the path ends the file name in a URI, and with it went mode=ro.
    for root in (state, tmp_path / "st?x"):
        (root / "db").mkdir(parents=True, exist_ok=True)
        sqlite3.connect(root / "db" / "research.db").execute("CREATE TABLE IF NOT EXISTS t (a)")
        with pytest.raises(run_state.SourceUnavailable, match="readonly"):
            run_state.query(root, "DELETE FROM t")
    assert not (tmp_path / "st").exists()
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

    code = """
import importlib.util, sys
spec = importlib.util.spec_from_file_location("server", "mcp/mcpserver.py")
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)
assert server._run_state().status_reader().read  # both are loaded on first use
print([m for m in sys.modules if m.split(".")[0] in ("utils", "services", "database")])
"""
    env = {**os.environ, "OPENALGO_MCP_HTTP_BOOT": "1"}
    out = subprocess.run(
        [sys.executable, "-P", "-c", code], capture_output=True, text=True, env=env, timeout=50
    )
    assert out.stdout.strip().splitlines()[-1] == "[]", out.stderr[-500:]
