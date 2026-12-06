"""`kraft.takeover`: the lock a person holds on a stopped item's agent session,
what refuses it, and what the exit leaves behind."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import shutil
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psutil
import pytest
from support.harness import IN_PLACE, git, write
from support.pidfile import dead_pid

from kraft import executor, harness, store, takeover
from kraft.acp import log as acp_log
from kraft.executor import dispatch

CHAIN = """
- id: work
  kind: exec
  tasks:
    - {id: impl, kind: agent, harness: fake, prompt: Build it.}
"""

TWO_TASKS = """
- id: work
  kind: exec
  tasks:
    - {id: impl, kind: agent, harness: fake, prompt: Build it.}
    - {id: docs, kind: agent, harness: fake, prompt: Document it.}
"""

JUDGED = """
- id: work
  kind: exec
  tasks:
    - {id: impl, kind: agent, harness: fake, prompt: Build it.}
  fix_loop:
    tasks:
      - {id: repair, kind: agent, harness: fake, prompt: Fix it.}
    judge: {id: judge, kind: agent, harness: fake, prompt: Judge it.}
"""

GATED = """
- id: work
  kind: exec
  tasks:
    - {id: impl, kind: agent, harness: fake, prompt: Build it.}
- id: review
  kind: gate
  reject_to: work
  auto_review: {id: check, kind: agent, harness: fake, prompt: Review it.}
"""

TASK = "work.main.impl"
LAUNCH = executor.LaunchContext(repo_entry=None)
ME = (os.getpid(), psutil.Process().create_time())
#: The bundled harnesses and the example ACP entries (`claude-acp`, `opencode-acp`).
HARNESSES = harness.load(Path(__file__).resolve().parents[1] / "fixtures")


async def _item(item_on, *, status="paused", chain=CHAIN, session="paused", worktree=True):
    """A stopped item on `chain`, its worktree a real git worktree on the item's branch."""
    it = await item_on(chain, "work", status=status)
    if session is not None:
        await it.session("s0", TASK, session)
    if worktree:
        git(it.repo, "worktree", "add", "-q", "-b", store.branch_for(it.row()), str(it.worktree))
    return it


def _log_init(it, sid, provider_id):
    log = it.run_dirs.logs / f"{sid}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(json.dumps({"type": "system", "subtype": "init", "session_id": provider_id}))


def _log_acp_session(it, sid, provider_id):
    """An ACP client log whose `session` event names the agent's session id."""
    log = it.run_dirs.logs / f"{sid}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(acp_log.event("session", session_id=provider_id) + "\n")


async def _on_harness(it, name):
    await it.database.write(lambda c: c.execute("UPDATE worker_sessions SET harness = ?", (name,)))


def _in_place_harnesses():
    """The shipped set with `claude` made an agent that cannot fork."""
    base = harness.load(None)
    h = base.valid["claude"]
    i = dataclasses.replace(
        h.interactive,
        fork=False,
        lookup=None,
        session_file=None,
        session_id=None,
        resume=dataclasses.replace(h.interactive.resume, argv=("--resume", "{value}")),
    )
    return dataclasses.replace(
        base, valid={**base.valid, "claude": dataclasses.replace(h, interactive=i)}
    )


def _prepare(it, *, pid_of=ME, starting=(), walk_running=False, harnesses=None):
    return takeover.prepare(
        it.database,
        it.run_dirs,
        it.row(),
        harnesses or HARNESSES,
        launch=LAUNCH,
        pid=pid_of[0],
        pid_start=pid_of[1],
        starting=set(starting),
        walk_running=walk_running,
    )


def _lock(it):
    return it.database.read(lambda c: store.takeover_lock(c, it.id))


async def _sandboxed(it, monkeypatch):
    monkeypatch.setattr(dispatch, "item_sandbox", lambda row, launch: {"kind": "docker"})


async def _remote(it, monkeypatch):
    await it.database.write(lambda c: c.execute("UPDATE worker_sessions SET runner = 'box'"))


async def _no_session(it, monkeypatch):
    await it.database.write(lambda c: c.execute("DELETE FROM worker_sessions"))


async def _gemini(it, monkeypatch):
    await _on_harness(it, "gemini")


async def _opencode_acp(it, monkeypatch):
    await _on_harness(it, "opencode-acp")


async def _no_worktree(it, monkeypatch):
    shutil.rmtree(it.worktree)


async def _taken(it, monkeypatch):
    await it.database.write(
        lambda c: store.take_takeover_lock(
            c,
            it.id,
            pid=ME[0],
            pid_start=ME[1],
            session_id="U0",
            resumed_from=None,
            branch="b",
            tip="t",
        )
    )


async def _worker_alive(it, monkeypatch):
    await it.session("s1", TASK, running=ME)


async def _only_the_judge_ran(it, monkeypatch):
    # A judge's (or a gate reviewer's) session sits on the node but in no step.
    await _no_session(it, monkeypatch)
    await it.session("j1", "work.fix_loop.judge", "done")


async def _at_a_reviewed_gate(it, monkeypatch):
    # The gate's agent review ran last; the gate itself has no step.
    await it.database.write(lambda c: store.enter_node(c, it.id, "review"))
    await it.session("r1", "review.auto_review", "done")


async def _escalating(it, monkeypatch):
    await it.session("e1", "escalation", running=(1, 0.0))


@pytest.mark.parametrize(
    ("setup", "kwargs", "chain", "status", "message"),
    [
        pytest.param(
            None,
            {},
            CHAIN,
            "active",
            "work item is active; takeover needs paused or needs_human",
            id="wrong-status",
        ),
        pytest.param(
            _sandboxed,
            {},
            CHAIN,
            "paused",
            "doesn't support sandboxed items yet \\(docker\\)",
            id="sandboxed",
        ),
        pytest.param(
            _remote,
            {},
            CHAIN,
            "paused",
            "this step ran on box; takeover needs a local worktree",
            id="remote",
        ),
        pytest.param(
            _no_session,
            {},
            CHAIN,
            "paused",
            "nothing has run on this step yet; resume it instead",
            id="no-session",
        ),
        pytest.param(
            _only_the_judge_ran,
            {},
            JUDGED,
            "needs_human",
            "nothing has run on this step yet; resume it instead",
            id="only-the-judge-ran",
        ),
        pytest.param(
            _at_a_reviewed_gate,
            {},
            GATED,
            "needs_human",
            "nothing has run on this step yet; resume it instead",
            id="at-a-reviewed-gate",
        ),
        pytest.param(
            _gemini,
            {},
            CHAIN,
            "paused",
            "takeover isn't supported for gemini yet: its harness file declares no `interactive:`",
            id="no-interactive-block",
        ),
        pytest.param(
            _opencode_acp,
            {},
            CHAIN,
            "paused",
            "takeover isn't supported for opencode-acp yet: its harness file declares no",
            id="acp-without-interactive",
        ),
        pytest.param(
            None,
            {},
            TWO_TASKS,
            "paused",
            r"this step has several tasks \(work.main.impl, work.main.docs\)",
            id="several-tasks",
        ),
        pytest.param(
            _no_worktree,
            {},
            CHAIN,
            "paused",
            "worktree is not on disk",
            id="no-worktree",
        ),
        pytest.param(
            _taken, {}, CHAIN, "paused", "a person has this item's session open", id="already-live"
        ),
        pytest.param(
            _worker_alive, {}, CHAIN, "paused", "last session is still stopping", id="live-worker"
        ),
        pytest.param(
            None,
            {"walk_running": True},
            CHAIN,
            "paused",
            "last session is still stopping",
            id="walk-running",
        ),
        pytest.param(
            None,
            {"starting": {"w1"}},
            CHAIN,
            "paused",
            "last session is still stopping",
            id="start-queue",
        ),
        pytest.param(
            _escalating,
            {},
            CHAIN,
            "paused",
            "an escalation is running on this item",
            id="escalation",
        ),
    ],
)
async def test_prepare_refuses(item_on, monkeypatch, setup, kwargs, chain, status, message):
    it = await _item(item_on, status=status, chain=chain)
    if setup is not None:
        await setup(it, monkeypatch)
    before = _lock(it)

    with pytest.raises(takeover.TakeoverRefused, match=message):
        await _prepare(it, **kwargs)

    # Nothing was taken, and the status is the one it had.
    after = _lock(it)
    assert (after and after["takeover_session_id"]) == (before and before["takeover_session_id"])
    assert it.status() == status
    assert not it.events("takeover_started")


@pytest.mark.parametrize(
    ("status", "setup", "message"),
    [
        ("active", None, "the checkout is in use by the parser; try"),
        # Neither a status nor a session row says a person holds it: the lock does.
        ("paused", _taken, "the checkout is in use by the parser, which a person has taken over"),
    ],
    ids=["its-agent-works", "a-person-took-it-over"],
)
async def test_prepare_refuses_a_checkout_another_item_uses(item_on, status, setup, message):
    """Two in-place items share one checkout: a person's session and the other
    item's agent, or another person's session, would edit one folder at once."""
    other = await item_on(
        CHAIN, "work", wid="a", target=IN_PLACE, status=status, title="the parser"
    )
    if setup is not None:
        await setup(other, None)
    it = await item_on(CHAIN, "work", wid="b", target=IN_PLACE, status="paused")
    await it.session("s0", TASK, "paused")

    with pytest.raises(takeover.TakeoverRefused, match=message):
        await _prepare(it)

    assert _lock(it) is None
    assert not it.events("takeover_started")


async def test_a_takeover_lock_round_trips_and_its_session_lands_on_the_worker_row(item_on):
    it = await _item(item_on)
    db = it.database
    assert _lock(it) is None

    await db.write(
        lambda c: store.take_takeover_lock(
            c,
            it.id,
            pid=42,
            pid_start=1.5,
            session_id="U",
            provider_id="P",
            in_place=True,
            resumed_from="s0",
            branch="kraft/x",
            tip="abc",
        )
    )

    lock = _lock(it)
    assert (lock["takeover_provider_id"], lock["takeover_in_place"]) == ("P", 1)
    assert (lock["takeover_pid"], lock["takeover_pid_start"], lock["takeover_session_id"]) == (
        42,
        1.5,
        "U",
    )
    assert (lock["takeover_resumed_from"], lock["takeover_branch"], lock["takeover_tip"]) == (
        "s0",
        "kraft/x",
        "abc",
    )
    assert lock["takeover_started_at"]
    await db.write(lambda c: store.clear_takeover_lock(c, it.id))
    assert _lock(it) is None
    cleared = it.database.read(
        lambda c: c.execute(
            "SELECT takeover_provider_id, takeover_in_place, takeover_agent_starting, "
            "takeover_agent_pid, takeover_agent_pid_start FROM work_items WHERE id = ?",
            (it.id,),
        ).fetchone()
    )
    assert tuple(cleared) == (None,) * 5
    # The call shape of the callers that name neither: a new lock is never NULL in the flag.
    await db.write(
        lambda c: store.take_takeover_lock(
            c, it.id, pid=42, pid_start=1.5, session_id="U", resumed_from=None, branch="b", tip="t"
        )
    )
    lock = _lock(it)
    assert (lock["takeover_provider_id"], lock["takeover_in_place"]) == (None, 0)


async def test_the_agents_marker_and_pid_land_only_on_the_lock_that_took_them(item_on):
    it = await _item(item_on)
    db = it.database
    await db.write(
        lambda c: store.take_takeover_lock(
            c,
            it.id,
            pid=42,
            pid_start=1.5,
            session_id="U",
            provider_id=None,
            in_place=False,
            resumed_from=None,
            branch="b",
            tip="t",
        )
    )

    assert await db.write(lambda c: store.mark_takeover_agent_starting(c, it.id, "U")) is True
    assert await db.write(lambda c: store.mark_takeover_agent_starting(c, it.id, "OTHER")) is False
    assert (
        await db.write(lambda c: store.set_takeover_agent_pid(c, it.id, "U", pid=7, pid_start=2.5))
        is True
    )
    assert (
        await db.write(
            lambda c: store.set_takeover_agent_pid(c, it.id, "OTHER", pid=8, pid_start=3.5)
        )
        is False
    )
    lock = _lock(it)
    assert (lock["takeover_agent_starting"], lock["takeover_agent_pid"]) == (1, 7)
    assert lock["takeover_agent_pid_start"] == 2.5

    await db.write(lambda c: store.clear_takeover_lock(c, it.id))
    # A late write finds no lock with that token: it lands nowhere.
    assert await db.write(lambda c: store.mark_takeover_agent_starting(c, it.id, "U")) is False

    await db.write(lambda c: store.set_cli_session_id(c, it.id, "s0", "U"))
    assert it.sessions()[0]["cli_session_id"] == "U"


async def test_prepare_forks_the_paused_session(item_on):
    it = await _item(item_on)
    _log_init(it, "s0", "X")

    prepared = await _prepare(it)

    assert prepared.argv[:3] == ["claude", "--resume", "X"]
    assert prepared.argv[-2:] == ["--session-id", prepared.session_id]
    assert prepared.resumed_from == "s0"
    assert (prepared.in_place, prepared.agent, prepared.env) == (False, "Claude Code", {})
    assert prepared.cwd == str(it.worktree)
    lock = _lock(it)
    assert (lock["takeover_pid"], lock["takeover_session_id"]) == (ME[0], prepared.session_id)
    assert lock["takeover_resumed_from"] == "s0"
    assert lock["takeover_provider_id"] == prepared.session_id
    assert lock["takeover_in_place"] == 0
    assert it.events("takeover_started")[0]["payload"] == {
        "session_id": prepared.session_id,
        "resumed_from": "s0",
    }
    assert it.status() == "paused"


async def test_prepare_forks_an_acp_session_in_the_agents_own_cli(item_on):
    """The ACP session id Kraft's client logged is what the person's `claude` resumes: the
    bridge's ACP session id is Claude Code's own."""
    it = await _item(item_on)
    await _on_harness(it, "claude-acp")
    _log_acp_session(it, "s0", "X")

    prepared = await _prepare(it)

    assert prepared.argv == [
        "claude",
        "--resume",
        "X",
        "--fork-session",
        "--session-id",
        prepared.session_id,
    ]
    assert prepared.resumed_from == "s0"
    assert prepared.cwd == str(it.worktree)


async def test_prepare_continues_the_workers_session_in_place_when_the_agent_cannot_fork(item_on):
    it = await _item(item_on)
    _log_init(it, "s0", "X")

    prepared = await _prepare(it, harnesses=_in_place_harnesses())

    assert prepared.argv == ["claude", "--resume", "X"]  # the worker's own id, no new one named
    assert (prepared.in_place, prepared.resumed_from) == (True, "s0")
    lock = _lock(it)
    assert (lock["takeover_in_place"], lock["takeover_provider_id"]) == (1, "X")
    assert lock["takeover_session_id"] != "X"  # the token is Kraft's own, not the provider's


async def test_prepare_of_an_in_place_agent_with_nothing_to_resume_starts_fresh(item_on):
    it = await _item(item_on, status="needs_human", session="failed")
    _log_init(it, "s0", "X")

    prepared = await _prepare(it, harnesses=_in_place_harnesses())

    assert prepared.argv == ["claude"] and prepared.resumed_from is None
    lock = _lock(it)
    assert (lock["takeover_in_place"], lock["takeover_provider_id"]) == (1, None)


async def test_prepare_starts_fresh_when_nothing_is_resumable(item_on):
    it = await _item(item_on, status="needs_human", session="failed")
    _log_init(it, "s0", "X")

    prepared = await _prepare(it)

    assert prepared.resumed_from is None
    assert "--resume" not in prepared.argv
    assert prepared.argv == ["claude", "--session-id", prepared.session_id]
    assert _lock(it)["takeover_resumed_from"] is None


async def test_only_one_of_two_concurrent_prepares_wins(item_on):
    it = await _item(item_on)

    results = await asyncio.gather(_prepare(it), _prepare(it), return_exceptions=True)

    won = [r for r in results if isinstance(r, takeover.Prepared)]
    refused = [r for r in results if isinstance(r, takeover.TakeoverRefused)]
    assert (len(won), len(refused)) == (1, 1)
    assert _lock(it)["takeover_session_id"] == won[0].session_id


async def test_live_releases_a_stale_lock(item_on):
    """The CLI was killed hard: the next check finds its pid gone and frees the item."""
    it = await _item(item_on)
    await _prepare(it, pid_of=dead_pid())
    assert _lock(it) is not None

    assert await takeover.live(it.database, it.run_dirs, it.id, HARNESSES) is None

    assert _lock(it) is None
    assert it.events("takeover_ended")
    # The item is free to be taken over again.
    assert await _prepare(it)


async def test_live_keeps_a_lock_whose_cli_is_running(item_on):
    it = await _item(item_on)
    await _prepare(it)

    assert await takeover.live(it.database, it.run_dirs, it.id, HARNESSES) is not None
    assert _lock(it) is not None


def _agent(it, *, pid_of=None, starting=True):
    """What the CLI writes: the marker, then (when `pid_of`) the agent's pid."""
    token = _lock(it)["takeover_session_id"]

    def write(conn):
        if starting:
            store.mark_takeover_agent_starting(conn, it.id, token)
        if pid_of is not None:
            store.set_takeover_agent_pid(conn, it.id, token, pid=pid_of[0], pid_start=pid_of[1])

    return it.database.write(write)


@pytest.mark.parametrize(
    ("agent", "kept"),
    [
        pytest.param({"pid_of": ME}, True, id="agent-outlives-the-cli"),
        pytest.param({}, True, id="agent-may-be-starting"),  # marker only: the CLI died early
        pytest.param({"pid_of": dead_pid()}, False, id="cli-and-agent-both-gone"),
    ],
)
async def test_live_sweeps_a_lock_only_when_the_cli_and_the_agent_are_gone(item_on, agent, kept):
    it = await _item(item_on)
    await _prepare(it, pid_of=dead_pid())
    await _agent(it, **agent)

    got = await takeover.live(it.database, it.run_dirs, it.id, harness.load(None))

    assert (got is not None) is kept
    assert (_lock(it) is not None) is kept
    assert bool(it.events("takeover_ended")) is not kept
    if kept and "pid_of" not in agent:
        # Only the person's explicit release frees a lock whose agent may be starting.
        await takeover.release(it.database, it.run_dirs, it.id, harness.load(None))
        assert _lock(it) is None


async def test_live_keeps_the_lock_when_an_agent_starts_between_its_read_and_the_release(
    item_on, monkeypatch
):
    """The sweep's pre-read sees nothing running; the release then refuses: the race
    must not escape the start queue's sweep."""
    it = await _item(item_on)
    await _prepare(it, pid_of=dead_pid())

    async def refuse(*_a, **_k):
        raise takeover.TakeoverRefused("the agent is still running")

    monkeypatch.setattr(takeover, "release", refuse)

    got = await takeover.live(it.database, it.run_dirs, it.id, harness.load(None))

    assert got is not None
    assert _lock(it) is not None


@pytest.mark.parametrize(
    ("resumed", "written", "agent", "recorded", "on"),
    [
        pytest.param(True, True, "exited", True, "claude", id="forked-and-written"),
        pytest.param(True, False, "exited", False, "claude", id="forked-but-quit-before-a-turn"),
        pytest.param(False, True, "exited", False, "claude", id="fresh"),
        # No pid, so no proof the agent ran: the session file under the fresh token is it.
        pytest.param(
            True, True, "marker-only", True, "claude", id="forked-agent-pid-never-written"
        ),
        pytest.param(True, False, "marker-only", False, "claude", id="forked-agent-never-started"),
        pytest.param(True, True, "exited", True, "claude-acp", id="acp-forked-and-written"),
    ],
)
async def test_release_records(
    item_on, tmp_path, monkeypatch, resumed, written, agent, recorded, on
):
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    it = await _item(
        item_on,
        status="paused" if resumed else "needs_human",
        session="paused" if resumed else "failed",
    )
    if on == "claude":
        _log_init(it, "s0", "X")
    else:
        await _on_harness(it, on)
        _log_acp_session(it, "s0", "X")
    prepared = await _prepare(it)
    await _agent(it, pid_of=dead_pid() if agent == "exited" else None)
    if written:
        write(home, f".claude/projects/some-folder/{prepared.session_id}.jsonl", "{}\n")

    released = await takeover.release(it.database, it.run_dirs, it.id, HARNESSES)

    assert released.recorded is recorded
    assert released.session_id == (prepared.session_id if recorded else None)
    assert released.in_place is False
    assert released.status == it.status()
    row = it.sessions()[0]
    assert row["cli_session_id"] == (prepared.session_id if recorded else None)
    assert _lock(it) is None
    assert it.events("takeover_ended")[0]["payload"] == {
        "recorded": recorded,
        "warnings": [],
        "in_place": False,
        "session_id": prepared.session_id if recorded else None,
    }


async def test_release_of_an_in_place_takeover_records_the_workers_own_session_and_the_note_fires(
    item_on,
):
    it = await _item(item_on)
    _log_init(it, "s0", "X")
    prepared = await _prepare(it, harnesses=_in_place_harnesses())
    await _agent(it, pid_of=dead_pid())
    assert prepared.session_id != "X"  # the token and the provider id differ

    released = await takeover.release(it.database, it.run_dirs, it.id, _in_place_harnesses())

    assert (released.recorded, released.in_place, released.session_id) == (True, True, "X")
    assert it.sessions()[0]["cli_session_id"] == "X"
    assert it.events("takeover_ended")[0]["payload"]["session_id"] == "X"
    # A later resume continues that session and is told a person worked there.
    row = it.row()
    node = takeover._find_node(store.materialized_chain_of(row).chain.nodes, "work")
    _, tasks = takeover._latest_agent_session(it.database, row, node)
    resumed = dispatch._resumable_session(
        it.database, it.id, node, tasks[TASK], harness.load(None).valid["claude"]
    )
    assert (resumed.session_id, resumed.provider_id, resumed.taken_over) == ("s0", "X", True)


async def test_a_lock_taken_before_the_upgrade_is_released_as_v1_did(
    item_on, tmp_path, monkeypatch
):
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    it = await _item(item_on)
    _log_init(it, "s0", "X")
    prepared = await _prepare(it)
    # What v1 left: no in-place flag, no provider id, no agent process.
    await it.database.write(
        lambda c: c.execute(
            "UPDATE work_items SET takeover_in_place = NULL, takeover_provider_id = NULL "
            "WHERE id = ?",
            (it.id,),
        )
    )
    write(home, f".claude/projects/some-folder/{prepared.session_id}.jsonl", "{}\n")

    released = await takeover.release(it.database, it.run_dirs, it.id, harness.load(None))

    assert released.recorded is True
    assert it.sessions()[0]["cli_session_id"] == prepared.session_id


async def test_a_lock_taken_since_the_upgrade_looks_up_its_provider_id_not_its_token(
    item_on, tmp_path, monkeypatch
):
    """`takeover_in_place` 0 is not legacy: the lookup uses the provider id, so a file under
    the token proves nothing (a mutant treating `not in_place` as legacy finds it)."""
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    it = await _item(item_on)
    _log_init(it, "s0", "X")
    prepared = await _prepare(it)
    await _agent(it, pid_of=dead_pid())  # the agent ran, and has exited
    await it.database.write(
        lambda c: c.execute(
            "UPDATE work_items SET takeover_provider_id = 'P' WHERE id = ?", (it.id,)
        )
    )  # in_place stays 0: a new fork lock whose provider id is not the token
    write(home, f".claude/projects/some-folder/{prepared.session_id}.jsonl", "{}\n")

    released = await takeover.release(it.database, it.run_dirs, it.id, harness.load(None))

    assert (released.recorded, released.session_id, released.in_place) == (False, None, False)
    assert it.sessions()[0]["cli_session_id"] is None
    assert _lock(it) is None


async def test_release_refuses_while_the_agent_runs(item_on):
    it = await _item(item_on)
    await _prepare(it, pid_of=dead_pid())
    await _agent(it, pid_of=ME)  # still running

    with pytest.raises(takeover.TakeoverRefused, match="agent is still running"):
        await takeover.release(it.database, it.run_dirs, it.id, harness.load(None))

    assert _lock(it) is not None
    assert not it.events("takeover_ended")


async def test_release_refuses_an_agent_that_starts_between_its_read_and_the_write(
    item_on, monkeypatch
):
    """The second `agent_live` check, inside the write that clears the lock: the pre-read
    sees a marker and no pid; the pid lands before `end` runs."""
    it = await _item(item_on)
    await _prepare(it, pid_of=dead_pid())
    await _agent(it)  # marker only: the pre-read finds no running agent
    token = _lock(it)["takeover_session_id"]
    real_write = it.database.write

    async def racing_write(fn):
        if fn.__name__ == "end":  # the agent starts after release's pre-read
            await real_write(
                lambda c: store.set_takeover_agent_pid(c, it.id, token, pid=ME[0], pid_start=ME[1])
            )
        return await real_write(fn)

    monkeypatch.setattr(it.database, "write", racing_write)

    with pytest.raises(takeover.TakeoverRefused, match="agent is still running"):
        await takeover.release(it.database, it.run_dirs, it.id, harness.load(None))

    assert _lock(it) is not None
    assert not it.events("takeover_ended")


def _uncommit(it):
    write(it.worktree, "scratch.txt", "left behind\n")


def _switch(it):
    git(it.worktree, "checkout", "-q", "-b", "other")


def _rewrite(it):
    git(it.worktree, "commit", "-q", "--amend", "--allow-empty", "-m", "rewritten")


@pytest.mark.parametrize(
    ("change", "warning"),
    [
        pytest.param(_uncommit, "uncommitted changes in the worktree", id="uncommitted"),
        pytest.param(_switch, "HEAD is not on ", id="other-branch"),
        pytest.param(_rewrite, "history was rewritten since the takeover started", id="rewritten"),
    ],
)
async def test_release_warns(item_on, change, warning):
    it = await _item(item_on)
    await _prepare(it)
    change(it)

    released = await takeover.release(it.database, it.run_dirs, it.id, HARNESSES)

    assert len(released.warnings) == 1
    assert released.warnings[0].startswith(warning)


async def test_release_of_a_clean_return_warns_of_nothing(item_on):
    it = await _item(item_on)
    await _prepare(it)
    git(it.worktree, "commit", "-q", "--allow-empty", "-m", "person's work")

    released = await takeover.release(it.database, it.run_dirs, it.id, HARNESSES)

    assert released.warnings == []


@pytest.fixture
def utc_plus_three():
    """The machine's local zone pinned to UTC+3, so a UTC time reads differently."""
    old = os.environ.get("TZ")
    os.environ["TZ"] = "Etc/GMT-3"  # POSIX: the sign is inverted
    time.tzset()
    yield
    if old is None:
        del os.environ["TZ"]
    else:
        os.environ["TZ"] = old
    time.tzset()


NOW = datetime(2026, 11, 27, 18, 0, tzinfo=timezone(timedelta(hours=3)))


@pytest.mark.parametrize(
    ("iso", "want"),
    [
        pytest.param("2026-11-27T14:02:00+03:00", "14:02", id="today"),
        pytest.param("2026-11-26T14:02:00+03:00", "2026-11-26 14:02", id="yesterday"),
        pytest.param("2026-11-27T11:02:00+00:00", "14:02", id="utc-input"),
    ],
)
def test_since_text(utc_plus_three, iso, want):
    assert takeover.since_text(iso, now=NOW) == want


@pytest.mark.parametrize(
    ("started", "want"),
    [("2026-11-26T11:02:00+00:00", "2026-11-26 14:02"), (None, "earlier")],
    ids=["an-earlier-day-in-local-time", "no-start-recorded"],
)
def test_the_refusal_says_since_when_in_local_time(utc_plus_three, started, want):
    assert takeover.since({"takeover_started_at": started}) == want


def _row(cli=(None, None), *, agent=(None, None), starting=None):
    return {
        "takeover_pid": cli[0],
        "takeover_pid_start": cli[1],
        "takeover_agent_pid": agent[0],
        "takeover_agent_pid_start": agent[1],
        "takeover_agent_starting": starting,
    }


@pytest.mark.parametrize(
    ("row", "want"),
    [
        pytest.param(_row(), False, id="no-lock"),
        pytest.param(_row(ME), True, id="this-process"),
        pytest.param(_row(dead_pid()), False, id="dead-pid"),
        pytest.param(_row(dead_pid(), agent=ME, starting=1), True, id="agent-outlives-the-cli"),
        pytest.param(_row(dead_pid(), starting=1), True, id="agent-may-be-starting"),
        pytest.param(
            _row(dead_pid(), agent=dead_pid(), starting=1), False, id="cli-and-agent-both-gone"
        ),
    ],
)
def test_lock_live(row, want):
    assert takeover.lock_live(row) is want
