"""The ask tools an agent calls through Kraft's MCP server, and role mode
letting through only the replies to its own asks."""

from __future__ import annotations

import asyncio

import pytest

from kraft import client, mcp


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.setattr(mcp, "_role", None)
    monkeypatch.delenv("KRAFT_AGENT", raising=False)


def _call(tool, args):
    return asyncio.run(mcp.build().call_tool(tool, args))


@pytest.mark.parametrize(
    ("tool", "args", "called"),
    [
        pytest.param("get_inbox", {}, ("inbox", ()), id="get-inbox"),
        pytest.param("wait_for_inbox", {"timeout_s": 90}, ("inbox", (25,)), id="wait-capped-at-25"),
        pytest.param("get_ask", {"ask_id": "ask_1"}, ("get_ask", ("ask_1",)), id="get-ask"),
        pytest.param(
            "decline_ask",
            {"ask_id": "ask_1", "note": "n"},
            ("decline_ask", ("ask_1", "n")),
            id="decline",
        ),
        pytest.param(
            "answer_question",
            {"ask_id": "ask_1", "answer": "use postgres"},
            ("answer_question", ("ask_1", "use postgres")),
            id="answer",
        ),
    ],
)
def test_the_ask_tools_call_the_client(monkeypatch, tool, args, called):
    calls = []

    async def record(*a, _n=called[0], **k):
        calls.append((_n, a))
        return {}

    monkeypatch.setattr(client, called[0], record)
    _call(tool, args)
    assert calls == [called]


def test_an_ask_verdict_finds_its_item_and_gate_from_the_ask(monkeypatch):
    """No cwd item and no inbox read: the ask names both, and reading the
    inbox would mark an unread role decision read."""
    sent = []

    async def get(path, **params):
        sent.append(("get", path))
        return {"ask_id": "ask_1", "work_item": "wi", "gate": "plan_approval"}

    async def act(path, body=None, **kw):
        sent.append(("act", path, body))
        return {"id": "wi"}

    async def no_cwd(*a, **k):
        raise AssertionError("read the cwd")

    monkeypatch.setattr(client.transport, "_get", get)
    monkeypatch.setattr(client.transport, "_act", act)
    monkeypatch.setattr(client.context, "resolve_work_item", no_cwd)
    asyncio.run(client.approve_gate(ask_id="ask_1"))
    assert sent == [
        ("get", "/agents/asks/ask_1"),
        ("act", "/work-items/wi/gates/plan_approval/approve", {"ask_id": "ask_1"}),
    ]


def _role():
    return {
        "identity": {"harness": "claude-code", "name": "r", "session": "s1"},
        "kind": "gate_review",
        "grants": [],
    }


@pytest.mark.parametrize(
    ("tool", "args", "allowed"),
    [
        pytest.param("approve_gate", {"ask_id": "ask_1"}, True, id="approve-with-ask"),
        pytest.param("approve_gate", {}, False, id="approve-without-ask"),
        pytest.param("reject_gate", {"note": "n", "ask_id": "ask_1"}, True, id="reject-with-ask"),
        pytest.param("reject_gate", {"note": "n"}, False, id="reject-without-ask"),
        pytest.param("decline_ask", {"ask_id": "ask_1"}, True, id="decline"),
        pytest.param(
            "answer_question", {"ask_id": "ask_1", "answer": "a"}, True, id="answer-with-ask"
        ),
        pytest.param("answer_question", {"answer": "a"}, False, id="answer-without-ask"),
        pytest.param("resume_work_item", {"steer": "a"}, False, id="resume-refused"),
        pytest.param("get_inbox", {}, True, id="get-inbox-reads"),
        pytest.param("get_ask", {"ask_id": "ask_1"}, True, id="get-ask-reads"),
        pytest.param("wait_for_inbox", {"timeout_s": 1}, True, id="wait-reads"),
        pytest.param("pause_work_item", {}, False, id="other-write"),
    ],
)
def test_role_mode_lets_only_ask_replies_write(monkeypatch, tool, args, allowed):
    monkeypatch.setattr(mcp, "_role", _role())
    assert (asyncio.run(mcp._role_refusal(tool, args)) is None) is allowed
