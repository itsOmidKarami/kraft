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


@pytest.mark.parametrize("unreadable", ["a-profile-it-cannot-find", "a-repos-yaml-it-cannot-read"])
async def test_the_chat_names_an_agent_it_cannot_resolve(
    database, run_dirs, monkeypatch, unreadable
):
    """A policy naming no profile, or a `repos.yaml` that cannot be read: the
    detail still reads its chat, which names the agent asked for rather than
    the default, and nothing raises."""
    from support.escalate import _seed_needs_human

    from kraft import config, executor
    from kraft.api.deps import _PoisonedRepoEntry
    from kraft.policy import Budget

    await _seed_needs_human(database, run_dirs, "w1")
    entry, asked = None, "nope"
    if unreadable == "a-repos-yaml-it-cannot-read":
        entry = _PoisonedRepoEntry(config.ConfigError("repos.yaml: not a mapping"))
        asked = escalate._node_policy(_row(database)).escalation_harness
    else:
        named = escalate._node_policy
        monkeypatch.setattr(
            escalate,
            "_node_policy",
            lambda row: dataclasses.replace(named(row), escalation_harness="nope"),
        )
    launch = executor.LaunchContext(repo_entry=entry, skills_dir=None, budget=Budget())

    chat = chat_view.payload(database, run_dirs, _row(database), launch, state="closed", why=None)

    assert (chat["agent"]["harness"], chat["spend_warning"]) == (asked, None)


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


def _chat(database, run_dirs, budget=None):
    from kraft import executor
    from kraft.policy import Budget

    launch = executor.LaunchContext(repo_entry=None, skills_dir=None, budget=budget or Budget())
    return chat_view.payload(database, run_dirs, _row(database), launch, state="closed", why=None)


@pytest.mark.parametrize(
    ("reports", "spent", "warns"),
    [
        ([], 0.0, True),
        (["cost"], 0.0, False),
        ([], 20.0, False),
    ],
    ids=["an-acp-agent-it-cannot-count", "one-that-reports-its-cost", "a-cap-it-already-hit"],
)
async def test_the_chat_warns_up_front_of_spend_it_cannot_count(
    database, run_dirs, monkeypatch, reports, spent, warns
):
    """Before the first message, not on it: an ACP agent that reports nothing
    countable under a dollar cap would be refused every turn. A cap already
    hit is the refusal's own to say, not a warning."""
    from support.escalate import _acp_agent, _seed_needs_human

    await _seed_needs_human(database, run_dirs, "w1")
    await database.write(lambda c: store.set_budget(c, "w1", 10.0))
    await database.write(
        lambda c: store.create_session(
            c,
            id="s1",
            work_item_id="w1",
            node_id="implementation",
            hook_point="escalation",
            log_path="/l",
            result_path="/r",
        )
    )
    await database.write(
        lambda c: c.execute("UPDATE worker_sessions SET status = 'done', cost_usd = ?", (spent,))
    )
    _acp_agent(monkeypatch, reports)

    warning = _chat(database, run_dirs)["spend_warning"]

    if warns:
        assert "dollar cap" in warning and "'fake-acp'" in warning, warning
        # It names the cap to change, as the item's settings call it.
        assert "budget.work_item_usd, $10" in warning, warning
    else:
        assert warning is None


@pytest.mark.parametrize(
    ("harness", "where", "want"),
    [
        ("claude", None, (False, True, None)),
        ("fake-acp", None, (True, True, None)),
        ("codex", None, (False, True, "Codex isn't kept open")),
        ("gemini", None, (False, False, "Gemini isn't kept open")),
        ("claude", "remote", (False, True, "the item runs on gpu")),
        ("claude", "in_place", (False, True, "the item runs in place")),
    ],
    ids=["claude", "an-acp-agent", "codex", "gemini-forgets", "remote", "in-place"],
)
async def test_the_chat_says_why_its_agent_does_not_stay_open(
    database, run_dirs, monkeypatch, harness, where, want
):
    """None stays open yet; the chat names the reason beyond that, if there
    is one, and whether the agent remembers the thread between messages."""
    from support.escalate import _NODE, _acp_agent, _seed_needs_human, _turn_agent
    from support.harness import IN_PLACE, v1_chain

    chain = v1_chain([_NODE], repo="/r", target=IN_PLACE) if where == "in_place" else None
    await _seed_needs_human(database, run_dirs, "w1", chain=chain)
    if where == "remote":
        await database.write(
            lambda c: c.execute('UPDATE work_items SET agent_overrides = \'{"runner": "gpu"}\'')
        )
    if harness == "fake-acp":
        _acp_agent(monkeypatch, ["cost"])
    else:
        _turn_agent(monkeypatch, harness)

    agent = _chat(database, run_dirs)["agent"]

    assert agent["harness"] == harness and agent["stays_open"] is False
    assert (agent["acp"], agent["remembers"], agent["why_not_open"]) == want


async def _ended_turn(database, run_dirs, status: str, summary: str | None = None) -> None:
    """One escalation turn that ended `status`, on no harness Kraft can read a
    log for, with `summary` as its session summary."""
    from support.escalate import _seed_needs_human

    await _seed_needs_human(database, run_dirs, "w1")
    ref = None
    if summary is not None:
        ref = "items/w1/sessions/e1.md"
        path = run_dirs.base / ref
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(summary)
    await database.write(
        lambda c: store.create_session(
            c,
            id="e1",
            work_item_id="w1",
            node_id="implementation",
            hook_point="escalation",
            log_path="/l",
            result_path="/r",
        )
    )
    await database.write(
        lambda c: c.execute(
            "UPDATE worker_sessions SET status = ?, session_summary_ref = ? WHERE id = 'e1'",
            (status, ref),
        )
    )
    await _message(database)


@pytest.mark.parametrize(
    ("status", "why"),
    [
        ("failed", "The agent's last turn failed."),
        ("config_error", "The agent's last turn couldn't start."),
    ],
)
async def test_a_failed_chat_says_plainly_how_its_last_turn_ended(database, run_dirs, status, why):
    from kraft import executor
    from kraft.policy import Budget

    await _ended_turn(database, run_dirs, status)
    launch = executor.LaunchContext(repo_entry=None, skills_dir=None, budget=Budget())

    chat = chat_view.payload(database, run_dirs, _row(database), launch, state="failed", why=None)

    assert chat["why"] == why


async def test_a_turns_answer_falls_back_to_its_summary_without_front_matter(database, run_dirs):
    """No log Kraft reads an answer off: the session summary stands in, as a
    person reads it, without the front matter Kraft indexes it by."""
    await _ended_turn(
        database, run_dirs, "done", '---\nwork_item_ids: ["w1"]\n---\n\nFixed the import.\n'
    )

    [turn] = chat_view.turns(database, run_dirs, _row(database))

    assert turn["answer"] == "Fixed the import."
