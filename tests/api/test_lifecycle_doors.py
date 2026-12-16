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


@pytest.mark.parametrize(
    "state",
    [
        "no-record",
        "idle",
        "idle-without-a-supervisor",
        "closing",
        "closing-that-never-ends",
        "idle-then-closing-under-a-real-delivery",
        "live-turn",
    ],
)
def test_the_escalate_door_answers_by_the_open_agents_state(client, repo, monkeypatch, state):
    """No agent: today's launch. An idle agent: the message is delivered to it. One nothing
    holds: it is closed and a new one starts, in the same task. A closing one: the message is
    kept waiting and answered `closing`, then resubmitted once the close ends, or returned when
    it does not. One that starts closing between the door's look and the delivery's own (the
    real `deliver`, which declines it): the message is kept just the same, then resubmitted. One
    with a turn live: 409, as it always was."""
    from kraft import delivery, escalate, open_agents, store
    from kraft.api import deps
    from kraft.store import chat
    from kraft.store.agents import AgentRecord

    delivered, dispatched = [], []

    async def deliver(*_a, message_id, **_k):
        delivered.append(message_id)
        return delivery.Outcome(delivery.DELIVERED, status="done")

    async def dispatch(*_a, chat_message_id=None, **_k):
        dispatched.append(chat_message_id)
        return "done"

    class _Closer:
        async def close(self, rec):
            if state == "closing-that-never-ends":
                await asyncio.Event().wait()

    if state == "idle-then-closing-under-a-real-delivery":
        real_deliver = delivery.deliver

        async def closing_first(*a, **k):
            await db.write(lambda c: store.agents.mark_closing(c, wid))
            return await real_deliver(*a, **k)

        monkeypatch.setattr(delivery, "deliver", closing_first)
    elif state != "idle-without-a-supervisor":
        monkeypatch.setattr(delivery, "deliver", deliver)
    monkeypatch.setattr(escalate, "dispatch", dispatch)
    monkeypatch.setattr(deps, "STOPPED_EXIT_S", 0.3)
    client.portal.call(client.app.state.queue_task.cancel)
    wid = _in_state(client, repo, DOORS["states"]["stuck"])
    db = client.app.state.db

    async def arrange():
        if state == "no-record":
            return
        rec = AgentRecord(
            work_item_id=wid,
            thread=1,
            job_ref="j",
            launch_session_id="launch-1",
            launch_key={"qualified": "x"},
            policy_hash="h",
            harness="claude",
            current_turn_sid="esc1" if state == "live-turn" else None,
            closing_at="2026-01-01T00:00:00+00:00" if state.startswith("closing") else None,
        )
        if state == "live-turn":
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
        await db.write(lambda c: store.agents.create(c, rec))
        open_agents.install(_Closer())

    client.portal.call(arrange)
    try:
        r = client.post(f"/api/work-items/{wid}/escalate", json={"message": "help"})
        if state == "live-turn":
            assert r.status_code == 409, r.text
            assert (delivered, dispatched) == ([], [])
            return
        assert r.status_code == 200, r.text
        mid = r.json()["message_id"]
        assert r.json()["status"] == ("closing" if state.startswith("closing") else "escalating")

        async def settled():
            for _ in range(100):
                if (delivered or dispatched) and not deps.task_is_live(client.app, wid):
                    break
                if state == "closing-that-never-ends" and not db.read(
                    lambda c: chat.waiting(c, wid)
                ):
                    break
                await asyncio.sleep(0.05)
            return db.read(lambda c: chat.get(c, wid, mid))

        record = client.portal.call(settled)
    finally:
        open_agents.install(None)
    if state == "idle":
        assert (delivered, dispatched) == ([mid], [])
    elif state == "closing-that-never-ends":
        assert (delivered, dispatched) == ([], [])
        assert (record["state"], record["reason"]) == (
            chat.RETURNED,
            "Not sent: Couldn't stop the agent",
        )
    else:  # no agent, none held, or its close ended: the launch path starts it
        assert (delivered, dispatched) == ([], [mid])


@pytest.mark.parametrize("closes", [True, False], ids=["the-close-ends", "the-close-never-ends"])
def test_a_retry_a_turn_asked_for_runs_only_once_its_agent_is_closed(
    client, repo, monkeypatch, closes
):
    """A turn that asked to be retried left its agent closing: the retry runs after the close,
    never beside the agent, and not at all when the close does not finish."""
    from kraft import delivery, executor, open_agents, store
    from kraft.api import deps
    from kraft.store.agents import AgentRecord

    order: list[str] = []

    async def deliver(*_a, **_k):
        await db.write(lambda c: store.agents.mark_closing(c, wid))  # `end_turn`'s own write
        return delivery.Outcome(delivery.DELIVERED, status="done")

    async def resume(*_a, **_k):
        order.append("resume")
        return "needs_human"

    class _Closer:
        async def close(self, rec):
            if not closes:
                await asyncio.Event().wait()
            order.append("close")

    monkeypatch.setattr(delivery, "deliver", deliver)
    monkeypatch.setattr(executor, "resume_after_escalation", resume)
    monkeypatch.setattr(deps, "STOPPED_EXIT_S", 0.5)
    client.portal.call(client.app.state.queue_task.cancel)
    wid = _in_state(client, repo, DOORS["states"]["stuck"])
    db = client.app.state.db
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
        r = client.post(f"/api/work-items/{wid}/escalate", json={"message": "help"})
        assert r.status_code == 200, r.text

        async def settled():
            for _ in range(60):
                if not deps.task_is_live(client.app, wid):
                    break
                await asyncio.sleep(0.05)

        client.portal.call(settled)
    finally:
        open_agents.install(None)
    assert order == (["close", "resume"] if closes else [])


@pytest.mark.parametrize(
    ("why", "begins", "noted"),
    [("rules", True, True), ("no supervisor", True, False), ("rules", False, False)],
    ids=["the-rules-changed", "nothing-holds-the-agent", "the-new-turn-never-begins"],
)
def test_a_message_that_reopens_the_agent_under_changed_rules_says_so_in_the_chat(
    client, repo, monkeypatch, why, begins, noted
):
    """The divider is the event, written once the old agent is gone and the new one's turn has
    begun; an agent nothing held reopens with no word of rules, and a dispatch that refuses
    (it never calls `on_started`) leaves no divider for an agent that never came."""
    from kraft import delivery, escalate, events, open_agents, store
    from kraft.api import deps
    from kraft.store.agents import AgentRecord

    order: list[str] = []

    async def deliver(*_a, **_k):
        return delivery.Outcome(delivery.REOPEN, why)

    async def dispatch(*_a, on_started=None, **_k):
        order.append("dispatch")
        if begins and on_started is not None:
            await on_started()
        return "done" if begins else "refused"

    class _Closer:
        async def close(self, rec):
            order.append("close")

    monkeypatch.setattr(delivery, "deliver", deliver)
    monkeypatch.setattr(escalate, "dispatch", dispatch)
    monkeypatch.setattr(deps, "STOPPED_EXIT_S", 0.3)
    client.portal.call(client.app.state.queue_task.cancel)
    wid = _in_state(client, repo, DOORS["states"]["stuck"])
    db = client.app.state.db

    async def arrange():
        await db.write(
            lambda c: store.agents.create(
                c,
                AgentRecord(
                    work_item_id=wid,
                    thread=1,
                    job_ref="j",
                    launch_session_id="launch-1",
                    launch_key={"qualified": "x"},
                    policy_hash="h",
                    harness="claude",
                ),
            )
        )
        open_agents.install(_Closer())

    client.portal.call(arrange)
    try:
        r = client.post(f"/api/work-items/{wid}/escalate", json={"message": "help"})
        assert r.status_code == 200, r.text

        async def settled():
            for _ in range(100):
                if "dispatch" in order and not deps.task_is_live(client.app, wid):
                    break
                await asyncio.sleep(0.05)
            return [e for e in db.read(lambda c: events.read_after(c, 0, wid))]

        timeline = client.portal.call(settled)
    finally:
        open_agents.install(None)
    reopened = [e["payload"] for e in timeline if e["type"] == "open_agent_reopened"]
    assert (order, reopened) == (["close", "dispatch"], [{"why": "rules"}] if noted else [])


def test_the_detail_tells_the_page_how_long_a_close_may_take(client, repo):
    """A closing agent's chat carries the door's own wait, which the page counts `closing_since`
    against; an item with no open agent carries none."""
    from kraft import store
    from kraft.api import deps
    from kraft.store.agents import AgentRecord

    wid = _in_state(client, repo, DOORS["states"]["stuck"])
    before = client.get(f"/api/work-items/{wid}").json()["chat"]

    async def arrange():
        await client.app.state.db.write(
            lambda c: store.agents.create(
                c,
                AgentRecord(
                    work_item_id=wid,
                    thread=1,
                    job_ref="j",
                    launch_session_id="launch-1",
                    launch_key={"qualified": "x"},
                    policy_hash="h",
                    harness="claude",
                    closing_at="2026-12-16T12:20:00+00:00",
                ),
            )
        )

    client.portal.call(arrange)
    chat = client.get(f"/api/work-items/{wid}").json()["chat"]

    assert (before["closing_wait_s"], chat["state"], chat["closing_wait_s"]) == (
        None,
        "closing",
        deps.STOPPED_EXIT_S,
    )
