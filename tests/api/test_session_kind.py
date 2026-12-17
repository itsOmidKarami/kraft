"""A sign-in's kind: what the server records, and what it lets that session do."""

from __future__ import annotations

import pytest
from starlette.requests import Request
from support.sign_in import set_password

from kraft import auth as auth_mod
from kraft.api import deps
from kraft.api.routes import agents

pytestmark = pytest.mark.api_client(peer=("10.0.0.5", 54321))


def _kinds(client) -> list[str]:
    return client.portal.call(
        lambda: client.app.state.db.read(
            lambda c: [r[0] for r in c.execute("SELECT kind FROM auth_sessions")]
        )
    )


@pytest.mark.parametrize(
    ("body", "kind"),
    [
        ({}, "unknown"),
        ({"kind": "browser"}, "browser"),
        ({"kind": "console"}, "console"),
        ({"kind": "mcp"}, "mcp"),
    ],
    ids=["none-sent-is-unknown", "web-ui", "console", "mcp"],
)
def test_a_sign_in_stores_the_kind_it_names(client, monkeypatch, body, kind):
    set_password(client, monkeypatch)
    assert client.post("/api/login", json={"password": "hunter2", **body}).status_code == 200
    assert _kinds(client) == [kind]


@pytest.mark.parametrize("kind", ["root", "unknown"], ids=["made-up", "claims-unknown"])
def test_an_unnamed_kind_is_refused_and_stores_nothing(client, monkeypatch, kind):
    set_password(client, monkeypatch)
    resp = client.post("/api/login", json={"password": "hunter2", "kind": kind})
    assert resp.status_code == 422
    assert _kinds(client) == []


async def test_touch_session_answers_a_live_sessions_kind_and_none_for_an_unknown_token(
    database,
):
    await database.write(
        lambda c: auth_mod.create_session(c, "t", label="l", ip="", expiry_days=1, kind="mcp")
    )
    assert await database.write(lambda c: auth_mod.touch_session(c, "t")) == "mcp"
    assert await database.write(lambda c: auth_mod.touch_session(c, "other")) is None


@pytest.mark.parametrize(
    ("kind", "by"),
    [
        ("mcp", "assistant"),
        ("console", "human"),
        ("browser", "human"),
        ("unknown", "human"),
        (None, "human"),
    ],
    ids=["mcp", "console", "browser", "unknown", "no-session"],
)
def test_a_sessions_kind_alone_says_whether_an_assistant_called(kind, by):
    scope = {"type": "http", "headers": [], **({"state": {"session_kind": kind}} if kind else {})}
    assert deps.caller(Request(scope)).by == by


AGENT = {"X-Kraft-Client": "mcp", "X-Kraft-Agent": "harness=claude-code"}
ASK = {"name": "reviewer", "kind": "gate_review", "reason": "review plans", "gates": ["*"]}


@pytest.mark.parametrize(
    ("kind", "verb", "status"),
    [
        ("mcp", "approve", 403),
        ("console", "approve", 403),
        (None, "approve", 403),
        ("mcp", "reject", 403),
        ("browser", "approve", 200),
    ],
    ids=["mcp-approves", "console-approves", "unknown-approves", "mcp-rejects", "browser-approves"],
)
def test_only_a_browser_session_decides_a_role_request(client, monkeypatch, kind, verb, status):
    set_password(client, monkeypatch)
    # None: the client names no kind, as the VS Code extension does
    sign_in = {"password": "hunter2"} | ({"kind": kind} if kind else {})
    assert client.post("/api/login", json=sign_in).status_code == 200
    rid = client.post("/api/agents/role-requests", json=ASK, headers=AGENT).json()["request_id"]
    body = {"scope": "once", "who": "session", "decides": False} if verb == "approve" else {}
    resp = client.post(f"/api/agents/role-requests/{rid}/{verb}", json=body)
    assert resp.status_code == status
    if status == 403:
        # an mcp session is an assistant's, so the person check refuses it first
        said = "only a person" if kind == "mcp" else agents.BROWSER_ONLY
        assert resp.json()["detail"].startswith(said)
        assert client.get(f"/api/agents/role-requests/{rid}").json()["status"] == "pending"


def _signed_in_as(client, monkeypatch, kind):
    set_password(client, monkeypatch)
    sign_in = {"password": "hunter2"} | ({"kind": kind} if kind else {})
    assert client.post("/api/login", json=sign_in).status_code == 200


def _session_id(client):
    return client.get("/api/sessions").json()["sessions"][0]["id"]


@pytest.mark.parametrize(
    "call",
    [
        lambda c: c.put("/api/access", json={"password": "x", "current_password": "hunter2"}),
        lambda c: c.put("/api/access", json={"bind": "0.0.0.0", "allowed_hosts": ["k.example"]}),
        lambda c: c.delete(f"/api/sessions/{_session_id(c)}"),
    ],
    ids=["password", "bind-and-hosts", "revoke-session"],
)
@pytest.mark.parametrize("kind", ["mcp", "console", None], ids=["mcp", "console", "unknown"])
def test_only_a_browser_session_changes_who_may_sign_in(client, monkeypatch, kind, call):
    """A session that isn't a browser's can't change the password, the bind or
    the sessions: else it could set a password and sign itself in as a browser."""
    _signed_in_as(client, monkeypatch, kind)
    resp = call(client)
    assert resp.status_code == 403
    assert resp.json()["detail"] == deps.BROWSER_ONLY_ACCESS
    assert auth_mod.verify_password("hunter2", client.app.state.access["password_hash"])
    assert len(client.get("/api/sessions").json()["sessions"]) == 1


@pytest.mark.parametrize(
    ("current", "status"),
    [(None, 403), ("wrong", 403), ("hunter2", 200)],
    ids=["none-given", "wrong", "right"],
)
def test_changing_a_set_password_needs_the_current_one(client, monkeypatch, current, status):
    _signed_in_as(client, monkeypatch, "browser")
    body = {"password": "new"} | ({"current_password": current} if current else {})
    resp = client.put("/api/access", json=body)
    assert resp.status_code == status
    kept = "new" if status == 200 else "hunter2"
    assert auth_mod.verify_password(kept, client.app.state.access["password_hash"])


def test_a_browser_session_still_revokes_another_session(client, monkeypatch):
    _signed_in_as(client, monkeypatch, "browser")
    assert client.delete(f"/api/sessions/{_session_id(client)}").status_code == 204


@pytest.mark.parametrize(("kind", "by"), [("mcp", "assistant"), ("browser", "human")])
def test_the_event_stream_reads_its_sessions_kind(client, monkeypatch, kind, by):
    _signed_in_as(client, monkeypatch, kind)
    seen = []
    real = deps.caller
    monkeypatch.setattr(deps, "caller", lambda r: seen.append(real(r)) or seen[-1])
    with client.websocket_connect("/api/ws/events"):
        pass
    assert [c.by for c in seen] == [by]
