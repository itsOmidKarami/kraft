"""The pre-turn check an escalation turn runs at the door and as it starts,
and a person's message that cannot start: refused, or withdrawn first."""

from __future__ import annotations

import json
import sqlite3
from contextlib import nullcontext

import pytest
from support.escalate import (
    _acp_agent,
    _seed_needs_human,
    fixture_escalation_profile,  # noqa: F401 -- autouse
)

from kraft import escalate, executor, store
from kraft import events as events_mod


def _cost(database, sid: str, usd: float | None, *, acp: bool = False, wid: str = "w1"):
    """A finished escalation session of `wid` that spent `usd` (None: reported no cost)."""

    def write(c):
        store.create_session(
            c,
            id=sid,
            work_item_id=wid,
            node_id="implementation",
            hook_point="escalation",
            log_path=f"/l/{sid}",
            result_path=f"/r/{sid}",
            acp=acp,
        )
        c.execute(
            "UPDATE worker_sessions SET status = 'done', tokens_in = 1, tokens_out = 1, "
            "cost_usd = ? WHERE id = ?",
            (usd, sid),
        )

    return database.write(write)


@pytest.mark.parametrize(
    ("case", "scope", "raisable"),
    [
        pytest.param("item_cap", "work_item", True, id="the-items-own-cap"),
        pytest.param("daily", "daily", False, id="the-daily-cap"),
        pytest.param("uncountable", "uncountable", False, id="an-acp-agent-it-cannot-count"),
        pytest.param("unknown_today", "unknown_today", False, id="acp-spend-unknown-today"),
        pytest.param("under", None, None, id="under-every-cap"),
    ],
)
async def test_the_pre_turn_check_names_the_cap_a_turn_would_hit(
    monkeypatch, database, run_dirs, case, scope, raisable
):
    """One check for the door and the turn's start: the item's effective budget
    and the daily cap as well as the node's, then what an ACP agent's spend
    leaves uncounted. A cap the message can raise says so."""
    from kraft.policy import Budget

    await _seed_needs_human(database, run_dirs, "w1")
    budget = Budget()
    if case == "item_cap":
        await database.write(lambda c: store.set_budget(c, "w1", 0.05))
        await _cost(database, "s1", 0.07)
    elif case == "daily":
        budget = Budget(daily_usd=1.0)
        await _cost(database, "s1", 2.0)
    elif case == "uncountable":
        await database.write(lambda c: store.set_budget(c, "w1", 10.0))
        _acp_agent(monkeypatch, [])
    elif case == "unknown_today":
        budget = Budget(daily_usd=50.0)
        await _cost(database, "s1", None, acp=True)
        _acp_agent(monkeypatch, ["cost"])
    else:
        budget = Budget(daily_usd=50.0, work_item_usd=10.0)
        await _cost(database, "s1", 1.0)
        _acp_agent(monkeypatch, ["cost"])
    row = database.read(lambda c: c.execute("SELECT * FROM work_items WHERE id = 'w1'").fetchone())
    launch = executor.LaunchContext(repo_entry=None, skills_dir=None, budget=budget)

    refusal = escalate.turn_refusal(database, row, launch)

    if scope is None:
        assert refusal is None
        return
    assert (refusal.breach["scope"], refusal.breach["raisable"]) == (scope, raisable)
    assert refusal.breach["where"]
    # The same answer from inside a write, on its connection.
    on_conn = await database.write(lambda c: escalate.turn_refusal(database, row, launch, conn=c))
    assert on_conn == refusal


@pytest.mark.parametrize("ends", ["refused", "withdrawn", "automatic"])
async def test_a_persons_message_that_cannot_start_keeps_its_record_and_starts_no_turn(
    monkeypatch, database, run_dirs, ends
):
    """Refused at the turn's start, the message keeps the refusal and the cap;
    withdrawn before its row, nothing starts. Neither is a turn: no session,
    no `escalation_message`. Kraft's own turn (no message id) is no person's
    record: it is a config-error row that counts toward the auto-escalation
    bound."""
    from kraft.store import chat

    async def fake_run_agent_task(db, run_dirs, *, session_id, **kw):
        await db.write(
            lambda c: store.create_session(
                c,
                id=session_id,
                work_item_id="w1",
                node_id="implementation",
                hook_point="escalation",
                log_path="/l",
                result_path="/r",
                chat_message_id=kw["chat_message_id"],
            )
        )
        raise AssertionError("a withdrawn message started a turn")

    monkeypatch.setattr("kraft.escalate._agent.run_agent_task", fake_run_agent_task)
    await _seed_needs_human(database, run_dirs, "w1")
    mid = await database.write(lambda c: chat.create(c, "w1", thread=1, text="hi", sender="you"))
    if ends in ("refused", "automatic"):
        await database.write(lambda c: store.set_budget(c, "w1", 0.05))
        await _cost(database, "s1", 0.07)
    else:
        await database.write(lambda c: chat.withdraw(c, "w1"))
    launch = executor.LaunchContext(repo_entry=None, skills_dir=None)

    status = await escalate.dispatch(
        database,
        run_dirs,
        work_item_id="w1",
        message="hi",
        launch=launch,
        auto=ends == "automatic",
        chat_message_id=None if ends == "automatic" else mid,
    )

    evs = database.read(lambda c: events_mod.read_after(c, 0, "w1"))
    record = database.read(lambda c: chat.get(c, "w1", mid))
    if ends == "automatic":
        assert status == "config_error"
        assert [e["payload"]["auto"] for e in evs if e["type"] == "escalation_message"] == [True]
        assert record["state"] == "waiting"  # untouched: it was no person's turn
        return
    assert status == ends
    assert [e for e in evs if e["type"] == "escalation_message"] == []
    if ends == "refused":
        assert record["state"] == "refused"
        assert record["breach"]["scope"] == "work_item"
        assert escalate.escalation_running(database, "w1") is None
    else:
        assert record is None


async def test_a_turn_on_a_repos_yaml_it_cannot_read_is_a_config_error_turn(database, run_dirs):
    """The pre-turn check passes an unreadable `repos.yaml` (the detail must
    still answer), so the turn itself names it: a config-error row that consumes
    the person's message, like any agent it cannot resolve, and the item keeps
    the stop it had."""
    from kraft import config
    from kraft.api.deps import _PoisonedRepoEntry
    from kraft.store import chat

    await _seed_needs_human(database, run_dirs, "w1")
    before = database.read(
        lambda c: c.execute("SELECT status, stop_kind FROM work_items WHERE id = 'w1'").fetchone()
    )
    mid = await database.write(lambda c: chat.create(c, "w1", thread=1, text="hi", sender="you"))
    poisoned = _PoisonedRepoEntry(config.ConfigError("repos.yaml: not a mapping"))
    launch = executor.LaunchContext(repo_entry=poisoned, skills_dir=None)

    status = await escalate.dispatch(
        database, run_dirs, work_item_id="w1", message="hi", launch=launch, chat_message_id=mid
    )

    assert status == "config_error"
    log = database.read(
        lambda c: c.execute(
            "SELECT log_path FROM worker_sessions WHERE work_item_id = 'w1'"
        ).fetchone()
    )[0]
    assert "repos.yaml: not a mapping" in open(log).read()
    assert database.read(lambda c: chat.get(c, "w1", mid)) is None
    after = database.read(
        lambda c: c.execute("SELECT status, stop_kind FROM work_items WHERE id = 'w1'").fetchone()
    )
    assert tuple(after) == tuple(before)


@pytest.mark.parametrize(
    "begins",
    ["yes", "refused", "fails-before-its-session", "note-raises"],
    ids=["the-session-holds-the-checkout", "refused", "fails-before-its-session", "note-raises"],
)
async def test_on_started_is_awaited_only_for_a_turn_whose_session_began(
    monkeypatch, database, run_dirs, begins
):
    """The caller's note of a reopened agent is written once the turn's session holds the
    checkout, never for a launch refused before it."""
    from kraft.adapters import agent as _agent

    async def fake_run_agent_task(db, run_dirs, *, session_id, **kw):
        if begins == "refused":
            raise _agent.LaunchRefused("no such harness")
        if begins == "fails-before-its-session":
            raise RuntimeError("the worker went away")
        await kw["on_session"]()
        log_path = kw["files"].log
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(json.dumps({"type": "system", "session_id": "cli-abc"}) + "\n")
        return "done"

    monkeypatch.setattr("kraft.escalate._agent.run_agent_task", fake_run_agent_task)
    await _seed_needs_human(database, run_dirs, "w1")
    started: list[int] = []

    async def on_started() -> None:
        started.append(1)
        if begins == "note-raises":
            raise sqlite3.OperationalError("database is locked")

    with pytest.raises(RuntimeError) if begins == "fails-before-its-session" else nullcontext():
        status = await escalate.dispatch(
            database,
            run_dirs,
            work_item_id="w1",
            message="any update?",
            launch=executor.LaunchContext(repo_entry=None, skills_dir=None),
            on_started=on_started,
        )

    assert started == ([1] if begins in ("yes", "note-raises") else [])
    if begins == "note-raises":
        assert status == "done"  # a note that cannot be written never fails the turn
