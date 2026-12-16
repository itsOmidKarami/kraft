"""Doors record who called them (`deps.caller`): `by`, and the agent a call
names with `X-Kraft-Agent`."""

from __future__ import annotations

import pytest
from support.api import _await_gate, _paused, _post_default

AGENT = {"X-Kraft-Agent": "harness=claude-code"}
CC = {"harness": "claude-code", "name": None, "session": None}
WORKER = {"X-Kraft-Session-Id": "w-other/abc123", **AGENT}


def _newest(client, wid, event) -> dict:
    evts = [e for e in client.get(f"/api/work-items/{wid}/events").json() if e["type"] == event]
    assert evts, event
    return evts[-1]["payload"]


@pytest.mark.parametrize("verb", ["approve", "reject"])
@pytest.mark.parametrize(
    ("headers", "by", "agent"),
    [(AGENT, "assistant", CC), (WORKER, "agent", None), ({}, "human", None)],
    ids=["agent-header", "worker-with-agent-header", "bare"],
)
def test_a_gate_decision_records_the_callers_agent(client, repo, verb, headers, by, agent):
    wid = _post_default(client, repo)
    _await_gate(client, wid, "spec_approval")
    r = client.post(
        f"/api/work-items/{wid}/gates/spec_approval/{verb}",
        json={"note": "not specific enough"} if verb == "reject" else None,
        headers=headers,
    )
    assert r.status_code == 200, r.text
    payload = _newest(client, wid, {"approve": "gate_approved", "reject": "gate_rejected"}[verb])
    assert payload["by"] == by
    assert payload.get("agent") == agent


@pytest.mark.parametrize(
    ("headers", "by", "agent"),
    [(AGENT, "assistant", CC), (WORKER, "agent", None), ({}, "human", None)],
    ids=["agent-header", "worker", "bare"],
)
def test_a_resume_records_its_caller(client, repo, headers, by, agent):
    wid = _paused(client, repo)
    r = client.post(f"/api/work-items/{wid}/resume", json={}, headers=headers)
    assert r.status_code == 200, r.text
    payload = _newest(client, wid, "work_item_resumed")
    assert payload["by"] == by
    assert payload.get("agent") == agent
    assert "ask_id" not in payload
