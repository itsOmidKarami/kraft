"""A review of an item that runs in its repo's own checkout: what it reads is
the item's branch, never the checkout's HEAD, which may be the person's."""

from __future__ import annotations

import json
from pathlib import Path

from support.api import _in_state

# Shared, not copied: a thread filed with the review page's defaults.
from support.api_review import _new_thread
from support.harness import commit_all, git, write

DOORS = json.loads((Path(__file__).parent / "lifecycle_doors.json").read_text())


def test_an_in_place_item_anchors_and_reviews_at_its_branch_tip(client, repo, monkeypatch):
    """The checkout is on main, one commit behind the item's branch: a thread
    filed with no anchor, and the review's head, are the branch's tip."""

    async def reply(*a, **kw):
        return "done"

    monkeypatch.setattr("kraft.review_reply.run", reply)
    wid = _in_state(client, repo, DOORS["states"]["gate"], in_place=True)
    git(repo, "checkout", "-q", client.get(f"/api/work-items/{wid}").json()["branch"])
    write(repo, "a.py", "one\ntwo\nthree\nfour\n")
    tip = commit_all(repo, "the item's work")
    git(repo, "checkout", "-q", "main")

    anchor = _new_thread(client, wid, label="question").json()["anchor_sha"]
    r = client.post(
        f"/api/work-items/{wid}/gates/spec_approval/review", json={"outcome": "comment"}
    )

    assert r.status_code == 200, r.text
    assert (anchor, client.get(f"/api/work-items/{wid}").json()["last_review_sha"]) == (tip, tip)


def test_the_reply_agent_closes_an_idle_chat_agent_first(client, repo, monkeypatch):
    """The reply agent runs in the item's worktree, where an idle chat agent
    holds no task slot to keep it out: it closes that agent before it starts."""
    import time

    calls: list[str] = []

    async def close(st, wid, *, idle_only):
        assert idle_only
        calls.append("close")

    async def reply(*a, **kw):
        calls.append("reply")
        return "done"

    monkeypatch.setattr("kraft.api.deps.close_open_agent", close)
    monkeypatch.setattr("kraft.review_reply.run", reply)
    wid = _in_state(client, repo, DOORS["states"]["gate"], in_place=True)
    git(repo, "checkout", "-q", client.get(f"/api/work-items/{wid}").json()["branch"])
    write(repo, "a.py", "one\n")
    commit_all(repo, "the item's work")
    git(repo, "checkout", "-q", "main")
    _new_thread(client, wid, label="question")

    r = client.post(
        f"/api/work-items/{wid}/gates/spec_approval/review", json={"outcome": "comment"}
    )

    assert r.status_code == 200, r.text
    deadline = time.monotonic() + 10
    while len(calls) < 2 and time.monotonic() < deadline:
        time.sleep(0.05)
    assert calls == ["close", "reply"]


def test_a_reply_whose_chat_agent_will_not_close_answers_409_and_starts_no_agent(
    client, repo, monkeypatch
):
    """The close is made in the request, so its timeout is the person's 409, not an unhandled
    error in a task nobody awaits."""
    from kraft import open_agents

    async def close(*a, **kw):
        raise open_agents.AgentCloseTimeout("Couldn't stop the agent")

    async def reply(*a, **kw):
        raise AssertionError("the reply agent must not start")

    monkeypatch.setattr("kraft.open_agents.close", close)
    monkeypatch.setattr("kraft.review_reply.run", reply)
    wid = _in_state(client, repo, DOORS["states"]["gate"], in_place=True)
    git(repo, "checkout", "-q", client.get(f"/api/work-items/{wid}").json()["branch"])
    write(repo, "a.py", "one\n")
    commit_all(repo, "the item's work")
    git(repo, "checkout", "-q", "main")
    _new_thread(client, wid, label="question")

    r = client.post(
        f"/api/work-items/{wid}/gates/spec_approval/review", json={"outcome": "comment"}
    )

    assert r.status_code == 409 and "Couldn't stop the agent" in r.text
