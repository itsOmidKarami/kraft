"""POST /work-items/{wid}/escalate (spec:
docs/superpowers/specs/2026-09-10-escalate-to-kraft-agent-design.md).
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import sqlite3
import time
from pathlib import Path

import pytest
from support.api import (
    WALK_TIMEOUT,
    _budget_stopped_item,
    _force_node,
    _poll_events,
    _post_default,
    _set_status,
    _wait_for_status,
)
from support.api_spend import _spend_to


def _post(client, repo, title="fine so far", **body):
    return client.post(
        "/api/work-items",
        json={
            "autostart": True,
            "repo": str(repo),
            "title": title,
            "chain_template": "quick-task",
            **body,
        },
    ).json()["id"]


def _needs_human_item(client, repo, title="KRAFT_FAIL once"):
    """A real item driven to `needs_human` by the fake agent's own KRAFT_FAIL
    marker -- same recipe as
    test_retry_open_log.py::test_retry_restarts_a_stopped_node_that_has_no_fix_loop.
    """
    # Kraft-lpdd: this file drives the manual escalate/stop-escalate routes by
    # hand -- the unrelated auto-escalate trigger would otherwise race it onto
    # the same needs_human stop.
    wid = _post(
        client, repo, title, node_overrides={"implementation": {"auto_escalate_stuck": False}}
    )
    _wait_for_status(client, wid, "needs_human", timeout=WALK_TIMEOUT)
    return wid


def _sql(sql, *args):
    """Direct SQL on the client's own database -- driving a real item to a
    state through the full machinery needs more than these route checks are
    worth exercising for."""
    conn = sqlite3.connect(Path(os.environ["KRAFT_RUN_DIR"]) / "orchestrator.db")
    try:
        rows = conn.execute(sql, args).fetchall()
        conn.commit()
        return rows
    finally:
        conn.close()


def _seed_running_escalation(client, wid, session_id="running-turn", *, pid=None):
    """A `pending` escalation session on the item's current node, inserted
    directly -- the dispatch machinery itself is exercised elsewhere; these
    tests only need the guard every door onto the same worktree has to check."""
    node_id = client.get(f"/api/work-items/{wid}").json()["current_node_id"]
    _sql(
        "INSERT INTO worker_sessions "
        "(id, work_item_id, node_id, hook_point, pid, log_path, result_path, status, created_at) "
        "VALUES (?, ?, ?, 'escalation', ?, 'l', 'r', 'pending', 'now')",
        session_id,
        wid,
        node_id,
        pid,
    )


def _session_status(session_id="running-turn"):
    return _sql("SELECT status FROM worker_sessions WHERE id = ?", session_id)[0][0]


def _settled(client, repo, post=_post):
    """A fresh item whose walk has finished, so the route's own `task_is_live`
    409 (Kraft-s7c04.20) is out of the way and only its status check decides.
    The walk has to be gone from the task registry, not just off `active`:
    that can land a beat before the task is popped."""
    import kraft.api as api
    from kraft.api import deps

    wid = post(client, repo)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and deps.task_is_live(api.app, wid):
        time.sleep(0.05)
    assert not deps.task_is_live(api.app, wid), "work item's walk never settled"
    return wid


def _escalate(client, wid, message="help", **body):
    return client.post(f"/api/work-items/{wid}/escalate", json={"message": message, **body})


def test_escalate_refuses_an_item_that_is_not_needs_human(client, repo):
    wid = _settled(client, repo)
    assert client.get(f"/api/work-items/{wid}").json()["status"] == "completed"
    r = _escalate(client, wid)
    # The ended-item guard, ahead of the status check that would 409 it too.
    assert r.status_code == 409
    assert r.json()["detail"] == "work item is completed; its chain does not run again"


def test_escalate_succeeds_from_paused(client, repo):
    """Kraft-k5ol: `escalate_work_item` used to refuse anything but
    `needs_human` -- the paused-state Escalate button had to be removed
    rather than shipped against a 409. Widened to accept `paused` too."""
    wid = _settled(client, repo)
    _set_status(wid, "paused")
    r = _escalate(client, wid)
    assert r.status_code == 200
    assert r.json()["status"] == "escalating"


def test_escalate_still_409s_from_a_never_started_paused_item(client, repo):
    """A `paused` item with no `current_node_id` (the `autostart: false`
    default `client.create_work_item` uses -- "it lands paused: an agent
    files work, a human starts it") has no node/context to escalate about.
    Widening the status check to admit `paused` (Kraft-k5ol) must not also
    admit this -- there is nothing yet for an agent to be escalated onto."""
    wid = _post(client, repo, "not started", autostart=False)
    item = client.get(f"/api/work-items/{wid}").json()
    assert item["status"] == "paused"
    assert item["current_node_id"] is None
    assert _escalate(client, wid).status_code == 409


def test_escalate_still_409s_from_active(client, repo):
    """Pins the widening at exactly `{needs_human, paused}` -- an `active`
    item must still 409, not silently start accepting escalation from
    anywhere."""
    wid = _settled(client, repo)
    _set_status(wid, "active")
    assert _escalate(client, wid).status_code == 409


@pytest.mark.parametrize(
    ("scope", "named", "raised"),
    [
        ("work_item", "kraft item raise-budget {wid}", False),
        ("daily", "budget.daily_usd", False),
        ("work_item", None, True),
    ],
    ids=["own-cap", "daily-cap", "own-cap-raised-since"],
)
def test_escalate_runs_the_pre_turn_check_on_a_budget_stop(
    client, repo, monkeypatch, scope, named, raised
):
    """The escalation's agent spends against the same caps, so the door runs the
    pre-turn check: while the cap still binds it refuses, naming how to raise
    it (raise-budget takes the item's own, not the daily one), and keeps the
    message as refused with the cap it hit. A cap raised since passes."""
    breach = {"scope": scope, "spent_usd": 1.0, "cap_usd": 1.0}
    wid = _budget_stopped_item(client, repo, breach)
    undo = _spend_to(client, wid, breach)
    try:
        if raised:
            from kraft.api import deps

            _sql("UPDATE work_items SET budget_usd = 5 WHERE id = ?", wid)
            monkeypatch.setattr(deps, "spawn", lambda app, w, coro: deps.discard(coro))
            assert _escalate(client, wid).status_code == 200
            return
        r = _escalate(client, wid)
        assert r.status_code == 409
        assert named.format(wid=wid) in r.json()["detail"]
        assert ("raise-budget" in r.json()["detail"]) is (scope == "work_item")
        assert client.get(f"/api/work-items/{wid}").json()["status"] == "needs_human"
        [record] = client.get(f"/api/work-items/{wid}").json()["chat"]["records"]
        assert (record["state"], record["breach"]["scope"]) == ("refused", scope)
        assert record["breach"]["raisable"] is (scope == "work_item")
    finally:
        undo()


def test_escalate_requires_a_nonempty_message(client, repo):
    wid = _needs_human_item(client, repo)
    assert _escalate(client, wid, "   ").status_code == 400


def test_escalate_refuses_a_second_call_while_one_is_running(client, repo):
    wid = _needs_human_item(client, repo)
    _seed_running_escalation(client, wid)

    r = _escalate(client, wid)
    assert r.status_code == 409
    assert "running-turn" in r.json()["detail"]


def _an_escalation_turn(client, repo):
    wid = _needs_human_item(client, repo)
    _seed_running_escalation(client, wid, pid=4242)
    return wid


def _a_reviewer_a_restart_left(client, repo):
    """A gate's reviewer still at work with no walk behind it: a restart
    adopts the session as its own task, never the item's, and a stop leaves
    nothing running to resume."""
    from support.api_gates import _create_running_session

    wid = _settled(client, repo, _post_default)
    _poll_events(client, wid, "gate_requested")
    _create_running_session(wid, "running-turn", "spec_approval", pid=4242)
    return wid


@pytest.mark.parametrize(
    "seed", [_an_escalation_turn, _a_reviewer_a_restart_left], ids=["escalation", "gate-reviewer"]
)
def test_a_strangers_retry_stops_what_still_runs_on_the_stop_and_proceeds(
    client, repo, monkeypatch, seed
):
    """`retry` dispatches into the same worktree an agent may still be
    committing in -- an escalation turn, or a gate's reviewer a restart left
    running -- so a stranger's retry (no matching session header) stops it
    first rather than refusing outright (Kraft-vyk8), here on a real
    `needs_human` stop rather than a forced one
    (test_lifecycle.py's test_retry_kills_a_strangers_running_escalation_and_proceeds
    pins the self-retry-vs-stranger distinction from the other side)."""
    terminated = []
    monkeypatch.setattr(
        "kraft.api.routes.lifecycle._terminate", lambda pid, **_: terminated.append(pid)
    )
    wid = seed(client, repo)

    r = client.post(f"/api/work-items/{wid}/retry", json={})
    assert r.status_code == 200, r.text
    assert terminated == [4242]
    assert _session_status() == "paused"
    types = [e["type"] for e in client.get(f"/api/work-items/{wid}/events").json()]
    assert "worker_session_paused" in types and "work_item_retried" in types


def _stopped_with_a_running_escalation(client, repo, node_id):
    """An item stopped `needs_human` at `node_id` with an escalation turn
    (pid 4242) still running on it, as a stranger's `/retry` finds it."""
    wid = _post_default(client, repo)
    _poll_events(client, wid, "gate_requested")
    _force_node(wid, node_id, "needs_human")
    _seed_running_escalation(client, wid, pid=4242)
    return wid


def _full_board(client, repo):
    other = _post_default(client, repo)
    _poll_events(client, other, "gate_requested")
    _set_status(other, "active")
    client.app.state.policy = dataclasses.replace(client.app.state.policy, max_concurrent=1)


def _no_downstream_steer(client, repo):
    return {"steer": "commit the leftover file"}


@pytest.mark.parametrize(
    ("node_id", "setup", "detail"),
    [
        (
            "post_merge_ci",
            _no_downstream_steer,
            "node 'post_merge_ci' has no agent task downstream to steer",
        ),
    ],
    ids=["a-steer-nothing-downstream-reads"],
)
def test_a_strangers_retry_refuses_before_it_kills_the_escalation_turn(
    client, repo, monkeypatch, node_id, setup, detail
):
    """The refusal runs ahead of the kill: `_stop_live_sessions` SIGINTs the
    turn and that does not undo itself because the request then 409s, so a
    human who gets the error must find the turn still running. `post_merge_ci`
    is the chain's last node and forge-only, so a steer there reaches nothing."""
    terminated = []
    monkeypatch.setattr(
        "kraft.api.routes.lifecycle._terminate", lambda pid, **_: terminated.append(pid)
    )
    wid = _stopped_with_a_running_escalation(client, repo, node_id)
    body = setup(client, repo) or {}

    r = client.post(f"/api/work-items/{wid}/retry", json=body)

    assert r.status_code == 409, r.text
    assert detail in r.json()["detail"]
    assert terminated == []
    assert _session_status() == "pending"
    assert client.get(f"/api/work-items/{wid}").json()["status"] == "needs_human"


def test_a_strangers_retry_on_a_full_board_is_queued_and_leaves_the_turn_running(
    client, repo, monkeypatch
):
    """The kill belongs to the start. Queued, the retry has changed nothing
    yet, so the escalation turn keeps working."""
    terminated = []
    monkeypatch.setattr(
        "kraft.api.routes.lifecycle._terminate", lambda pid, **_: terminated.append(pid)
    )
    wid = _stopped_with_a_running_escalation(client, repo, "implementation")
    _full_board(client, repo)

    r = client.post(f"/api/work-items/{wid}/retry", json={})

    assert r.status_code == 200, r.text
    assert r.json()["status"] == "queued"
    assert terminated == []
    assert _session_status() == "pending"


def test_a_strangers_retry_cancels_the_escalation_task_not_just_its_pid(client, repo, monkeypatch):
    """Kraft-s7c04.20: `/escalate` used to spawn under a separate
    `f"{wid}:escalate"` task-registry key, invisible to `/retry`'s own
    `deps.cancel(request.app, wid)` preemption -- which could therefore only
    ever kill the pid (`_stop_live_sessions`), never the coroutine. Sharing
    `wid` means that same preemption now actually cancels it."""
    terminated = []
    monkeypatch.setattr(
        "kraft.api.routes.lifecycle._terminate", lambda pid, **_: terminated.append(pid)
    )
    wid = _needs_human_item(client, repo)
    _seed_running_escalation(client, wid)

    # Stand in for the live escalation coroutine `/escalate` would have
    # spawned under this same key -- registered directly rather than
    # driven through a real dispatch, the same seam
    # test_lifecycle.py's task_is_live tests already use.
    import kraft.api as api

    async def _never_returning():
        await asyncio.Event().wait()

    async def inject():
        api.deps.spawn(api.app, wid, _never_returning())

    client.portal.call(inject)

    r = client.post(f"/api/work-items/{wid}/retry", json={})
    assert r.status_code == 200, r.text
    assert terminated == [None]  # _seed_running_escalation's row has no pid

    async def task_gone():
        task = api.app.state.tasks.get(wid)
        return task is None or task.done()

    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and not client.portal.call(task_gone):
        time.sleep(0.05)
    assert client.portal.call(task_gone), "the old escalation task was never cancelled"


def test_resume_refuses_while_an_escalation_turn_is_running(client, repo):
    """Same race as `retry`, reached through `resume` instead: a `paused`
    item can carry a leftover running escalation row (Kraft-esc: an item can
    leave `needs_human` some other way while an escalation session exists)."""
    wid = _needs_human_item(client, repo)
    _seed_running_escalation(client, wid)
    _set_status(wid, "paused")

    r = client.post(f"/api/work-items/{wid}/resume", json={})
    assert r.status_code == 409
    assert "running-turn" in r.json()["detail"]


def test_stop_escalation_kills_the_turn_without_changing_item_status(client, repo):
    wid = _needs_human_item(client, repo)
    _seed_running_escalation(client, wid, session_id="turn-1")

    r = client.post(f"/api/work-items/{wid}/escalate/stop")
    assert r.status_code == 200
    assert r.json()["session_id"] == "turn-1"

    assert _sql("SELECT status FROM worker_sessions WHERE id = 'turn-1'") == [("paused",)]
    assert _sql("SELECT status FROM work_items WHERE id = ?", wid) == [("needs_human",)]
    # The chat shows it as the person's Stop (`turns[].stopped_by_you`).
    assert _sql(
        "SELECT json_extract(payload, '$.stopped') FROM events "
        "WHERE work_item_id = ? AND type = 'worker_session_paused'",
        wid,
    ) == [("person",)]


def test_stop_escalation_refuses_when_none_is_running(client, repo):
    wid = _needs_human_item(client, repo)
    assert client.post(f"/api/work-items/{wid}/escalate/stop").status_code == 409


def test_escalate_route_forwards_new_thread(client, repo, monkeypatch):
    """Kraft-dkb6g: `new_thread` on the request body must reach
    `escalate.dispatch` -- pinned via a spy rather than the real dispatch
    path, since this route test only cares that the flag is threaded
    through, not that a thread actually gets dispatched (that's
    test_escalate.py's job)."""
    import kraft.escalate as escalate_mod

    seen = {}

    async def fake_dispatch(database, run_dirs, *, work_item_id, message, launch, **kw):
        seen["new_thread"] = kw.get("new_thread")
        return "done"

    monkeypatch.setattr(escalate_mod, "dispatch", fake_dispatch)

    wid = _needs_human_item(client, repo)
    r = _escalate(client, wid, "please look", new_thread=True)
    assert r.status_code == 200, r.text
    deadline = time.monotonic() + 10
    while "new_thread" not in seen and time.monotonic() < deadline:
        time.sleep(0.1)
    assert seen.get("new_thread") is True


def test_escalate_consumes_a_self_retry_left_by_a_human_escalated_agent(client, repo, monkeypatch):
    """A human escalates via `/escalate`, the agent fixes the problem and
    calls `kraft item retry` on itself mid-turn (lifecycle.py's
    `work_item_self_retry_requested` deferral), and the turn then exits.
    Without a consumer on this manual path the item silently stayed
    `needs_human` forever even though the caller got HTTP 200 (Kraft
    code-review finding); it must now actually retry once the turn ends."""
    import kraft.escalate as escalate_mod
    from kraft import events

    def fake_dispatch(node_id):
        async def _fake(database, run_dirs, *, work_item_id, **kw):
            await database.write(
                lambda c: events.append(
                    c,
                    work_item_id,
                    "work_item_self_retry_requested",
                    {
                        "session_id": "s1",
                        "node_id": node_id,
                        "key": None,
                        "gate_key": None,
                        "steer": "fixed it",
                    },
                )
            )
            return "done"

        return _fake

    async def fake_refresh(worktree, repo, branch, **_kw):
        return None

    walk_calls = []

    async def fake_walk_run(database, run_dirs, **kw):
        walk_calls.append(kw)
        return "completed"

    monkeypatch.setattr("kraft.executor.gates._builtins.refresh_worktree_base", fake_refresh)
    monkeypatch.setattr("kraft.executor.walk.run", fake_walk_run)

    wid = _needs_human_item(client, repo)
    node_id = client.get(f"/api/work-items/{wid}").json()["current_node_id"]
    monkeypatch.setattr(escalate_mod, "dispatch", fake_dispatch(node_id))

    r = _escalate(client, wid, "please look")
    assert r.status_code == 200, r.text

    _poll_events(client, wid, "work_item_retried")
    assert walk_calls and walk_calls[0]["work_item_id"] == wid


_STUCK = {
    "status": "needs_human",
    "node": "implementation",
    "stop": "stuck",
    "reason": "stuck: 1 finding(s) unchanged across cycle 1",
}


def _waiting(client, repo, *, queued: bool, state: dict = _STUCK) -> tuple[str, int]:
    """An item in `state` (a stuck one) with a person's message waiting to
    start: in its queue (`queued`, as a busy checkout leaves it), else in its
    task's slot wait."""
    from support.api import _in_state

    from kraft.store import chat

    wid = _in_state(client, repo, state)
    db = Path(os.environ["KRAFT_RUN_DIR"]) / "orchestrator.db"
    with sqlite3.connect(db) as c:
        mid = chat.create(c, wid, thread=1, text="look at the import", sender="human")
        if queued:
            request = {
                "verb": "escalate",
                "body": {"message": "look at the import", "message_id": mid},
                "headers": {},
                "from": "needs_human",
                "stop_kind": "stuck",
                "at": "2026-01-01T00:00:00+00:00",
            }
            c.execute(
                "UPDATE work_items SET status = 'queued', queued_request = ? WHERE id = ?",
                (json.dumps(request), wid),
            )
    c.close()
    return wid, mid


def _records(client, wid):
    return client.get(f"/api/work-items/{wid}").json()["chat"]["records"]


@pytest.mark.parametrize("queued", [True, False], ids=["in-its-queue", "in-its-task"])
def test_stop_withdraws_a_waiting_message_and_hands_its_text_back(
    client, repo, monkeypatch, queued
):
    """Stop on a message that has not started withdraws it: its record goes,
    its text comes back for the composer, and the queued start or the task's
    slot wait carrying it ends with it, so the item is back where it stopped
    and no turn starts."""
    import threading

    from support.api import _in_state

    import kraft.escalate as escalate_mod
    from kraft.api import deps

    if queued:
        wid, mid = _waiting(client, repo, queued=True)
    else:
        in_wait, went_on = threading.Event(), []

        async def a_slot_that_never_frees(*_a, **_k):
            in_wait.set()
            await asyncio.Event().wait()
            went_on.append(True)

        monkeypatch.setattr(escalate_mod, "dispatch", a_slot_that_never_frees)
        wid = _in_state(client, repo, _STUCK)
        r = _escalate(client, wid, "look at the import")
        assert r.status_code == 200, r.text
        mid = r.json()["message_id"]
        assert in_wait.wait(10)
    assert client.get(f"/api/work-items/{wid}").json()["chat"]["state"] == "not_started"

    r = client.post(f"/api/work-items/{wid}/escalate/stop")

    assert r.status_code == 200, r.text
    assert r.json()["withdrawn"] == {"id": mid, "text": "look at the import"}
    item = client.get(f"/api/work-items/{wid}").json()
    assert (item["status"], item["chat"]["records"]) == ("needs_human", [])
    assert client.post(f"/api/work-items/{wid}/escalate/stop").status_code == 409
    if not queued:
        # Its wait ended with it: no task left to start a turn.
        assert not deps.task_is_live(client.app, wid) and went_on == []


#: `lifecycle_doors.json`'s states and doors, for the doors only one state takes.
_DOORS = json.loads((Path(__file__).parent / "lifecycle_doors.json").read_text())


@pytest.mark.parametrize(
    ("door", "body", "queued", "why", "state"),
    [
        ("pause", None, True, "you paused the item", None),
        ("pause", None, False, "you paused the item", "running"),
        ("retry", {}, False, "you retried the item", None),
        ("skip", {}, False, "you skipped the step", None),
        ("complete", {"reason": "r"}, False, "you completed the item", None),
        ("cancel", {"reason": "r"}, False, "you cancelled the item", None),
        ("abandon", {"reason": "r"}, False, "you abandoned the item", None),
        ("approve", None, False, "the gate was decided", "gate"),
        ("reject", None, False, "the gate was decided", "gate"),
        ("takeover", None, False, "you took over the item", "failed_agent"),
    ],
    ids=[
        "pause-a-queued-one",
        "pause-one-in-its-task",
        "retry",
        "skip",
        "complete",
        "cancel",
        "abandon",
        "approve",
        "reject",
        "takeover",
    ],
)
def test_a_door_that_takes_the_item_elsewhere_returns_its_message(
    client, repo, monkeypatch, door, body, queued, why, state
):
    """A message still waiting to start is not lost silently when a door takes
    the item elsewhere: it shows as not sent, and why."""
    from kraft.api import deps

    wid, mid = _waiting(
        client, repo, queued=queued, state=_DOORS["states"][state] if state else _STUCK
    )
    monkeypatch.setattr(deps, "spawn", lambda app, w, coro: deps.discard(coro))
    path = _DOORS["doors"][door]["path"] if door in _DOORS["doors"] else door
    if body is None and door != "pause":
        body = _DOORS["doors"][door]["body"]

    r = client.post(f"/api/work-items/{wid}/{path}", json=body)

    assert r.status_code == 200, r.text
    [record] = _records(client, wid)
    assert (record["id"], record["state"], record["reason"]) == (
        mid,
        "returned",
        f"Not sent: {why}",
    )


@pytest.mark.parametrize("ends", ["cancelled", "crashed"], ids=["cancelled-in-its-wait", "crashed"])
def test_a_message_whose_task_ends_without_its_turn_is_returned(client, repo, monkeypatch, ends):
    """No door said why, and no turn row consumed it: the task itself returns it."""
    import threading

    from support.api import _in_state

    import kraft.escalate as escalate_mod
    from kraft.api import deps

    waiting = threading.Event()

    async def no_turn(*_a, **_k):
        if ends == "crashed":
            raise RuntimeError("the launch broke")
        waiting.set()
        await asyncio.Event().wait()  # a slot that never frees

    monkeypatch.setattr(escalate_mod, "dispatch", no_turn)
    wid = _in_state(client, repo, _STUCK)
    r = _escalate(client, wid, "look at the import")
    assert r.status_code == 200, r.text
    if ends == "cancelled":
        assert waiting.wait(10)
        client.portal.call(deps.cancel, client.app, wid)

    deadline = time.monotonic() + 10
    while (records := _records(client, wid))[0]["state"] == "waiting":
        assert time.monotonic() < deadline, records
        time.sleep(0.05)
    assert (records[0]["id"], records[0]["reason"]) == (
        r.json()["message_id"],
        "Not sent: its start was cancelled",
    )


@pytest.mark.parametrize(
    "replayed", [None, "with-its-id", "queued-before-ids"], ids=["fresh", "replayed", "legacy"]
)
def test_a_message_whose_task_cannot_be_registered_is_not_left_waiting(
    client, repo, monkeypatch, replayed
):
    """The task registry refusing the turn's task (another walk got there
    first): a message a person posted goes with the 409, and one the start
    queue replays is returned with the 409's words; none is left waiting with
    no task to start it."""
    from support.api import _in_state, _queue_tick

    from kraft.api import deps

    def taken(app, w, coro):
        deps.discard(coro)
        raise deps.AlreadyRunning(w)

    if replayed:
        client.portal.call(client.app.state.queue_task.cancel)
        wid, mid = _waiting(client, repo, queued=True)
        if replayed == "queued-before-ids":
            # A request queued before messages had records: its replay writes one.
            _sql("DELETE FROM chat_messages WHERE id = ?", mid)
            _sql(
                "UPDATE work_items SET queued_request = "
                "json_remove(queued_request, '$.body.message_id') WHERE id = ?",
                wid,
            )
        monkeypatch.setattr(deps, "spawn", taken)
        assert _queue_tick(client) == []
        [record] = _records(client, wid)
        assert (record["state"], record["reason"]) == (
            "returned",
            "Not sent: a walk is already running for this work item",
        )
        assert replayed == "queued-before-ids" or record["id"] == mid
        return
    monkeypatch.setattr(deps, "spawn", taken)
    wid = _in_state(client, repo, _STUCK)

    r = _escalate(client, wid, "look at the import")

    assert r.status_code == 409, r.text
    assert _records(client, wid) == []


def test_a_second_message_is_refused_while_one_waits(client, repo, monkeypatch):
    """Only the waiting message's own replay passes the door while it waits:
    the start queue's, the one caller that names a message (`test_start_queue.py::
    test_a_message_queued_behind_the_checkout_starts_its_turn_once_it_frees`).
    Any other caller naming one is refused, whichever it names."""
    from kraft.api import deps

    wid, mid = _waiting(client, repo, queued=False)
    monkeypatch.setattr(deps, "spawn", lambda app, w, coro: deps.discard(coro))

    assert _escalate(client, wid, "another").status_code == 409
    for named in (mid, mid + 1):
        r = _escalate(client, wid, "look at the import", message_id=named)
        assert r.status_code == 400, r.text
    [record] = _records(client, wid)
    assert (record["id"], record["state"]) == (mid, "waiting")


@pytest.mark.parametrize(
    ("state", "code"),
    [("refused", 200), ("returned", 200), ("waiting", 409)],
)
def test_dismiss_deletes_a_message_that_will_not_start(client, repo, state, code):
    wid, mid = _waiting(client, repo, queued=False)
    if state != "waiting":
        db = Path(os.environ["KRAFT_RUN_DIR"]) / "orchestrator.db"
        with sqlite3.connect(db) as c:
            c.execute("UPDATE chat_messages SET state = ? WHERE id = ?", (state, mid))
        c.close()

    r = client.delete(f"/api/work-items/{wid}/chat/messages/{mid}")

    assert r.status_code == code, r.text
    assert [m["id"] for m in _records(client, wid)] == ([] if code == 200 else [mid])
    assert client.delete(f"/api/work-items/{wid}/chat/messages/999").status_code == 404


#: The breach the door itself writes on a message refused for spend an ACP
#: agent never reported, under the item's own cap.
_UNKNOWN = "unknown"


@pytest.mark.parametrize(
    ("breach", "usd", "code"),
    [
        ({"scope": "work_item", "spent_usd": 1.0, "cap_usd": 1.0, "raisable": True}, 5, 200),
        ({"scope": "work_item", "spent_usd": 1.0, "cap_usd": 1.0, "raisable": True}, 0.5, 422),
        ({"scope": "daily", "spent_usd": 50, "cap_usd": 50, "raisable": False}, 60, 409),
        (_UNKNOWN, None, 200),
    ],
    ids=[
        "raises-the-items-cap",
        "not-above-what-is-spent",
        "a-cap-it-cannot-raise",
        "unknown-spend-under-its-own-cap",
    ],
)
def test_raise_from_a_refused_message_raises_its_cap_and_retries_nothing(
    client, repo, monkeypatch, breach, usd, code
):
    """The message's Raise cap: the cap its record names, whatever the item's
    stop, and no retry -- the message offers Send again after, which the
    pre-turn check then passes."""
    from support.api import _in_state

    from kraft import store
    from kraft.api import deps
    from kraft.store import chat

    wid = _in_state(client, repo, _STUCK)
    db = Path(os.environ["KRAFT_RUN_DIR"]) / "orchestrator.db"
    with sqlite3.connect(db) as c:
        c.row_factory = sqlite3.Row
        if breach == _UNKNOWN:
            # An ACP turn cut off before it reported its cost, under the item's own cap.
            store.set_budget(c, wid, 10.0)
            store.create_session(
                c,
                id=f"acp-{wid}",
                work_item_id=wid,
                node_id="implementation",
                hook_point="escalation",
                log_path="/tmp/kraft-test.log",
                result_path="/tmp/kraft-test.json",
            )
            c.execute(
                "UPDATE worker_sessions SET acp = 1, tokens_in = 0, status = 'done' WHERE id = ?",
                (f"acp-{wid}",),
            )
        else:
            mid = chat.refuse(c, wid, reason="cap", breach=breach, text="hi", sender="human")
    c.close()
    try:
        if breach == _UNKNOWN:
            assert _escalate(client, wid, "hi").status_code == 409
            [record] = _records(client, wid)
            mid = record["id"]
            assert "own cap" in record["breach"]["where"], record["breach"]

        r = client.post(
            f"/api/work-items/{wid}/budget/raise", json={"budget_usd": usd, "message_id": mid}
        )

        assert r.status_code == code, r.text
        item = client.get(f"/api/work-items/{wid}").json()
        assert item["status"] == "needs_human"
        if breach == _UNKNOWN:
            monkeypatch.setattr(deps, "spawn", lambda app, w, coro: deps.discard(coro))
            assert _escalate(client, wid, "hi").status_code == 200
            return
        assert (item["budget_cap"]["cap_usd"] == usd) is (code == 200)
    finally:
        # Unknown spend is the whole instance's today: not left for other items.
        _sql("UPDATE worker_sessions SET cost_usd = 0 WHERE id = ?", f"acp-{wid}")
