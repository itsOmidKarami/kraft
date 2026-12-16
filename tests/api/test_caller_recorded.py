"""Doors record who called them (`deps.caller`): `by`, and the agent a call
names with `X-Kraft-Agent`."""

from __future__ import annotations

import pytest
from support.api import _await_gate, _held_at, _paused, _post_default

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


def _at_gate(client, repo, monkeypatch) -> str:
    wid = _post_default(client, repo)
    _await_gate(client, wid, "spec_approval")
    return wid


def _create(client, repo, monkeypatch) -> str:
    r = client.post("/api/work-items", json={"title": "t", "repo": str(repo)}, headers=AGENT)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _duplicate(client, repo, monkeypatch) -> str:
    r = client.post(f"/api/work-items/{_paused(client, repo)}/duplicate", headers=AGENT)
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


def _pause(client, repo, monkeypatch) -> str:
    wid = _held_at(client, repo, "spec", monkeypatch)
    assert client.post(f"/api/work-items/{wid}/pause", headers=AGENT).status_code == 200
    return wid


def _skip(client, repo, monkeypatch) -> str:
    wid = _at_gate(client, repo, monkeypatch)
    r = client.post(f"/api/work-items/{wid}/skip", json={}, headers=AGENT)
    assert r.status_code == 200, r.text
    return wid


def _end(action):
    def door(client, repo, monkeypatch) -> str:
        wid = _paused(client, repo)
        r = client.post(f"/api/work-items/{wid}/{action}", json={"reason": "done"}, headers=AGENT)
        assert r.status_code == 200, r.text
        return wid

    return door


def _submit_review(client, repo, monkeypatch) -> str:
    wid = _at_gate(client, repo, monkeypatch)
    r = client.post(f"/api/work-items/{wid}/review", json={"outcome": "comment"}, headers=AGENT)
    assert r.status_code == 200, r.text
    return wid


def _resolve_thread(client, repo, monkeypatch) -> str:
    wid = _at_gate(client, repo, monkeypatch)
    tid = client.post(f"/api/work-items/{wid}/threads", json={"body": "why?"}).json()["id"]
    assert (
        client.post(f"/api/work-items/{wid}/review", json={"outcome": "comment"}).status_code == 200
    )
    r = client.post(f"/api/threads/{tid}/resolve", headers=AGENT)
    assert r.status_code == 200, r.text
    return wid


#: id -> (what the door does with the agent's headers, the event it records).
DOORS = {
    "create": (_create, "work_item_created"),
    "duplicate": (_duplicate, "work_item_created"),
    "pause": (_pause, "pause_requested"),
    "skip": (_skip, "node_skipped"),
    "cancel": (_end("cancel"), "work_item_cancelled"),
    "complete": (_end("complete"), "work_item_manually_completed"),
    "submit-review": (_submit_review, "review_submitted"),
    "resolve-thread": (_resolve_thread, "thread_updated"),
}


@pytest.mark.parametrize("door", DOORS, ids=list(DOORS))
def test_a_door_records_the_callers_agent(client, repo, monkeypatch, door):
    act, event = DOORS[door]
    payload = _newest(client, act(client, repo, monkeypatch), event)
    assert payload["agent"] == CC
    if event == "work_item_created":
        assert payload["filed_by"] == "assistant"


def test_a_person_files_with_no_agent(client, repo):
    payload = _newest(client, _paused(client, repo), "work_item_created")
    assert payload["filed_by"] == "human"
    assert "agent" not in payload
