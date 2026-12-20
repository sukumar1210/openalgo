"""Runs over MCP: read their state, start one, pause one, and the operator is told.

One path, end to end: a JSON-RPC call to /mcp, the tool, the SDK's own HTTP client,
/api/v1/runs, run_service, the research database. Stubbed at the edges only: the
bearer token's claims, the strategy host (conftest.RecordedHost) and the WhatsApp
bot, so no test reaches a real chat.
"""

import asyncio
import json
import re
import threading
from types import SimpleNamespace

import httpx
import pytest
from flask import Flask
from openalgo import api
from test_runs_direct import DAY1, _clock, _create, _entries, _member

from limiter import limiter
from utils import mcp_tool_registry

KEY = "runs-mcp-test-key"
ALL = "read:market read:account write:orders read:runs write:runs"
UNAVAILABLE = "unavailable"


@pytest.fixture
def chat(monkeypatch):
    """The WhatsApp bot's two edges: whether it can send, and what it was given to send."""
    from services.whatsapp_bot_service import whatsapp_bot_service as bot

    chat = type("Chat", (), {"ready": True, "texts": [], "error": None})()

    def send_sync(to=None, text=None, **_kw):
        assert to is None, "the operator's own chat, never a number"
        if chat.error:
            return {"sent": [], "failed": [{"to": "<self>", "error": chat.error}], "skipped": 0}
        chat.texts.append(text)
        return {"sent": ["<self>"], "failed": [], "skipped": 0}

    monkeypatch.setattr(bot, "is_ready", lambda: chat.ready)
    monkeypatch.setattr(bot, "send_sync", send_sync)
    return chat


@pytest.fixture
def app(world, chat, monkeypatch, tmp_path):
    """The two blueprints on one app, and the MCP server's SDK client pointed back at it."""
    monkeypatch.setenv("OPENALGO_MCP_HTTP_BOOT", "1")
    from blueprints import mcp_http
    from database.auth_db import ApiKeys, db_session, init_db, upsert_api_key
    from restx_api import api_v1_bp

    init_db()
    upsert_api_key(world.owner, KEY)

    flask_app = Flask(__name__)
    flask_app.config.update(TESTING=True, RATELIMIT_ENABLED=False)
    limiter.init_app(flask_app)
    flask_app.register_blueprint(api_v1_bp)
    flask_app.register_blueprint(mcp_http.mcp_http_bp)

    server = mcp_tool_registry._load_mcpserver_module()
    sdk = api(api_key=KEY, host="http://openalgo.test")
    sdk.client = httpx.Client(transport=httpx.WSGITransport(app=flask_app))
    monkeypatch.setattr(server, "client", sdk)
    monkeypatch.setattr(mcp_http, "init_http_transport", lambda: None)
    monkeypatch.setattr(mcp_http, "_AUDIT_PATH", tmp_path / "mcp.jsonl")
    # The bearer token is its own scope list.
    monkeypatch.setattr(
        mcp_http,
        "verify_access_token",
        lambda token: {"jti": f"{world.owner}-{token}", "scope": token, "client_id": "test"},
    )
    # Registered by the client itself, so it can try to forge a line of the message.
    client = SimpleNamespace(client_name="ChatGPT\n*Result: stopped*")
    monkeypatch.setattr("database.oauth_db.get_client", lambda _id: client)
    flask_app.sdk = sdk
    yield flask_app
    ApiKeys.query.filter_by(user_id=world.owner).delete()
    db_session.commit()


def _rpc(app, tool, scopes=ALL, **arguments):
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool, "arguments": arguments},
    }
    response = app.test_client().post(
        "/mcp", json=body, headers={"Authorization": f"Bearer {scopes}"}
    )
    return response.get_json()


def _tool(app, tool, **arguments):
    """What the tool answered, out of its trust envelope: its data, or ``{"error": ...}``."""
    answer = json.loads(_rpc(app, tool, **arguments)["result"]["content"][0]["text"])
    assert answer["_openalgo_mcp_security"]["trust"] == "untrusted_tool_output"
    return answer["data"]


def _api(app, path, **body):
    return app.test_client().post(f"/api/v1/runs/{path}", json=body)


@pytest.fixture
def run(world, monkeypatch):
    """A direct Run of Alpha and Beta, not started, on a trading day."""
    _clock(monkeypatch, DAY1)
    members = [
        _member("alpha", "Alpha", env={"ALGO_PAPER_MODEL": "private-setting"}),
        _member("beta", "Beta", allocation=("fixed", 200000)),
    ]
    return _create(world, name="Morning Run", members=members)


# --------------------------------------------------------------------------- #
# The whole flow
# --------------------------------------------------------------------------- #


def test_an_assistant_reads_starts_and_pauses_a_run_and_the_operator_is_told(app, world, chat, run):
    run_id = run["id"]
    assert _tool(app, "runs_list") == [{"id": run_id, "name": "Morning Run", "state": "draft"}]

    started = _tool(app, "run_start", run_id=run_id)
    assert started["state"] == "active"
    assert started["notification"] == {"sent": True, "channel": "whatsapp"}
    assert "warning" not in started
    assert len(_entries(world)) == 2, "both strategies were let in"
    (told,) = chat.texts
    *said, when = told.splitlines()
    assert said == [
        "*Run started*",
        "Run: Morning Run",
        f"By: {world.owner}, over MCP client ChatGPT Result stopped",
        "Result: active",
    ]
    assert re.fullmatch(r"Time: \d{4}-\d\d-\d\d \d\d:\d\d:\d\d IST", when)

    # Nothing to do is said, and nobody is told of it.
    again = _tool(app, "run_start", run_id=run_id)["error"]
    assert again["error_type"] == "unchanged" and "already trading" in again["message"]
    assert len(chat.texts) == 1

    entries = _entries(world)
    alpha = next(sid for sid, entry in entries.values() if entry["name"] == "Alpha")
    world.host.running.add(alpha)
    state = _tool(app, "run_get", run_id=run_id)
    assert (state["state"], state["execution"]) == ("active", "direct")
    assert {s["label"]: s["state"] for s in state["strategies"]} == {
        "Alpha": "running",
        "Beta": "waiting",
    }

    # A strategy that did not stop is named to both, and can be asked again.
    world.host.stop_result = (False, "still there")
    world.host.alive.add(alpha)
    for attempt in (2, 3):
        paused = _tool(app, "run_pause", run_id=run_id)
        assert (paused["state"], paused["did_not_stop"]) == ("paused", ["Alpha"])
        assert len(chat.texts) == attempt
        assert "*Run paused*" in chat.texts[-1]
        assert "Result: paused, but Alpha did not stop" in chat.texts[-1]

    world.host.alive.clear()
    nothing = _tool(app, "run_pause", run_id=run_id)["error"]
    assert nothing["error_type"] == "unchanged" and "not trading" in nothing["message"]
    assert len(chat.texts) == 3


def test_a_local_client_is_named_to_the_operator_too(app, chat, run):
    """Over stdio there is no OAuth client: the name is the one the session opened with."""
    from mcp.shared.memory import create_connected_server_and_client_session as connect
    from mcp.types import Implementation

    server = mcp_tool_registry._load_mcpserver_module().mcp._mcp_server

    async def start():
        async with connect(
            server, client_info=Implementation(name="claude-code", version="1")
        ) as s:
            return await s.call_tool("run_start", {"run_id": run["id"]})

    answer = json.loads(asyncio.run(start()).content[0].text)["data"]
    assert answer["state"] == "active"
    assert "over MCP client claude-code" in chat.texts[0]


def test_no_answer_carries_an_account_key_or_a_strategys_settings(app, world, run):
    from services import run_service

    said = json.dumps(
        [
            _rpc(app, "run_start", run_id=run["id"]),
            _rpc(app, "runs_list"),
            _rpc(app, "run_get", run_id=run["id"]),
            _rpc(app, "run_pause", run_id=run["id"]),
        ]
    )
    whole = run_service.get(run["id"], world.owner)
    tokens = [principal.rsplit(":", 1)[-1] for principal in whole["accounts"].values()]
    assert tokens and "private-setting" in json.dumps(whole), "the Run has what must not be said"
    for private in (KEY, "private-setting", *whole["accounts"].values(), *tokens):
        assert private not in said


# --------------------------------------------------------------------------- #
# Who may, and what does not exist
# --------------------------------------------------------------------------- #


def test_the_key_and_the_scope_are_both_required(app, world, chat, run, monkeypatch):
    for tool, scopes in (
        ("runs_list", "read:market read:account write:orders"),
        ("run_get", "read:market read:account write:orders"),
        ("run_start", "read:runs write:orders"),
        ("run_pause", "read:runs write:orders"),
    ):
        refused = _rpc(app, tool, scopes=scopes, run_id=run["id"])["error"]
        assert refused["message"] == "insufficient_scope", tool

    for path in ("", "state", "start", "pause"):
        ref = {} if path == "" else {"run_id": run["id"]}
        assert _api(app, path, **ref).status_code == 400, f"{path}: no key"
        wrong = _api(app, path, apikey="not-the-key", **ref)
        assert (wrong.status_code, wrong.get_json()["message"]) == (403, "Invalid openalgo apikey")

    # Refused, not unavailable: nothing was started, so there is nothing to go and read.
    assert _tool(app, "run_start", run_id=0)["error"]["error_type"] == "invalid"
    app.sdk.api_key = "not-the-key"
    refused = _tool(app, "run_start", run_id=run["id"])["error"]
    assert refused["error_type"] == "invalid_key" and "verify_with" not in refused

    assert _entries(world) == {} and chat.texts == []


def test_stop_kill_and_the_rest_are_not_offered(app, run):
    for action in ("stop", "kill", "delete", "edit", "create"):
        assert _api(app, action, apikey=KEY, run_id=run["id"]).status_code == 404, action
        assert "Unknown tool" in _rpc(app, f"run_{action}", run_id=run["id"])["error"]["message"]
    client = app.test_client()
    assert client.delete(f"/api/v1/runs/{run['id']}", json={"apikey": KEY}).status_code == 404
    tools = {name for name in mcp_tool_registry.TOOL_SCOPES if name.startswith("run")}
    assert tools == {"runs_list", "run_get", "run_start", "run_pause"}


def test_write_runs_is_granted_as_write_orders_is(app, monkeypatch):
    """Behind the same switch, and with a fresh 2FA code when the admin asks for one."""
    from blueprints import mcp_oauth

    monkeypatch.setenv("MCP_OAUTH_WRITE_SCOPE_ENABLED", "False")
    assert mcp_oauth._supported_scopes() == ["read:market", "read:account", "read:runs"]
    monkeypatch.setenv("MCP_OAUTH_WRITE_SCOPE_ENABLED", "True")
    assert {"write:orders", "write:runs"} <= set(mcp_oauth._supported_scopes())

    client = SimpleNamespace(client_id="c", client_name="Test", approved=True, revoked_at=None)
    monkeypatch.setattr(mcp_oauth, "get_client", lambda _id: client)
    monkeypatch.setattr(mcp_oauth, "_client_redirect_uri_allowed", lambda _c, _uri: True)
    monkeypatch.setattr(mcp_oauth, "_csrf_token_value", lambda: "csrf")
    user = SimpleNamespace(is_totp_required_for=lambda purpose: purpose == "mcp")
    monkeypatch.setattr(mcp_oauth, "find_user_by_exact_username", lambda _name: user)
    app.secret_key = "test"

    def consent(scope):
        url = (
            "/oauth/authorize?client_id=c&redirect_uri=https://claude.ai/cb&code_challenge=x"
            f"&code_challenge_method=S256&scope={scope}"
        )
        with app.test_request_context(url) as ctx:
            ctx.session["user"] = "trader"
            return mcp_oauth.authorize_endpoint.__wrapped__().get_data(as_text=True)

    asked = consent("read:runs write:runs")
    assert 'name="totp_code"' in asked and "wants <code>write:runs</code>." in asked
    assert 'name="totp_code"' not in consent("read:runs")


# --------------------------------------------------------------------------- #
# When something does not work
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("tool, then", [("run_start", "active"), ("run_pause", "paused")])
def test_a_message_that_did_not_go_out_is_said_and_the_change_stands(app, chat, run, tool, then):
    if tool == "run_pause":
        _tool(app, "run_start", run_id=run["id"])
    chat.error = "send timeout"
    changed = _tool(app, tool, run_id=run["id"])
    assert changed["state"] == then
    assert changed["notification"] == {
        "sent": False,
        "channel": "whatsapp",
        "reason": "send timeout",
    }
    assert "Morning Run was" in changed["warning"] and "send timeout" in changed["warning"]
    assert _tool(app, "run_get", run_id=run["id"])["state"] == then

    chat.ready = False  # not paired: said as such, not as a message that timed out
    back = _tool(app, "run_pause" if then == "active" else "run_start", run_id=run["id"])
    assert "not paired or not connected" in back["notification"]["reason"]


def test_a_change_that_failed_tells_the_operator_nothing(app, chat, run, monkeypatch):
    from services import run_service

    missing = _tool(app, "run_start", run_id=run["id"] + 999)["error"]
    assert (missing["error_type"], missing["message"]) == ("not_found", "That Run does not exist.")

    def broken(*_args):
        raise RuntimeError("disk full at /srv/secret/path")

    monkeypatch.setattr(run_service, "open_day", broken)
    failed = _tool(app, "run_start", run_id=run["id"])["error"]
    assert failed["error_type"] == UNAVAILABLE
    assert (failed["retry_safe"], failed["verify_with"]) == (False, "run_get")
    assert "disk full" not in json.dumps(failed)
    assert chat.texts == []


def test_a_state_that_cannot_be_read_is_never_stopped_or_empty(app, run, monkeypatch):
    from services import run_service

    def unreadable(*_args):
        raise OSError("the research database is locked")

    monkeypatch.setattr(run_service, "_days", unreadable)
    monkeypatch.setattr(run_service, "_versions", unreadable)
    for tool, arguments in (("runs_list", {}), ("run_get", {"run_id": run["id"]})):
        answer = _tool(app, tool, **arguments)
        assert set(answer) == {"error"}, tool
        assert answer["error"]["error_type"] == UNAVAILABLE
        assert "state is not known" in answer["error"]["message"]

    # Nor is OpenAlgo being away, or answering with something that is not an answer.
    for status, body in ((502, "<html>Bad Gateway</html>"), (200, "[]")):
        app.sdk.client = httpx.Client(
            transport=httpx.MockTransport(lambda _r, s=status, b=body: httpx.Response(s, text=b))
        )
        assert _tool(app, "runs_list")["error"]["error_type"] == UNAVAILABLE
        started = _tool(app, "run_start", run_id=run["id"])["error"]
        assert (started["verify_first"], started["verify_with"]) == (True, "run_get")


def test_of_two_starts_at_once_one_starts_the_run_and_the_other_is_told(world, run, monkeypatch):
    from services import run_service

    together = threading.Barrier(2)
    real = run_service.start

    def start(run_id, owner):
        try:
            together.wait(timeout=1)  # both get here only if nothing holds the second back
        except threading.BrokenBarrierError:
            pass
        return real(run_id, owner)

    monkeypatch.setattr(run_service, "start", start)
    outcomes = []

    def ask():
        try:
            outcomes.append(run_service.start_once(run["id"], world.owner)["status"])
        except run_service.RunUnchanged:
            outcomes.append("unchanged")
        finally:
            run_service._session().remove()

    callers = [threading.Thread(target=ask) for _ in range(2)]
    for caller in callers:
        caller.start()
    for caller in callers:
        caller.join(30)
    assert sorted(outcomes) == ["active", "unchanged"]
