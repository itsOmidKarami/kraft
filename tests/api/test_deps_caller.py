"""`deps.caller`: who is calling, read from the caller headers in one place."""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from support.api import _await_gate, _paused, _post_default

from kraft import start_queue
from kraft.api import deps
from kraft.api.deps import Caller
from kraft.identity import AgentIdentity

CC = AgentIdentity("claude-code")


@pytest.mark.parametrize(
    ("headers", "want"),
    [
        ({"x-kraft-session-id": "w/s"}, Caller("agent", None, "w/s")),
        (
            {"x-kraft-session-id": "w/s", "x-kraft-agent": "harness=claude-code"},
            Caller("agent", None, "w/s"),
        ),
        (
            {"x-kraft-session-id": "w/s", "x-kraft-agent": "harness=Bad Value"},
            Caller("agent", None, "w/s"),
        ),
        ({"x-kraft-agent": "harness=claude-code"}, Caller("assistant", CC, None)),
        (
            {"x-kraft-agent": "harness=claude-code", "x-kraft-client": "cli"},
            Caller("assistant", CC, None),
        ),
        ({"x-kraft-client": "mcp"}, Caller("assistant", None, None)),
        ({"x-kraft-client": "agent-shell"}, Caller("assistant", None, None)),
        ({"x-kraft-client": "cli"}, Caller("human", None, None)),
        ({}, Caller("human", None, None)),
    ],
    ids=[
        "worker",
        "worker-with-agent",
        "worker-with-malformed-agent",
        "agent-header",
        "agent-header-outranks-client",
        "mcp",
        "agent-shell",
        "cli",
        "bare",
    ],
)
def test_the_caller_is_read_from_its_headers(headers, want):
    assert deps.caller(start_queue._request(None, headers)) == want


def test_a_malformed_agent_header_is_refused():
    with pytest.raises(HTTPException) as caught:
        deps.caller(start_queue._request(None, {"x-kraft-agent": "name=x"}))
    assert caught.value.status_code == 400
    assert "X-Kraft-Agent" in caught.value.detail


def test_a_queued_start_keeps_the_callers_agent():
    saved = deps.caller_headers(
        start_queue._request(None, {"x-kraft-agent": "harness=claude-code"})
    )
    assert deps.caller(start_queue._request(None, saved)).agent == CC
    with pytest.raises(HTTPException):  # refused at the door, never saved
        deps.caller_headers(start_queue._request(None, {"x-kraft-agent": "harness="}))


def test_agent_payload_is_the_recorded_shape():
    assert Caller("assistant", CC, None).agent_payload() == {
        "harness": "claude-code",
        "name": None,
        "session": None,
    }
    assert Caller("human", None, None).agent_payload() is None


def _approve_door(client, repo):
    wid = _post_default(client, repo)
    _await_gate(client, wid, "spec_approval")
    return wid, f"/api/work-items/{wid}/gates/spec_approval/approve"


def _resume_door(client, repo):
    wid = _paused(client, repo)
    return wid, f"/api/work-items/{wid}/resume"


def _thread_door(client, repo):
    """A door that reads no caller: only `check_caller` refuses it."""
    wid, _ = _approve_door(client, repo)
    return wid, f"/api/work-items/{wid}/threads"


@pytest.mark.parametrize(
    "door", [_approve_door, _resume_door, _thread_door], ids=["approve", "resume", "new-thread"]
)
def test_a_malformed_agent_header_is_refused_before_the_door_acts(client, repo, door):
    wid, url = door(client, repo)
    threads = client.get(f"/api/work-items/{wid}/threads").json()
    before = client.get(f"/api/work-items/{wid}").json()
    events = len(client.get(f"/api/work-items/{wid}/events").json())
    r = client.post(url, json={"body": "looks wrong"}, headers={"X-Kraft-Agent": "name=x"})
    assert r.status_code == 400, r.text
    assert "X-Kraft-Agent" in r.json()["detail"]
    after = client.get(f"/api/work-items/{wid}").json()
    assert (after["status"], after["pending_gate"]) == (before["status"], before["pending_gate"])
    assert len(client.get(f"/api/work-items/{wid}/events").json()) == events
    assert client.get(f"/api/work-items/{wid}/threads").json() == threads
