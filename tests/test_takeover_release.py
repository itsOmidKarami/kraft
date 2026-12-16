"""`kraft.takeover`: what frees a lock (a dead CLI, a release) and what a release records
and warns of."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta, timezone

import pytest
from support.harness import git, write
from support.pidfile import dead_pid
from support.takeover import (
    HARNESSES,
    ME,
    TASK,
    _gated_item,
    _in_place_harnesses,
    _item,
    _lock,
    _log_acp_session,
    _log_codex_thread,
    _log_init,
    _on_harness,
    _prepare,
    fixture_utc_plus_three,  # noqa: F401 -- the `utc_plus_three` fixture
)

from kraft import executor, harness, store, takeover
from kraft.executor import dispatch, walk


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
        pytest.param(True, True, "exited", True, "pi-acp", id="pi-acp-forked-and-written"),
        pytest.param(True, False, "exited", False, "pi-acp", id="pi-acp-quit-before-a-turn"),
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
    if written and on == "pi-acp":  # Pi names its file <time>_<id>.jsonl, under the folder's slug
        write(
            home,
            f".pi/agent/sessions/--work--/2026-12-07T16-39-26-812Z_{prepared.session_id}.jsonl",
            "{}\n",
        )
    elif written:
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


def _fork_rollout(home, worktree, *, sid, forked_from="X", at):
    """A rollout `codex fork` wrote, first line `session_meta`. `at` is its stamp.

    The stamp is written to millisecond precision, so callers pass a moment just after
    the lock (`_after_lock`): inside the lookup's window, never rounded below the lock."""
    stamp = at.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    day = at.astimezone().strftime("%Y/%m/%d")
    meta = {"id": sid, "timestamp": stamp, "cwd": str(worktree), "forked_from_id": forked_from}
    line = json.dumps({"type": "session_meta", "payload": meta})
    write(home, f".codex/sessions/{day}/rollout-{sid}.jsonl", line + "\n")


def _after_lock(it):
    """A moment inside the window: 2 ms after the lock `prepare` took."""
    return datetime.fromisoformat(_lock(it)["takeover_started_at"]) + timedelta(milliseconds=2)


@pytest.mark.parametrize(
    ("forks", "recorded", "note"),
    [
        pytest.param(["F1"], "F1", None, id="one-fork-found"),
        pytest.param([], None, "as soon as it opens", id="closed-before-codex-wrote-a-file"),
        pytest.param(["F1", "F2"], None, "more than one", id="two-forks"),
    ],
)
async def test_release_records_the_codex_fork_its_rollout_names(
    item_on, tmp_path, monkeypatch, forks, recorded, note
):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    it = await _item(item_on)
    await _on_harness(it, "codex")
    _log_codex_thread(it, "s0", "X")  # the log only: cli_session_id stays NULL, as for any worker
    assert it.sessions()[0]["cli_session_id"] is None
    await _prepare(it)
    await _agent(it, pid_of=dead_pid())  # the agent ran and has exited
    for sid in forks:
        _fork_rollout(tmp_path / "home", it.worktree, sid=sid, at=_after_lock(it))

    released = await takeover.release(it.database, it.run_dirs, it.id, HARNESSES)

    assert (released.recorded, released.session_id, released.in_place) == (
        recorded is not None,
        recorded,
        False,
    )
    assert it.sessions()[0]["cli_session_id"] == recorded
    assert (note is None) == (released.warnings == [])
    assert note is None or note in released.warnings[0]
    assert it.events("takeover_ended")[0]["payload"]["session_id"] == recorded
    assert _lock(it) is None


@pytest.mark.parametrize(
    "starting",
    [
        pytest.param(True, id="spawn-failed-after-the-starting-marker"),
        pytest.param(False, id="cli-never-got-as-far-as-the-marker"),
    ],
)
async def test_release_of_a_codex_takeover_whose_agent_never_started_says_so(
    item_on, tmp_path, monkeypatch, starting
):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    it = await _item(item_on)
    await _on_harness(it, "codex")
    _log_codex_thread(it, "s0", "X")
    await _prepare(it)
    if starting:
        await _agent(it)  # the marker, but no pid: the spawn failed
    assert _lock(it)["takeover_agent_pid"] is None

    released = await takeover.release(it.database, it.run_dirs, it.id, HARNESSES)

    assert (released.recorded, released.session_id) == (False, None)
    assert len(released.warnings) == 1
    assert "did not start" in released.warnings[0]
    assert "as soon as it opens" not in released.warnings[0]


async def _released_codex_fork(it, home):
    """Take over a Codex item whose worker session is X, find fork F1, and release."""
    await _on_harness(it, "codex")
    _log_codex_thread(it, "s0", "X")
    await _prepare(it)
    await _agent(it, pid_of=dead_pid())
    _fork_rollout(home, it.worktree, sid="F1", at=_after_lock(it))
    return await takeover.release(it.database, it.run_dirs, it.id, HARNESSES)


async def test_a_resume_after_a_codex_takeover_continues_the_fork(item_on, tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    it = await _item(item_on)
    await _released_codex_fork(it, home)

    row = it.row()
    node = takeover._find_node(store.materialized_chain_of(row).chain.nodes, "work")
    _, tasks = takeover._latest_agent_session(it.database, row, node)
    resumed = dispatch._resumable_session(
        it.database, it.id, node, tasks[TASK], harness.load(None).valid["codex"]
    )

    assert (resumed.session_id, resumed.provider_id, resumed.taken_over) == ("s0", "F1", True)


async def test_a_second_codex_takeover_forks_the_first_fork_and_finds_the_second(
    item_on, tmp_path, monkeypatch
):
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    it = await _item(item_on)
    first = await _released_codex_fork(it, home)
    assert first.session_id == "F1"

    prepared = await _prepare(it)
    await _agent(it, pid_of=dead_pid())
    # The first takeover's rollout (forked from X) stays on disk and must not match.
    _fork_rollout(home, it.worktree, sid="F2", forked_from="F1", at=_after_lock(it))
    released = await takeover.release(it.database, it.run_dirs, it.id, HARNESSES)

    assert prepared.argv == ["codex", "fork", "F1"]
    assert released.session_id == "F2"
    assert it.sessions()[0]["cli_session_id"] == "F2"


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


async def test_release_removes_the_private_config_and_never_follows_its_link(item_on):
    it = await _item(item_on)
    await _on_harness(it, "cursor")
    _log_init(it, "s0", "X")
    prepared = await _prepare(it)
    shared_chat = it.run_dirs.base / "harness-config" / "cursor" / "chats" / "keep.txt"
    shared_chat.write_text("a worker's chat")
    await _agent(it, pid_of=dead_pid())

    await takeover.release(it.database, it.run_dirs, it.id, HARNESSES)

    assert not (
        it.run_dirs.base / "items" / it.id / "takeover-config" / prepared.session_id
    ).exists()
    assert shared_chat.read_text() == "a worker's chat"  # the link was removed, not followed


async def test_a_stale_release_removes_its_own_private_config_and_leaves_a_newer_takeovers(
    item_on,
):
    it = await _item(item_on)
    await _on_harness(it, "cursor")
    _log_init(it, "s0", "X")
    a = await _prepare(it)
    root = it.run_dirs.base / "items" / it.id / "takeover-config"
    await _agent(it, pid_of=dead_pid())

    class RaceBeforeEnd:
        """Hands the real database over, but first lets takeover B start and take the
        lock in the gap between release reading A's lock and committing its `end`."""

        def __init__(self, db):
            self.db = db
            self.raced = False

        def read(self, fn):
            return self.db.read(fn)

        async def write(self, fn):
            if fn.__name__ == "end" and not self.raced:
                self.raced = True
                await self.db.write(
                    lambda c: store.clear_takeover_lock(c, it.id)
                )  # A force-cleared
                self.b = await _prepare(it)  # B takes the lock and makes its own folder
            return await self.db.write(fn)

    racing = RaceBeforeEnd(it.database)
    await takeover.release(racing, it.run_dirs, it.id, HARNESSES)  # A's release, A's stale token

    assert racing.b.session_id != a.session_id
    assert [p.name for p in root.iterdir()] == [racing.b.session_id]  # B's survives, A's is gone
    assert (root / racing.b.session_id / "cli-config.json").is_file()


def _reason(wid, path="work.tidy"):
    return (
        f"takeover ended; your commits aren't verified yet: `kraft item retry {wid} --path {path}`"
    )


def _do(it, act):
    """What the person did in the worktree before they left."""
    if act == "gone":
        git(it.worktree, "branch", "-m", "renamed-by-the-person")
    elif act in ("commit", "dirty"):
        git(it.worktree, "commit", "-q", "--allow-empty", "-m", "person's work")
    if act == "dirty":
        write(it.worktree, "scratch.txt", "left behind\n")


async def _leave(it, via):
    """The takeover ends: the CLI's `DELETE`, or the next check finding the lock stale."""
    if via == "delete":
        return await takeover.release(it.database, it.run_dirs, it.id, HARNESSES)
    assert await takeover.live(it.database, it.run_dirs, it.id, HARNESSES) is None


@pytest.mark.parametrize(
    ("stop", "act", "via"),
    [
        pytest.param("pending", "commit", "delete", id="moved-delete"),
        pytest.param("pending", "commit", "stale-lock", id="moved-stale-lock"),
        pytest.param("pending", "none", "delete", id="unchanged-delete"),
        pytest.param("pending", "none", "stale-lock", id="unchanged-stale-lock"),
        pytest.param("cap-stop", "commit", "delete", id="cap-stop-moved"),
        pytest.param("takeover-stop", "commit", "delete", id="takeover-stop-moved"),
        pytest.param("pending", "gone", "delete", id="branch-gone"),
        pytest.param("pending", "dirty", "delete", id="moved-with-dirty-files"),
    ],
)
async def test_release_at_a_gate(item_on, monkeypatch, stop, act, via):
    it = await _gated_item(item_on, stop)
    before = it.row()
    await _prepare(it, pid_of=dead_pid() if via == "stale-lock" else ME)
    _do(it, act)
    writes = []
    real = it.database.write

    async def counting(fn, *a, **kw):
        writes.append(fn)
        return await real(fn, *a, **kw)

    monkeypatch.setattr(it.database, "write", counting)

    released = await _leave(it, via)

    moved = act != "none"
    assert _lock(it) is None
    superseded = [e["payload"] for e in it.events("gate_superseded")]
    assert superseded == (
        [{"gate": "review", "by": "takeover"}] if moved and stop == "pending" else []
    )
    row = it.row()
    ended = it.events("takeover_ended")[-1]["payload"]
    assert ended["outcome"] == ("moved" if moved else "unchanged")
    assert (ended["handback"], ended["handback_node"]) == ("work.tidy", "work")
    assert ended["tip"] == (
        ""
        if act == "gone"
        else git(it.worktree, "rev-parse", f"refs/heads/{store.branch_for(row)}")
    )
    assert ended["dirty"] == (["scratch.txt"] if act == "dirty" else [])
    if moved:
        assert (row["status"], row["stop_kind"]) == ("needs_human", "takeover")
        assert it.events("work_item_needs_human")[-1]["payload"]["reason"] == _reason(it.id)
        assert "stuck" not in it.events("work_item_needs_human")[-1]["payload"]
    else:
        assert (row["status"], row["stop_kind"]) == (before["status"], before["stop_kind"])
        assert not it.events("work_item_needs_human")[1:]
    assert not it.events("cap_counters_reset")
    if released is not None:
        assert (released.outcome, released.handback) == (ended["outcome"], "work.tidy")
        assert len(writes) == 1  # the gate, the stop and the record in one commit


async def test_a_failed_release_at_a_gate_writes_nothing(item_on, monkeypatch):
    it = await _gated_item(item_on, "pending")
    await _prepare(it)
    _do(it, "commit")

    def refuse(*args, **kwargs):
        raise RuntimeError("the stop could not be written")

    monkeypatch.setattr(store, "mark_needs_human", refuse)

    with pytest.raises(RuntimeError, match="could not be written"):
        await takeover.release(it.database, it.run_dirs, it.id, HARNESSES)

    assert _lock(it) is not None
    assert not it.events("gate_superseded") and not it.events("takeover_ended")
    assert it.database.read(lambda c: store.gate_waiting(c, it.id)) == "review"


async def test_release_at_a_gate_writes_nothing_while_the_agent_runs(item_on):
    it = await _gated_item(item_on, "pending")
    await _prepare(it)
    await _agent(it, pid_of=ME)
    _do(it, "commit")
    seen = len(it.events())

    with pytest.raises(takeover.TakeoverRefused, match="the agent is still running"):
        await takeover.release(it.database, it.run_dirs, it.id, HARNESSES)

    assert len(it.events()) == seen
    assert it.database.read(lambda c: store.gate_waiting(c, it.id)) == "review"
    assert _lock(it) is not None


async def test_release_at_a_gate_starts_no_run(item_on, monkeypatch):
    def started(*args, **kwargs):
        raise AssertionError("a release started a run")

    monkeypatch.setattr(executor, "retry", started, raising=False)
    monkeypatch.setattr(walk, "run", started)
    it = await _gated_item(item_on, "pending")
    await _prepare(it)
    _do(it, "commit")
    started_before = len(it.events("node_started"))

    await takeover.release(it.database, it.run_dirs, it.id, HARNESSES)

    assert it.status() == "needs_human"
    assert not it.events("cap_counters_reset")
    assert len(it.events("node_started")) == started_before


async def test_a_takeover_not_at_a_gate_releases_as_before(item_on):
    it = await _item(item_on)
    await _prepare(it)
    git(it.worktree, "commit", "-q", "--allow-empty", "-m", "person's work")

    released = await takeover.release(it.database, it.run_dirs, it.id, HARNESSES)

    assert set(it.events("takeover_ended")[-1]["payload"]) == {
        "recorded",
        "warnings",
        "in_place",
        "session_id",
    }
    assert (it.status(), released.status, released.outcome, released.handback) == (
        "paused",
        "paused",
        None,
        None,
    )
    assert not it.events("gate_superseded")


async def test_a_release_with_no_lock_changes_nothing_and_reports_no_outcome(item_on):
    it = await _item(item_on)

    released = await takeover.release(it.database, it.run_dirs, it.id, HARNESSES)

    assert released.outcome is None and released.recorded is False
    assert not it.events("takeover_ended")


async def test_a_second_takeover_after_a_moved_release_supersedes_nothing(item_on):
    """A person whose terminal crashed after committing takes over from the hand-back stop,
    commits again and leaves: no second gate_superseded, and the stop names the retry again."""
    it = await _gated_item(item_on, "pending")
    await _prepare(it)
    _do(it, "commit")
    await takeover.release(it.database, it.run_dirs, it.id, HARNESSES)
    assert it.row()["stop_kind"] == "takeover"

    again = await _prepare(it)
    _do(it, "commit")
    released = await takeover.release(it.database, it.run_dirs, it.id, HARNESSES)

    assert again.gate == "review"
    assert len(it.events("gate_superseded")) == 1
    assert (it.row()["status"], it.row()["stop_kind"]) == ("needs_human", "takeover")
    assert it.events("work_item_needs_human")[-1]["payload"]["reason"] == _reason(it.id)
    assert released.outcome == "moved"


@pytest.mark.parametrize(
    ("act", "pending"),
    [pytest.param("commit", False, id="moved"), pytest.param("none", True, id="unchanged")],
)
async def test_a_moved_release_cancels_a_rewind_to_the_node_the_person_stood_in_for(
    item_on, act, pending
):
    """A review's rewind to the target would send a later plain retry back to redo the
    person's work whenever the hand-back starts past that node."""
    it = await _gated_item(item_on, "pending")
    await it.database.write(
        lambda c: store.request_rewind(c, it.id, review_id="r1", target="work", note="n")
    )
    await _prepare(it)
    _do(it, act)

    await takeover.release(it.database, it.run_dirs, it.id, HARNESSES)

    assert (it.database.read(lambda c: store.pending_rewind(c, it.id)) is not None) == pending
