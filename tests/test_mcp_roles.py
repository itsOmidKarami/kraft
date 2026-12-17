"""Role mode: a session that asked Kraft for a role writes nothing through Kraft's
MCP tools but its own role's, until a coordinator grant covers the call."""

from __future__ import annotations

import asyncio
import inspect
import os

import pytest
from mcp.server.mcpserver.exceptions import ToolError
from support.mcp import _required_args

from kraft import client, identity, mcp
from kraft.identity import AgentIdentity

TOOLS = {t.name: t for t in asyncio.run(mcp.build().list_tools())}
ALL_TOOLS = frozenset(TOOLS)


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.setattr(mcp, "_role", None)
    monkeypatch.delenv("KRAFT_AGENT", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)


def _args(tool: str) -> dict:
    return _required_args(TOOLS[tool])


def _role(*grants, kind="gate_review"):
    return {
        "identity": {"harness": "claude-code", "name": "r", "session": "s1"},
        "kind": kind,
        "grants": list(grants),
    }


def _record_every_client_call(monkeypatch) -> list[str]:
    calls: list[str] = []
    for name in dir(client):
        fn = getattr(client, name)
        if inspect.iscoroutinefunction(fn):

            async def record(*a, _n=name, **k):
                calls.append(_n)
                return {}

            monkeypatch.setattr(client, name, record)
    return calls


def test_role_mode_leaves_only_reads():
    assert mcp.ROLE_MODE_TOOLS == {
        "list_work_items",
        "get_work_item",
        "get_gate_artifact",
        "get_attachment",
        "search",
        "list_repos",
        "list_workers",
        "list_threads",
        "forge_mr",
        "forge_pipelines",
        "forge_jobs",
        "forge_job_log",
        "forge_merged_mrs",
        "forge_labels",
        "compare_changes",
        "request_role",
        "get_role_request",
        "get_inbox",
        "get_ask",
        "wait_for_inbox",
    }
    assert mcp.ROLE_MODE_TOOLS <= ALL_TOOLS


#: `decline_ask` and `answer_question` always name their ask, so a role
#: session may always call them (`tests/test_mcp_asks.py` pins the replies).
@pytest.mark.parametrize(
    "tool", sorted(ALL_TOOLS - mcp.ROLE_MODE_TOOLS - {"decline_ask", "answer_question"})
)
def test_a_role_session_is_refused_every_other_tool(tool, monkeypatch):
    calls = _record_every_client_call(monkeypatch)
    monkeypatch.setattr(mcp, "_role", _role())
    with pytest.raises(ToolError, match="asked Kraft for a role"):
        asyncio.run(mcp.build().call_tool(tool, _args(tool)))
    assert calls == []


def test_without_a_role_nothing_is_refused(monkeypatch):
    calls = _record_every_client_call(monkeypatch)
    asyncio.run(mcp.build().call_tool("approve_gate", _args("approve_gate")))
    assert calls


@pytest.mark.parametrize("env", ["claude-session", "held-session", "none"])
def test_request_role_sends_the_sessions_id(monkeypatch, env):
    sent: list[dict] = []

    async def act(path, body=None, **kw):
        sent.append(body)
        return {
            "request_id": "rr_1",
            "status": "pending",
            "grant": None,
            "note": None,
            "identity": {"harness": "claude-code", "name": "r", "session": "s9"},
        }

    monkeypatch.setattr(client.transport, "_act", act)
    if env == "claude-session":
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "c1")
        monkeypatch.setenv("KRAFT_AGENT", "harness=claude-code; session=s9")
    elif env == "held-session":
        monkeypatch.setenv("KRAFT_AGENT", "harness=claude-code; session=s9")
    asyncio.run(
        mcp.build().call_tool("request_role", {"name": "r", "kind": "questions", "reason": "q"})
    )
    expect = {"claude-session": "c1", "held-session": "s9", "none": None}[env]
    assert sent[0].get("session") == expect
    assert ("session" in sent[0]) is (expect is not None)


def test_request_role_sets_the_identity_for_later_calls(monkeypatch):
    async def act(path, body=None, **kw):
        return {
            "request_id": "rr_1",
            "status": "pending",
            "grant": None,
            "note": None,
            "identity": {"harness": "claude-code", "name": "reviewer", "session": "s1"},
        }

    monkeypatch.setattr(client.transport, "_act", act)
    asyncio.run(
        mcp.build().call_tool(
            "request_role", {"name": "reviewer", "kind": "questions", "reason": "q"}
        )
    )
    assert os.environ["KRAFT_AGENT"] == identity.format(
        AgentIdentity("claude-code", "reviewer", "s1")
    )
    assert mcp._role["identity"]["name"] == "reviewer"


def _coord(scope, **cols):
    return {
        "id": "gr_c",
        "kind": "coordinator",
        "scope": scope,
        "work_item_id": None,
        "repo": None,
        "harness": "claude-code",
        "name": "r",
        "session": None,
    } | cols


ITEMS = {
    "w1": {"id": "w1", "parent_id": None, "repo": "/r"},
    "w2": {"id": "w2", "parent_id": "w1", "repo": "/r"},
    "w3": {"id": "w3", "parent_id": None, "repo": "/s"},
}
COORD = [
    ("all-any-item", _coord("all"), ("pause_work_item", {"work_item_id": "w3"}), True),
    (
        "item-same",
        _coord("item", work_item_id="w1"),
        ("pause_work_item", {"work_item_id": "w1"}),
        True,
    ),
    (
        "item-slice-child",
        _coord("item", work_item_id="w1"),
        ("pause_work_item", {"work_item_id": "w2"}),
        True,
    ),
    (
        "item-other",
        _coord("item", work_item_id="w1"),
        ("pause_work_item", {"work_item_id": "w3"}),
        False,
    ),
    ("repo-same", _coord("repo", repo="/r"), ("pause_work_item", {"work_item_id": "w1"}), True),
    ("repo-other", _coord("repo", repo="/r"), ("pause_work_item", {"work_item_id": "w3"}), False),
    (
        "create-under-repo",
        _coord("repo", repo="/r"),
        ("create_work_item", {"title": "t", "repo": "/r"}),
        True,
    ),
    (
        "create-under-item",
        _coord("item", work_item_id="w1"),
        ("create_work_item", {"title": "t", "repo": "/r"}),
        False,
    ),
    ("revoked-coordinator", _coord("all"), ("pause_work_item", {"work_item_id": "w1"}), False),
    (
        "session-grant-this-session",
        _coord("all", session="s1"),
        ("pause_work_item", {"work_item_id": "w1"}),
        True,
    ),
    (
        "session-grant-other-session",
        _coord("all", session="s2"),
        ("pause_work_item", {"work_item_id": "w1"}),
        False,
    ),
    (
        "gate-review-grant-lifts-nothing",
        _coord("all", kind="gate_review"),
        ("pause_work_item", {"work_item_id": "w1"}),
        False,
    ),
]


@pytest.mark.parametrize(
    ("grant", "call", "allowed"), [c[1:] for c in COORD], ids=[c[0] for c in COORD]
)
def test_a_coordinator_grant_lifts_role_mode_on_what_it_covers(
    monkeypatch, request, grant, call, allowed
):
    calls = _record_every_client_call(monkeypatch)
    revoked = request.node.callspec.id == "revoked-coordinator"

    async def grants(include_revoked=False):
        return {"grants": [] if revoked else [grant]}

    async def resolve(wid):
        return wid

    async def item(wid, *, full=False):
        return ITEMS[wid]

    monkeypatch.setattr(client, "list_grants", grants)
    monkeypatch.setattr(client, "resolve_work_item", resolve)
    monkeypatch.setattr(client, "get_work_item", item)
    monkeypatch.setattr(mcp, "_role", _role(grant))
    tool, args = call
    if allowed:
        asyncio.run(mcp.build().call_tool(tool, args))
        assert calls
    else:
        with pytest.raises(ToolError, match="asked Kraft for a role"):
            asyncio.run(mcp.build().call_tool(tool, args))
        assert calls == []


@pytest.mark.parametrize(
    ("grant", "taken"),
    [
        (_coord("all"), True),
        (_coord("all", session="s1"), True),
        (_coord("all", session="s2"), False),
        (_coord("all", name="boss"), False),
        (_coord("all", harness="codex"), False),
    ],
    ids=["own-agent-grant", "own-session-grant", "other-session", "other-name", "other-harness"],
)
def test_reading_a_role_request_takes_only_this_sessions_grant(monkeypatch, grant, taken):
    async def read(rid):
        return (
            {"id": rid, "kind": "coordinator", "status": "approved", "grant": grant}
            | {k: grant[k] for k in ("harness", "name")}
            | {"session": grant["session"] or "s9"}
        )

    monkeypatch.setattr(client, "get_role_request", read)
    monkeypatch.setattr(mcp, "_role", _role())
    monkeypatch.setenv("KRAFT_AGENT", "harness=claude-code; name=r; session=s1")
    asyncio.run(mcp.build().call_tool("get_role_request", {"request_id": "rr_x"}))
    assert (grant in mcp._role["grants"]) is taken
    assert os.environ["KRAFT_AGENT"] == "harness=claude-code; name=r; session=s1"
