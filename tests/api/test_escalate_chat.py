"""A person's chat messages through `/escalate`: the record each one keeps
until its turn's row, the doors that withdraw, return or refuse it, and the
start queue carrying it (spec: docs/superpowers/specs/2026-12-13-agent-chat-design.md)."""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import time
from pathlib import Path

import pytest
from support.escalate_api import _escalate, _sql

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


def _waiting_in_its_task(client, repo, monkeypatch) -> tuple[str, int, list]:
    """A stuck item whose message, posted for real, waits in its task for a
    slot that never frees. The list fills if the wait ever goes on to a turn."""
    import threading

    from support.api import _in_state

    import kraft.escalate as escalate_mod

    in_wait, went_on = threading.Event(), []

    async def a_slot_that_never_frees(*_a, **_k):
        in_wait.set()
        await asyncio.Event().wait()
        went_on.append(True)

    monkeypatch.setattr(escalate_mod, "dispatch", a_slot_that_never_frees)
    wid = _in_state(client, repo, _STUCK)
    r = _escalate(client, wid, "look at the import")
    assert r.status_code == 200, r.text
    assert in_wait.wait(10)
    return wid, r.json()["message_id"], went_on


@pytest.mark.parametrize("queued", [True, False], ids=["in-its-queue", "in-its-task"])
def test_stop_withdraws_a_waiting_message_and_hands_its_text_back(
    client, repo, monkeypatch, queued
):
    """Stop on a message that has not started withdraws it: its record goes,
    its text comes back for the composer, and the queued start or the task's
    slot wait carrying it ends with it, so the item is back where it stopped
    and no turn starts."""
    from kraft.api import deps

    if queued:
        wid, mid = _waiting(client, repo, queued=True)
    else:
        wid, mid, went_on = _waiting_in_its_task(client, repo, monkeypatch)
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

    if state == "running":
        # Its task waits for a slot: pause ends that wait, after saying why.
        wid, mid, _went_on = _waiting_in_its_task(client, repo, monkeypatch)
        _sql("UPDATE work_items SET status = 'active' WHERE id = ?", wid)
    else:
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


@pytest.mark.parametrize(
    ("ends", "reason"),
    [
        pytest.param("cancelled", "Not sent: its start was cancelled", id="cancelled-in-its-wait"),
        pytest.param("crashed", "Not sent: the turn failed to start", id="crashed"),
    ],
)
def test_a_message_whose_task_ends_without_its_turn_is_returned(
    client, repo, monkeypatch, ends, reason
):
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
        reason,
    )


def _unskippable_implementation(templates_dir):
    chain = templates_dir / "chains" / "default.yaml"
    old = "  - id: implementation\n    extends: implementation\n"
    text = chain.read_text()
    assert old in text
    chain.write_text(text.replace(old, old + "    skippable: false\n"))


@pytest.mark.api_client(edit_templates=_unskippable_implementation)
def test_a_skip_refused_after_its_early_checks_leaves_the_message_waiting(client, repo):
    """The skip door returns waiting messages only once nothing else can
    refuse it: a node that disallows skipping 409s, and the message still waits."""
    wid, mid = _waiting(client, repo, queued=False)

    r = client.post(f"/api/work-items/{wid}/skip", json={})

    assert r.status_code == 409, r.text
    assert "does not allow skipping" in r.json()["detail"]
    assert [(x["id"], x["state"]) for x in _records(client, wid)] == [(mid, "waiting")]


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


def test_a_message_queued_behind_the_checkout_starts_its_turn_once_it_frees(
    client, repo, monkeypatch
):
    """`/escalate` on a checkout another in-place item holds queues the message
    with its id; once the checkout frees, the queue's replay starts the turn
    for that same message, and the turn's row consumes its record."""
    from support.api import _in_state, _queue_tick, _set_status, _status_of

    import kraft.escalate as escalate_mod
    from kraft import store
    from kraft.api import deps

    client.portal.call(client.app.state.queue_task.cancel)  # only this test's tick
    working = _in_state(client, repo, _DOORS["states"]["running"], in_place=True, title="A")
    wid = _in_state(client, repo, _DOORS["states"]["failed"], in_place=True)
    r = client.post(f"/api/work-items/{wid}/escalate", json={"message": "look"})
    assert r.status_code == 200, r.text
    assert _status_of(client, wid) == "queued"

    async def a_turn(db, run_dirs, *, row, session_id, chat_message_id, **_kw):
        await db.write(
            lambda c: store.create_session(
                c,
                id=session_id,
                work_item_id=row["id"],
                node_id=row["current_node_id"],
                hook_point="escalation",
                log_path="/tmp/kraft-test.log",
                result_path="/tmp/kraft-test.json",
                chat_message_id=chat_message_id,
            )
        )
        return "done"

    monkeypatch.setattr(escalate_mod, "_launch", a_turn)
    _set_status(working, "paused")

    assert _queue_tick(client) == [wid]
    deadline = time.monotonic() + 10
    while deps.task_is_live(client.app, wid):
        assert time.monotonic() < deadline
        time.sleep(0.05)
    [(turns,)] = _sql(
        "SELECT COUNT(*) FROM worker_sessions WHERE work_item_id = ? AND hook_point = 'escalation'",
        wid,
    )
    assert turns == 1
    assert client.get(f"/api/work-items/{wid}").json()["chat"]["records"] == []


def _escalate_on_an_open_acp_agent(templates_dir) -> None:
    """Escalation turns on the profile `acp`: an ACP entry running the stand-in agent, sending
    what codex-acp sends unasked (`idle_updates`). Its flags ride in its command."""
    import sys

    import yaml
    from support.acp import FAKE

    from kraft import paths

    entry = {
        "id": "fake-acp",
        "kind": "acp",
        "command": [
            "env",
            "KRAFT_FAKE_ACP=idle_updates",
            f"KRAFT_FAKE_ACP_SENT={paths.kraft_home() / 'sent'}",
            sys.executable,
            str(FAKE),
        ],
        "reports": ["tokens", "cost"],
        "asks_everything": {"env": {"FAKE_ACP_ASK_ALL": "1"}},
        "tool_names": {"execute": "Bash"},
    }
    paths.default_harnesses_dir().mkdir(parents=True, exist_ok=True)
    (paths.default_harnesses_dir() / "fake-acp.yaml").write_text(json.dumps(entry))
    for name, edit in (
        (
            "harnesses.yaml",
            lambda d: d.setdefault("harnesses", {}).update(acp={"provider": "fake-acp"}),
        ),
        ("policy.yaml", lambda d: d.setdefault("defaults", {}).update(escalation_harness="acp")),
    ):
        path = templates_dir / name
        data = (yaml.safe_load(path.read_text()) if path.is_file() else None) or {}
        edit(data)
        path.write_text(yaml.safe_dump(data))


@pytest.mark.api_client(edit_templates=_escalate_on_an_open_acp_agent)
def test_two_messages_at_the_door_are_two_turns_of_one_open_acp_agent(client, repo):
    """The door launches a person's first message on an ACP agent open, and delivers the second
    to it as a turn of its own: one driver process, both turns done, the agent still open."""
    from support.api import _in_state

    wid = _in_state(client, repo, _STUCK)
    (Path(os.environ["KRAFT_RUN_DIR"]) / "worktrees" / wid).mkdir(parents=True)  # it runs there

    def turns():
        return _sql(
            "SELECT status, pid FROM worker_sessions WHERE work_item_id = ? "
            "AND hook_point = 'escalation' ORDER BY created_at, rowid",
            wid,
        )

    def wait_for(n):
        deadline = time.monotonic() + 30
        while [t[0] for t in turns()] != ["done"] * n:
            assert time.monotonic() < deadline, turns()
            time.sleep(0.1)

    assert _escalate(client, wid, "one").status_code == 200
    wait_for(1)
    agent = client.get(f"/api/work-items/{wid}").json()["chat"]["agent"]
    assert agent["stays_open"] is True
    # The `session_info_update` the agent sends half a second after a turn lands idle.
    from kraft import paths

    sent, deadline = paths.kraft_home() / "sent", time.monotonic() + 20
    while "session_info_update" not in (sent.read_text() if sent.exists() else ""):
        assert time.monotonic() < deadline, "the agent never sent its update"
        time.sleep(0.02)
    time.sleep(0.1)  # for the driver to read it
    r = _escalate(client, wid, "two")
    assert r.status_code == 200, r.text
    wait_for(2)

    pids = {t[1] for t in turns()}
    assert len(pids) == 1  # the same driver ran both turns
    assert _sql("SELECT closing_at FROM open_agents WHERE work_item_id = ?", wid) == [(None,)]
