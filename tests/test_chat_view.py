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
        pytest.param(
            [("open_agent_closed", {"reason": "idle"})],
            ["Closed: idle for 15 minutes"],
            id="closed-idle",
        ),
        pytest.param(
            [("open_agent_closed", {"reason": "restart"})], ["Kraft restarted"], id="restarted"
        ),
        pytest.param(
            [("open_agent_reopened", {"why": "rules"})],
            ["Reopened under changed rules"],
            id="reopened-under-changed-rules",
        ),
        pytest.param(
            [("open_agent_closed", {"reason": r}) for r in ("watchdog", "job", "exit")],
            [
                "Closed: the agent stopped responding",
                "Closed: a background job was left running",
                "Closed: the agent exited",
            ],
            id="closed-by-its-own-life",
        ),
        pytest.param([("open_agent_closed", {"reason": "mystery"})], [], id="no-words-for-it"),
    ],
)
async def test_dividers_mark_each_change_to_the_conversation(database, timeline, want):
    await mk_item(database)
    for kind in timeline:
        if isinstance(kind, tuple):
            await _event(database, *kind)
        elif kind == "message":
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


@pytest.mark.parametrize("reason", ["no cost", "no cost."], ids=["bare", "full-stop"])
async def test_the_spend_warning_ends_the_reason_with_one_full_stop(
    database, run_dirs, monkeypatch, reason
):
    from support.escalate import _seed_needs_human

    await _seed_needs_human(database, run_dirs, "w1")
    refusal = escalate.Refusal(reason, {"scope": "uncountable", "where": "pick another"})
    monkeypatch.setattr(escalate, "turn_refusal", lambda *a, **k: refusal)

    warning = _chat(database, run_dirs)["spend_warning"]

    assert warning == "no cost. To talk to this agent, pick another."


@pytest.mark.parametrize(
    ("harness", "remembers"), [("claude", True), ("gemini", False)], ids=["claude", "gemini"]
)
async def test_an_agent_that_does_not_resolve_is_still_the_profile_shipped_under_its_name(
    database, run_dirs, monkeypatch, harness, remembers
):
    """No resolvable runtime (a `repos.yaml` that won't read, a task with no
    node yet): the default claude agent must not read as one that forgets."""
    from types import SimpleNamespace

    from support.escalate import _seed_needs_human

    await _seed_needs_human(database, run_dirs, "w1")
    monkeypatch.setattr(escalate, "_turn_runtime", lambda *a, **k: None)
    monkeypatch.setattr(
        escalate, "_node_policy", lambda row: SimpleNamespace(escalation_harness=harness)
    )

    agent = _chat(database, run_dirs)["agent"]

    assert (agent["harness"], agent["remembers"]) == (harness, remembers)


@pytest.mark.parametrize(
    ("harness", "where", "want"),
    [
        ("claude", None, (False, False, True, None)),
        ("fake-acp", None, (True, True, True, None)),
        ("codex", None, (False, False, True, "Codex isn't kept open")),
        ("gemini", None, (False, False, False, "Gemini isn't kept open")),
        ("claude", "remote", (False, False, True, "the item runs on gpu")),
        ("claude", "in_place", (False, False, True, "the item runs in place")),
        ("fake-acp", "remote", (False, True, True, "the item runs on gpu")),
        ("fake-acp", "in_place", (False, True, True, "the item runs in place")),
        ("fake-acp", "legacy", (False, True, True, None)),
    ],
    ids=[
        "claude",
        "an-acp-agent",
        "codex",
        "gemini-forgets",
        "remote",
        "in-place",
        "an-acp-agent-remote",
        "an-acp-agent-in-place",
        "an-acp-agent-on-a-legacy-thread",
    ],
)
async def test_the_chat_says_whether_its_agent_stays_open_and_why_not(
    database, run_dirs, monkeypatch, harness, where, want
):
    """An ACP agent on a local item that is not in place stays open, unless its thread is a
    legacy one; Claude does not yet. The chat names the reason against it, if there is one, and
    whether the agent remembers the thread between messages. Whatever stays open has no reason
    against it."""
    from support.escalate import _NODE, _acp_agent, _seed_needs_human, _turn_agent
    from support.harness import IN_PLACE, v1_chain

    chain = v1_chain([_NODE], repo="/r", target=IN_PLACE) if where == "in_place" else None
    await _seed_needs_human(database, run_dirs, "w1", chain=chain)
    if where == "remote":
        await database.write(
            lambda c: c.execute('UPDATE work_items SET agent_overrides = \'{"runner": "gpu"}\'')
        )
    if where == "legacy":  # its first turn's log is not in a session folder
        await database.write(
            lambda c: store.create_session(
                c,
                id="e0",
                work_item_id="w1",
                node_id="implementation",
                hook_point="escalation",
                thread=1,
                log_path=str(run_dirs.base / "logs" / "e0.log"),
                result_path="r",
            )
        )
    if harness == "fake-acp":
        _acp_agent(monkeypatch, ["cost"])
    else:
        _turn_agent(monkeypatch, harness)

    agent = _chat(database, run_dirs)["agent"]

    assert agent["harness"] == harness
    got = (agent["stays_open"], agent["acp"], agent["remembers"], agent["why_not_open"])
    assert got == want
    assert not agent["stays_open"] or agent["why_not_open"] is None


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
    ("status", "why", "reason"),
    [
        ("failed", "The agent's last turn failed.", None),
        ("config_error", "The agent's last turn couldn't start.", None),
        ("failed", "The agent's last turn failed: Kraft restarted.", "Kraft restarted"),
    ],
    ids=["failed", "config-error", "restarted"],
)
async def test_a_failed_chat_says_plainly_how_its_last_turn_ended(
    database, run_dirs, status, why, reason
):
    from kraft import events, executor
    from kraft.policy import Budget
    from kraft.vocab import SessionEvent

    await _ended_turn(database, run_dirs, status)
    if reason:
        await database.write(
            lambda c: events.append(
                c, "w1", SessionEvent.WORKER_SESSION_EXITED, {"session_id": "e1", "reason": reason}
            )
        )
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


@pytest.mark.parametrize(
    ("row", "kw", "want"),
    [
        pytest.param({"archived_at": "x"}, {}, "The item is archived.", id="archived"),
        pytest.param({"status": "completed"}, {}, "The item is done.", id="completed"),
        pytest.param({"status": "abandoned"}, {}, "The item is cancelled.", id="abandoned"),
        pytest.param({"current_node_id": None}, {}, "The item hasn't started.", id="not-started"),
        pytest.param(
            {"stop_kind": "budget"},
            {"cap": "raise it in the item's settings"},
            "A spend cap stopped the item, and it still binds: raise it first.",
            id="a-cap-stopped-it",
        ),
        pytest.param(
            {},
            {"cap": "raise it in the item's settings"},
            "A spend cap is reached: to talk to the agent, raise it in the item's settings.",
            id="a-cap-is-reached",
        ),
        pytest.param(
            {"status": "active"},
            {},
            "The item is running: talk to the agent when it stops or you pause it.",
            id="running",
        ),
        pytest.param({}, {"walk_live": True}, "Kraft is working on the item.", id="walk-live"),
        pytest.param({}, {}, "The item takes no message now.", id="no-other-reason"),
    ],
)
def test_the_read_only_line_says_why_the_item_takes_no_message(row, kw, want):
    base = {
        "archived_at": None,
        "status": "needs_human",
        "current_node_id": "n",
        "stop_kind": "stuck",
    }

    got = chat_view.read_only_why({**base, **row}, **{"cap": None, "walk_live": False, **kw})

    assert got == want


@pytest.mark.parametrize(
    ("status", "said", "want"),
    [
        pytest.param("queued", None, "waiting for the checkout", id="queued-on-the-checkout"),
        pytest.param("blocked", None, "waiting for the checkout", id="blocked-on-the-checkout"),
        pytest.param(
            "needs_human", {"reason": "gpu is busy"}, "gpu is busy", id="the-machine-says-why"
        ),
        pytest.param("needs_human", {}, "waiting for a free slot", id="a-free-slot"),
        pytest.param("needs_human", None, "starting", id="nothing-said-yet"),
        pytest.param(
            "needs_human", {"task": "other"}, "starting", id="another-tasks-wait-is-not-its"
        ),
    ],
)
async def test_a_waiting_message_says_what_it_waits_for(database, status, said, want):
    await mk_item(database)
    if said is not None:
        await _event(database, "remote_step_waiting", {"task": "escalation", **said})
    row = {"id": "w1", "status": status}

    assert chat_view._waiting_why(database, row, {"created_at": ""}) == want


async def test_a_wait_said_before_the_message_is_not_its_wait(database):
    await mk_item(database)
    await _event(database, "remote_step_waiting", {"task": "escalation", "reason": "old"})
    row = {"id": "w1", "status": "needs_human"}

    assert chat_view._waiting_why(database, row, {"created_at": "9999"}) == "starting"


async def test_a_finished_turns_log_is_read_once_while_it_is_unchanged(
    database, run_dirs, tmp_path, monkeypatch
):
    """Every detail GET asks for every turn's answer: an unchanged log is not
    read again, a changed one is."""
    from kraft import usage

    await mk_item(database)
    log = tmp_path / "e1.log"
    log.write_text(json.dumps({"type": "result", "result": "Done."}) + "\n")
    reads = []
    reader = usage.READERS["claude-stream-json"]
    counting = dataclasses.replace(reader, answer=lambda p: reads.append(p) or reader.answer(p))
    monkeypatch.setitem(usage.READERS, "claude-stream-json", counting)
    chat_view._ANSWERS.clear()

    first = chat_view._log_answer("claude-stream-json", log)
    again = chat_view._log_answer("claude-stream-json", log)
    log.write_text(json.dumps({"type": "result", "result": "Done, twice."}) + "\n")
    changed = chat_view._log_answer("claude-stream-json", log)

    assert (first, again, changed) == ("Done.", "Done.", "Done, twice.")
    assert len(reads) == 2


@pytest.mark.parametrize(
    ("closing_for_s", "want"),
    [
        (1, "Closing the agent…"),
        (30, "Couldn't stop the agent: restart Kraft"),
    ],
    ids=["within-the-doors-wait", "past-the-doors-wait"],
)
def test_a_closing_agent_says_when_only_a_restart_ends_it(closing_for_s, want):
    from datetime import UTC, datetime, timedelta

    from kraft.store.agents import AgentRecord

    now = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    rec = AgentRecord(
        work_item_id="w1",
        thread=1,
        job_ref="j",
        launch_session_id="l",
        launch_key={},
        policy_hash="h",
        harness="claude",
        closing_at=(now - timedelta(seconds=closing_for_s)).isoformat(),
    )

    assert chat_view.closing_why(rec, limit=15.0, now=now) == want


@pytest.mark.parametrize(
    ("closing_at", "want"),
    [
        (None, ("2026-12-16T12:15:00+00:00", None, None)),
        ("2026-12-16T12:20:00+00:00", (None, "2026-12-16T12:20:00+00:00", 15.0)),
    ],
    ids=["idle-closes-in-fifteen-minutes", "closing-says-since-when"],
)
async def test_the_chat_carries_the_open_agents_timers(database, run_dirs, closing_at, want):
    from kraft import executor
    from kraft.policy import Budget
    from kraft.store.agents import AgentRecord

    await mk_item(database)
    rec = AgentRecord(
        work_item_id="w1",
        thread=1,
        job_ref="j",
        launch_session_id="l",
        launch_key={},
        policy_hash="h",
        harness="claude",
        closing_at=closing_at,
        last_turn_at="2026-12-16T12:00:00+00:00",
    )
    launch = executor.LaunchContext(repo_entry=None, skills_dir=None, budget=Budget())

    chat = chat_view.payload(
        database,
        run_dirs,
        _row(database),
        launch,
        state="your_turn",
        why=None,
        agent=rec,
        closing_wait_s=15.0,
    )

    assert (chat["closes_at"], chat["closing_since"], chat["closing_wait_s"]) == want


async def test_a_failed_chat_names_the_close_that_ended_its_turn(database, run_dirs):
    from kraft import executor
    from kraft.policy import Budget
    from kraft.vocab import EscalationEvent

    await _ended_turn(database, run_dirs, "failed")
    await _event(database, EscalationEvent.OPEN_AGENT_CLOSED, {"reason": "job"})
    launch = executor.LaunchContext(repo_entry=None, skills_dir=None, budget=Budget())

    chat = chat_view.payload(database, run_dirs, _row(database), launch, state="failed", why=None)

    assert chat["why"] == "The agent's last turn failed: it left a background job running."
