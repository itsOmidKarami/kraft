"""Every lifecycle door against every item state: the server's half of
`lifecycle_doors.json`."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from support.api import _cancel_task, _in_state, _spawn_never_returning
from support.api_spend import undo_spend
from support.sessions import _adopted

DOORS = json.loads((Path(__file__).parent / "lifecycle_doors.json").read_text())


@pytest.mark.parametrize("door", sorted(DOORS["doors"]))
def test_a_door_takes_only_the_states_this_table_lists(client, repo, monkeypatch, door):
    """The server's half of `lifecycle_doors.json`, which the web interface's
    surfaces are checked against too (`frontend/src/ng/item/status.test.ts`):
    a door either takes a state or answers 409, and a 409 writes nothing. A
    live walk (a gate's auto-review, a walk still unwinding) is refused by
    every door that would start one (Kraft-s7c04.20: `/escalate` into a
    worktree a review agent was still writing to). Nothing taken runs here:
    `spawn` closes what it is handed, and the forge is a fake with red CI.

    One server per door, each state tried on a fresh item in turn (a server
    per state was four fifths of this grid's time). Every state that fails is
    named, not only the first."""
    from kraft import ids
    from kraft.api import deps
    from kraft.api.routes import lifecycle

    # Its 10 s tick would start a `queued` row between the test's reads.
    client.portal.call(client.app.state.queue_task.cancel)
    monkeypatch.setattr(lifecycle.forge_mod.run, "backend_for", lambda *_: "fake")
    job = lifecycle.forge_mod.FailedJob("e2e", "failed", "script_failure")
    red = {
        "ci_states": ["failed"],
        "ci_failed_jobs": [(job,)],
        # The pipeline a `pipeline` state's `ci.pipeline` wait names, red too.
        "pipeline_statuses": {
            "7": [lifecycle.forge_mod.CIStatus(state="failed", url="p7", failed_jobs=(job,))]
        },
    }
    monkeypatch.setattr(
        lifecycle.forge_mod.run, "resolve", lambda _b: lifecycle.forge_mod.FakeForge(**red)
    )
    monkeypatch.setattr(lifecycle, "_terminate", lambda pid, **_: None)
    # An `exiting` state's stopped session never finishes: each door gives up on it at once.
    monkeypatch.setattr(deps, "STOPPED_EXIT_S", 0.01)
    spec, wrong = DOORS["doors"][door], []
    for state, row in DOORS["states"].items():
        wid = _in_state(client, repo, row)
        if row.get("walk"):
            client.portal.call(_spawn_never_returning, client.app, wid)
        if row.get("exiting"):
            client.portal.call(_adopted, client.app, wid)
        try:
            # Only the door's own call runs with spawn closed: the walk above
            # registers its task through the real one.
            with monkeypatch.context() as spawn_closed:
                spawn_closed.setattr(deps, "spawn", lambda app, w, coro: deps.discard(coro))
                before = client.get(f"/api/work-items/{wid}/events").json()
                r = client.post(f"/api/work-items/{wid}/{spec['path']}", json=spec["body"])
            if state in spec["takes"]:
                assert r.status_code == 200, r.text
            else:
                assert r.status_code == 409, r.text
                assert client.get(f"/api/work-items/{wid}").json()["status"] == row["status"]
                assert client.get(f"/api/work-items/{wid}/events").json() == before
        except AssertionError as e:
            wrong.append(f"{state}: {e}")
        finally:
            if row.get("walk"):
                client.portal.call(_cancel_task, client.app, wid)
            if row.get("exiting"):
                client.portal.call(_cancel_task, client.app, ids.qualified(wid, "x1"))
            undo_spend(client)
    assert not wrong, f"{door} takes the wrong states:\n" + "\n".join(wrong)


@pytest.mark.parametrize("turn", ["idle", "mid-turn"])
@pytest.mark.parametrize(
    ("door", "state", "stops_a_turn"),
    [
        ("retry", "failed", True),
        ("approve", "gate", True),
        ("reject", "gate", True),
        ("skip", "paused", False),
        ("resume", "paused", False),
        ("cancel", "paused", True),
        ("complete", "paused", True),
        ("abandon", "paused", True),
        ("takeover", "paused_agent", False),
    ],
)
def test_a_door_closes_an_idle_open_agent_and_stops_or_refuses_a_working_one(
    client, repo, monkeypatch, door, state, stops_a_turn, turn
):
    """The item-actions table for an open agent: idle, every door that acts in the worktree
    closes it first and goes on; mid-turn, the doors that stop work stop the turn and the
    agent follows (its turn's pid is the shared driver, not the sandbox), and resume, skip and
    takeover refuse with the agent untouched."""
    from kraft import open_agents, store
    from kraft.api import deps
    from kraft.api.routes import lifecycle
    from kraft.store.agents import AgentRecord

    closed: list[str] = []

    class _Closer:
        async def close(self, rec):
            closed.append(rec.work_item_id)

    client.portal.call(client.app.state.queue_task.cancel)
    monkeypatch.setattr(lifecycle, "_terminate", lambda pid, **_: None)
    spec = DOORS["doors"][door]
    wid = _in_state(client, repo, DOORS["states"][state])
    db = client.app.state.db

    async def arrange():
        rec = AgentRecord(
            work_item_id=wid,
            thread=1,
            job_ref="j",
            launch_session_id="launch-1",
            launch_key={"qualified": "x"},
            policy_hash="h",
            harness="claude",
            current_turn_sid="esc1" if turn == "mid-turn" else None,
        )
        if turn == "mid-turn":
            await db.write(
                lambda c: store.create_session(
                    c,
                    id="esc1",
                    work_item_id=wid,
                    node_id=DOORS["states"][state]["node"] or "implementation",
                    hook_point="escalation",
                    log_path="/l",
                    result_path="/r",
                )
            )
        await db.write(lambda c: store.agents.create(c, rec))
        open_agents.install(_Closer())

    client.portal.call(arrange)
    try:
        with monkeypatch.context() as spawn_closed:
            spawn_closed.setattr(deps, "spawn", lambda app, w, coro: deps.discard(coro))
            r = client.post(f"/api/work-items/{wid}/{spec['path']}", json=spec["body"])
        client.portal.call(asyncio.sleep, 0.05)  # a begin_close task finishes

        async def read():
            return db.read(lambda c: store.agents.get(c, wid))

        left = client.portal.call(read)
    finally:
        open_agents.install(None)
    if turn == "mid-turn" and not stops_a_turn:
        assert r.status_code == 409, r.text
        assert closed == [] and left is not None
    else:
        assert r.status_code == 200, r.text
        assert closed == [wid] and left is None


@pytest.mark.parametrize(
    ("door", "state", "body", "answer", "claim"),
    [
        ("resume", "paused", {"steers": {"no/such/path": "x"}}, 422, ""),
        ("resume", "paused_walk_live", {}, 409, ""),
        ("resume", "paused", {}, 200, "full-board"),
        ("resume", "paused", {}, 409, "one-off-pending"),
        ("skip", "paused", {"path": "no/such/path"}, 422, ""),
        ("skip", "paused", {"path": "spec_approval"}, 409, ""),
        ("retry", "failed", {}, 200, "full-board"),
    ],
    ids=[
        "resume-bad-steer",
        "resume-walk-live",
        "resume-queued",
        "resume-one-off-unapproved",
        "skip-bad-path",
        "skip-other-node",
        "retry-queued",
    ],
)
def test_a_refused_door_leaves_an_idle_open_agent_open(
    client, repo, monkeypatch, door, state, body, answer, claim
):
    """No refusal after a close: a door closes the agent only once nothing cheap can refuse it,
    and a request that only queues (a full board) starts nothing yet. Either way the person's
    agent is left where it was, closer never called."""
    from kraft import open_agents, store
    from kraft.api import deps
    from kraft.store.agents import AgentRecord

    closed: list[str] = []

    class _Closer:
        async def close(self, rec):
            closed.append(rec.work_item_id)

    client.portal.call(client.app.state.queue_task.cancel)
    row = DOORS["states"][state]
    wid = _in_state(client, repo, row)
    if row.get("walk"):
        client.portal.call(_spawn_never_returning, client.app, wid)
    if claim == "full-board":
        monkeypatch.setattr(store, "active_count", lambda c: 99)
    db = client.app.state.db
    if claim == "one-off-pending":
        # a one-off chain nobody approved: the claim refuses it, so nothing may close first
        client.portal.call(
            db.write,
            lambda c: c.execute("UPDATE work_items SET one_off_pending = 1 WHERE id = ?", (wid,)),
        )
    rec = AgentRecord(
        work_item_id=wid,
        thread=1,
        job_ref="j",
        launch_session_id="launch-1",
        launch_key={"qualified": "x"},
        policy_hash="h",
        harness="claude",
    )

    async def arrange():
        await db.write(lambda c: store.agents.create(c, rec))
        open_agents.install(_Closer())

    client.portal.call(arrange)
    try:
        with monkeypatch.context() as spawn_closed:
            spawn_closed.setattr(deps, "spawn", lambda app, w, coro: deps.discard(coro))
            r = client.post(f"/api/work-items/{wid}/{DOORS['doors'][door]['path']}", json=body)
        client.portal.call(asyncio.sleep, 0.05)

        async def read():
            return db.read(lambda c: store.agents.get(c, wid))

        left = client.portal.call(read)
    finally:
        open_agents.install(None)
        if row.get("walk"):
            client.portal.call(_cancel_task, client.app, wid)
    assert r.status_code == answer, r.text
    assert closed == [] and left is not None and not left.closing


def test_a_pause_mid_turn_starts_closing_the_open_agent(client, repo, monkeypatch):
    """A stopper signals the turn, whose pid is the shared driver, and starts the close itself:
    nothing else on a pause closes the agent, so without it the sandbox stays up."""
    from kraft import open_agents, store
    from kraft.api.routes import lifecycle
    from kraft.store.agents import AgentRecord

    closed: list[str] = []

    class _Closer:
        async def close(self, rec):
            closed.append(rec.work_item_id)

    client.portal.call(client.app.state.queue_task.cancel)
    monkeypatch.setattr(lifecycle, "_terminate", lambda pid, **_: None)
    wid = _in_state(client, repo, DOORS["states"]["running"])
    db = client.app.state.db

    async def arrange():
        await db.write(
            lambda c: store.create_session(
                c,
                id="esc1",
                work_item_id=wid,
                node_id="implementation",
                hook_point="escalation",
                log_path="/l",
                result_path="/r",
            )
        )
        await db.write(lambda c: store.session_running(c, "esc1", 4242, 0.0, work_item_id=wid))
        rec = AgentRecord(
            work_item_id=wid,
            thread=1,
            job_ref="j",
            launch_session_id="launch-1",
            launch_key={"qualified": "x"},
            policy_hash="h",
            harness="claude",
            current_turn_sid="esc1",
        )
        await db.write(lambda c: store.agents.create(c, rec))
        open_agents.install(_Closer())

    client.portal.call(arrange)
    try:
        r = client.post(f"/api/work-items/{wid}/pause", json={})
        client.portal.call(asyncio.sleep, 0.2)  # the close task finishes

        async def read():
            return db.read(lambda c: store.agents.get(c, wid))

        left = client.portal.call(read)
    finally:
        open_agents.install(None)
    assert r.status_code == 200, r.text
    assert closed == [wid] and left is None
