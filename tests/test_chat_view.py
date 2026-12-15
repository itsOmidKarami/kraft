"""The chat as the detail shows it: its turns and the dividers between them."""

from __future__ import annotations

import dataclasses
import json

import pytest
from support.store_fixtures import mk_item

from kraft import chat_view, escalate, events, store


def _row(database):
    return database.read(lambda c: c.execute("SELECT * FROM work_items WHERE id = 'w1'").fetchone())


def _event(database, kind: str, payload: dict | None = None):
    return database.write(lambda c: events.append(c, "w1", kind, payload or {}))


def _message(database, thread: int = 1, sid: str = "e1"):
    return _event(
        database,
        "escalation_message",
        {"session_id": sid, "message": "hi", "auto": False, "thread": thread, "turn": 1},
    )


@pytest.mark.parametrize(
    ("timeline", "want"),
    [
        pytest.param(
            ["message", "work_item_retried"], ["Closed: you retried the item"], id="retried"
        ),
        pytest.param(["message", "gate_approved"], [chat_view.READ_ONLY], id="left-the-door"),
        pytest.param(
            ["message", "work_item_resumed", "work_item_completed"],
            [chat_view.READ_ONLY],
            id="read-only-once",
        ),
        pytest.param(["work_item_retried", "message"], [], id="no-turn-before"),
        pytest.param(["message", "self_retried"], [], id="the-agent-retried-itself"),
        pytest.param(["message", "thread2"], ["Thread 2: a new conversation"], id="new-thread"),
    ],
)
async def test_dividers_mark_each_change_to_the_conversation(database, timeline, want):
    await mk_item(database)
    for kind in timeline:
        if kind == "message":
            await _message(database)
        elif kind == "self_retried":
            await _event(database, "work_item_retried", {"escalated": True})
        elif kind == "thread2":
            await _message(database, thread=2, sid="e2")
        else:
            await _event(database, kind)
    got = chat_view.dividers(database, _row(database))
    assert [d["text"] for d in got] == want
    assert all(d["at"] for d in got)


@pytest.mark.parametrize("by_person", [True, False], ids=["stop", "another-door"])
async def test_a_turn_a_person_stopped_says_so(database, run_dirs, tmp_path, by_person):
    """Stop by the person reads as theirs; a door that stops the turn on its
    way (a retry, an abandon) does not. Its answer is what the log concluded."""
    await mk_item(database)
    log = tmp_path / "e1.log"
    log.write_text(json.dumps({"type": "result", "result": "Done."}) + "\n")
    await database.write(
        lambda c: store.create_session(
            c,
            id="e1",
            work_item_id="w1",
            node_id="verify",
            hook_point="escalation",
            log_path=str(log),
            result_path="/r/e1",
            harness="claude",
        )
    )
    await _message(database)
    await database.write(
        lambda c: store.stop_escalation_session(c, "w1", "e1", by_person=by_person)
    )

    [turn] = chat_view.turns(database, run_dirs, _row(database))

    assert turn["stopped_by_you"] is by_person
    assert (turn["status"], turn["answer"], turn["node"]) == ("paused", "Done.", "verify")


async def test_the_chat_names_an_agent_it_cannot_resolve(database, run_dirs, monkeypatch):
    """A policy naming no profile: the detail still reads its chat, which names
    the agent asked for rather than the default, and nothing raises."""
    from support.escalate import _seed_needs_human

    from kraft import executor
    from kraft.policy import Budget

    await _seed_needs_human(database, run_dirs, "w1")
    named = escalate._node_policy
    monkeypatch.setattr(
        escalate,
        "_node_policy",
        lambda row: dataclasses.replace(named(row), escalation_harness="nope"),
    )
    launch = executor.LaunchContext(repo_entry=None, skills_dir=None, budget=Budget())

    chat = chat_view.payload(database, run_dirs, _row(database), launch, state="closed", why=None)

    assert (chat["agent"]["harness"], chat["spend_warning"]) == ("nope", None)


@pytest.mark.parametrize(
    ("own_cap", "policy_cap", "want"),
    [
        (2.0, None, {"scope": "item", "cap_usd": 2.0, "spent_usd": 0.5}),
        (None, 3.0, {"scope": "item", "cap_usd": 3.0, "spent_usd": 0.5}),
        (None, None, None),
    ],
    ids=["its-own-cap", "the-policys-cap", "no-cap"],
)
async def test_the_chat_shows_the_cap_a_turn_spends_against(
    database, run_dirs, own_cap, policy_cap, want
):
    from support.escalate import _seed_needs_human

    from kraft.policy import Budget

    await _seed_needs_human(database, run_dirs, "w1")
    await database.write(
        lambda c: store.create_session(
            c,
            id="s1",
            work_item_id="w1",
            node_id="implementation",
            hook_point="implementation.main.run",
            log_path="/l",
            result_path="/r",
        )
    )
    await database.write(
        lambda c: c.execute("UPDATE worker_sessions SET status = 'done', cost_usd = 0.5")
    )
    if own_cap is not None:
        await database.write(lambda c: store.set_budget(c, "w1", own_cap))

    got = chat_view.binding_cap(database, _row(database), Budget(work_item_usd=policy_cap))

    assert got == want
