"""A person takes over a stopped item's agent session (`kraft item takeover`).

A takeover is a lock on the item's row, held by the CLI's own pid and, once it
runs, the agent's too (a killed CLI can leave the agent writing). The server
checks and takes it in one write (`prepare`), the CLI runs the agent in the
foreground on the person's terminal, and the lock is released when the CLI
exits (`release`) -- or, when the CLI was killed hard, by the next check that
finds its pid gone (`live`). No `worker_sessions` row is written: a row would
be adopted by `reattach`, counted by the local worker, stopped by every stop
loop and shown by the board, none of which is a person's terminal.

The item's status never changes while a person has it. A takeover at a review gate
(`kraft.takeover_gate`) is the one release that changes it: when the branch moved, the
release closes the gate and stops the item for the person's retry, in its one write.
"""

from __future__ import annotations

import asyncio
import sqlite3
import subprocess
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from kraft import escalate, events, item_paths, open_agents, proc_identity, store, takeover_gate
from kraft import harness as _harness
from kraft import usage as _usage
from kraft.adapters import agent as _agent
from kraft.adapters import hook_install as _hook_install
from kraft.executor import dispatch
from kraft.remote import placement
from kraft.takeover_lookup import LOOKUPS, LookupRequest
from kraft.templates.models import AgentTask
from kraft.vocab import LIVE, GateEvent, StopKind, WorkItemEvent
from kraft.vocab.sql import in_list, marks

#: A session row that names no harness was written before the column existed,
#: and is read as claude (`worker_sessions.harness`).
_DEFAULT_HARNESS = "claude"


class TakeoverRefused(ValueError):
    """The takeover cannot start; the message says why and what to do."""


@dataclass(frozen=True)
class Prepared:
    argv: list[str]
    cwd: str
    session_id: str
    #: The worker session row the takeover forks or continues, or None for a fresh session.
    resumed_from: str | None
    #: The agent can't fork: a resumed session is the worker's own, continued in place.
    in_place: bool
    #: The agent's name as the CLI says it.
    agent: str
    #: Extra environment for the person's agent (Cursor's private config folder).
    env: dict[str, str]
    #: Things a person should know before the agent starts.
    warnings: list[str]
    #: The review gate this takeover is at, or None for a takeover as before.
    gate: str | None = None
    #: The retry path after the step the person stands in for (a takeover at a gate only).
    handback: str | None = None


@dataclass(frozen=True)
class Released:
    status: str
    #: Whether the takeover's session is left on the worker's row for the next
    #: `resume` to continue.
    recorded: bool
    warnings: list[str]
    #: The takeover continued the worker's own session (the agent can't fork).
    in_place: bool
    #: The provider session id recorded on the worker's row, or None.
    session_id: str | None
    #: A takeover at a review gate only: `"moved"` when the branch's tip changed, so
    #: the item stopped for the hand-back, else `"unchanged"`. None for any other.
    outcome: str | None = None
    #: The retry path that verifies the person's commits (a takeover at a gate only).
    handback: str | None = None


#: What a person reads for each agent; an unlisted harness shows its id. Parts 3-4 add
#: their own names here.
_AGENT_NAMES = {"claude": "Claude Code", "codex": "Codex", "cursor": "Cursor"}


def agent_name(h: _harness.Harness) -> str:
    return _AGENT_NAMES.get(h.id, h.id)


def cwd_of(db, run_dirs, row) -> Path:
    """The folder the agent runs in: a workspace's root, else the item's own
    folder (its worktree, or the checkout when it runs in place)."""
    from kraft import inplace

    root = db.read(
        lambda c: c.execute(
            "SELECT repo_path FROM work_item_repos WHERE work_item_id = ? AND role = 'root'",
            (row["id"],),
        ).fetchone()
    )
    return Path(root["repo_path"]) if root else inplace.item_folder(run_dirs, row)


def _find_node(nodes, node_id: str):
    for node in nodes:
        if node.id == node_id:
            return node
        if (inner := _find_node(node.body, node_id)) is not None:
            return inner
    return None


def _latest_agent_session(db, row, node):
    """The node's most recent agent session row in one of its steps, which picks
    the task and the harness, or None when no agent task of a step has run."""
    # A step's tasks only: `node.tasks()` also yields the judge, the escalation
    # and a gate's reviewer, whose sessions aren't the step's to hand a person.
    tasks = {t.path: t for step in node.steps_in() for t in step.tasks}
    paths = [p for p, t in tasks.items() if isinstance(t.task, AgentTask)]
    if not paths:
        return None, {}
    session = db.read(
        lambda c: c.execute(
            "SELECT * FROM worker_sessions WHERE work_item_id = ? AND node_id = ? "
            f"AND hook_point IN ({marks(paths)}) ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (row["id"], node.id, *paths),
        ).fetchone()
    )
    return session, tasks


def since_text(iso: str, now: datetime | None = None) -> str:
    """When a takeover started, in this machine's local time: `HH:MM` today,
    `YYYY-MM-DD HH:MM` on an earlier day."""
    t = datetime.fromisoformat(iso).astimezone()
    today = (now or datetime.now()).astimezone().date()
    return t.strftime("%H:%M" if t.date() == today else "%Y-%m-%d %H:%M")


def since(lock) -> str:
    started = lock["takeover_started_at"]
    return since_text(started) if started else "earlier"


def agent_live(lock) -> bool:
    """Whether the agent's own process, as the CLI recorded it, is still running."""
    pid = lock["takeover_agent_pid"]
    return pid is not None and proc_identity.identity_ok(pid, lock["takeover_agent_pid_start"])


def is_held(lock) -> bool:
    """Whether a takeover lock still stands: its CLI runs, its agent runs, or the
    agent may be running although its pid was never written (the CLI died after
    marking it starting). A lock with none of these is stale. Read-only."""
    cli = lock["takeover_pid"]
    if cli is not None and proc_identity.identity_ok(cli, lock["takeover_pid_start"]):
        return True
    if agent_live(lock):
        return True
    return bool(lock["takeover_agent_starting"]) and lock["takeover_agent_pid"] is None


def lock_live(row) -> bool:
    """Whether the row carries a takeover lock that still stands (`is_held`).
    Read-only: a stale lock is left for `live` (or the start queue's sweep) to release."""
    return row["takeover_pid"] is not None and is_held(row)


def _live_worker(conn: sqlite3.Connection, wid: str) -> bool:
    rows = conn.execute(
        "SELECT pid, pid_start_time FROM worker_sessions WHERE work_item_id = ? "
        f"AND status IN ({in_list(LIVE)}) AND pid IS NOT NULL",
        (wid,),
    ).fetchall()
    return any(proc_identity.identity_ok(r["pid"], r["pid_start_time"]) for r in rows)


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "--no-optional-locks", *args], cwd=cwd, capture_output=True, text=True, check=False
    )


def _dirty_files(cwd: Path, limit: int = 50) -> list[str]:
    """The paths `git status` lists as changed or untracked, at most `limit`."""
    if not cwd.is_dir():
        return []
    out = _git(cwd, "status", "--porcelain", "--untracked-files=all").stdout
    return [line[3:] for line in out.splitlines() if len(line) > 3][:limit]


_HANDBACK_REASON = (
    "takeover ended; your commits aren't verified yet: `kraft item retry {wid} --path {path}`"
)


def _tip_of(cwd: Path, branch: str) -> str:
    if not cwd.is_dir():
        return ""
    done = _git(cwd, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")
    return done.stdout.strip() if done.returncode == 0 else ""


#: What of Cursor's config folder a takeover shares with the workers: the chats, so
#: `agent --resume X` finds the worker's chat. Never the folder root or `cli-config.json`.
#: Task 6's test 1 decides whether this is enough; see the plan's decisions.
_SHARED_ENTRIES = ("chats",)


def _private_config(run_dirs, h: _harness.Harness, wid: str, token: str) -> dict[str, str]:
    """The env that points the person's CLI at a config folder of this takeover's own:
    Kraft's config files written there, and a link to each shared entry. The caller holds
    the item's takeover lock, so any folder already under `takeover-config/` is a stale
    one (a crashed takeover's) and goes first. Raises OSError."""
    item_paths.remove_tree(item_paths.takeover_configs(run_dirs, wid))
    dest = item_paths.takeover_config(run_dirs, wid, token)
    env = _agent._config_dir(run_dirs, h, f"takeover-{wid}", dest=dest)
    shared = run_dirs.base / "harness-config" / h.id
    for entry in _SHARED_ENTRIES:
        (shared / entry).mkdir(parents=True, exist_ok=True)
        (dest / entry).symlink_to(shared / entry, target_is_directory=True)
    return env


async def prepare(
    db,
    run_dirs,
    row,
    harnesses: _harness.HarnessSet,
    *,
    launch,
    pid: int,
    pid_start: float,
    starting: set[str],
    walk_running: bool,
    leaving: bool = False,
) -> Prepared:
    """Refuse a takeover that can't go ahead, or take the lock and say how to
    start the agent. Raises `TakeoverRefused`.

    What can change under the check -- the item's status, another takeover, a
    worker still dying -- is checked again inside the write that takes the lock,
    so two takeovers at once leave exactly one of them holding it."""
    wid = row["id"]
    status = row["status"]
    if status not in ("paused", "needs_human"):
        raise TakeoverRefused(f"work item is {status}; takeover needs paused or needs_human")
    try:
        policy = dispatch.item_sandbox(row, launch)
    except dispatch.InPlaceSandboxed:
        policy = None  # an in-place item runs unsandboxed whatever is configured
    except dispatch.SandboxUnresolved as exc:
        raise TakeoverRefused(str(exc)) from exc
    if policy is not None:
        raise TakeoverRefused(f"takeover doesn't support sandboxed items yet ({policy['kind']})")

    # A stale lock's release can close the gate and stop the item (`release`), so the
    # sweep comes before anything decides what the takeover is.
    if (lock := await live(db, run_dirs, wid, harnesses)) is not None:
        raise TakeoverRefused(f"a person has this item's session open (since {since(lock)})")
    fresh = db.read(lambda c: c.execute("SELECT * FROM work_items WHERE id = ?", (wid,)).fetchone())
    if fresh is None or fresh["status"] not in ("paused", "needs_human"):
        raise TakeoverRefused(
            f"work item is {fresh['status'] if fresh else 'gone'}; "
            "takeover needs paused or needs_human"
        )
    row, status = fresh, fresh["status"]

    chain = store.materialized_chain_of(row)
    nodes = store.effective_nodes(chain, store.node_overrides_of(row)) if chain else ()
    try:
        gt = takeover_gate.at_gate(db, row, nodes)
    except takeover_gate.GateRefused as exc:
        raise TakeoverRefused(str(exc)) from exc
    if gt is not None:
        node, session, task = gt.target, gt.session, gt.task
    else:
        node = (
            _find_node(chain.chain.nodes, row["current_node_id"])
            if chain and row["current_node_id"]
            else None
        )
        session, tasks = _latest_agent_session(db, row, node) if node is not None else (None, {})
        if session is None:
            raise TakeoverRefused("nothing has run on this step yet; resume it instead")
        task = tasks[session["hook_point"]]

    machine = session["runner"] or placement.runner_for(row, task.runner, node.id)
    if machine not in (placement.LOCAL, placement.ANY):
        raise TakeoverRefused(f"this step ran on {machine}; takeover needs a local worktree")

    h = harnesses.valid.get(session["harness"] or _DEFAULT_HARNESS)
    if h is None:
        raise TakeoverRefused(f"harness {session['harness']!r} is not available")
    if h.interactive is None:
        raise TakeoverRefused(_harness.no_takeover(h))

    if gt is None:  # a takeover at a gate has checked its step already
        step = next((s for s in node.steps_in() if any(t.path == task.path for t in s.tasks)), None)
        agents = [t.path for t in step.tasks if isinstance(t.task, AgentTask)] if step else []
        if len(agents) > 1:
            raise TakeoverRefused(
                f"this step has several tasks ({', '.join(agents)}); takeover needs one"
            )

    still_stopping = "the item's last session is still stopping; try again in a moment"
    # `leaving`: a stopped session a restart adopted, its task still sweeping the worktree.
    if walk_running or wid in starting or leaving:
        raise TakeoverRefused(still_stopping)
    if escalate.escalation_running(db, wid):
        raise TakeoverRefused("an escalation is running on this item")

    # The session to fork: the task's own paused one, found as a resume finds it.
    # A takeover at a gate is always a fresh session: the stood-in step's own is the
    # worker's, and the person starts again from the gate's notes.
    resumed = None
    if gt is None and h.interactive.resume is not None:
        resumed = dispatch._resumable_session(db, wid, node, task, h)
    cwd = cwd_of(db, run_dirs, row)
    if not cwd.is_dir():
        raise TakeoverRefused(f"this work item's worktree is not on disk ({cwd})")

    def refuse(conn: sqlite3.Connection) -> None:
        current = conn.execute("SELECT * FROM work_items WHERE id = ?", (wid,)).fetchone()
        if current is None or current["status"] != status:
            raise TakeoverRefused(
                f"work item is {current['status'] if current else 'gone'}; "
                "takeover needs paused or needs_human"
            )
        if (held := store.takeover_lock(conn, wid)) is not None:
            raise TakeoverRefused(f"a person has this item's session open (since {since(held)})")
        if _live_worker(conn, wid):
            raise TakeoverRefused(still_stopping)
        # The gate, or the cap stop, the decision was made on: a retry or a release since
        # may have closed it.
        if gt is not None and takeover_gate.gate_of(conn, current, nodes) != (gt.gate, gt.pending):
            raise TakeoverRefused(_GATE_CLOSED)
        # Another in-place item in the same checkout, taken over or working: the
        # person's session and the other one would edit one folder at once. The
        # takeover first, so it says so; the lease below counts it too.
        if store.is_in_place(row):
            for other in store.folder_takeovers(conn, row["repo"], wid):
                if lock_live(other):
                    raise TakeoverRefused(
                        f"the checkout is in use by {other['title']}, which a person has "
                        "taken over; try again when they're done"
                    )
        if (holder := store.checkout_holder(conn, wid)) is not None:
            title = store.checkout_reason(conn, holder)["held_by_title"]
            raise TakeoverRefused(f"the checkout is in use by {title}; try again when it stops")

    # Every refusal `take` will make, asked before the agent is closed: a takeover that is refused
    # leaves the person's idle agent open.
    db.read(refuse)
    try:
        # An idle open agent (an unsandboxed one: a sandboxed item is refused above) goes first.
        await open_agents.close(db, wid, idle_only=True, timeout=open_agents.CLOSE_WAIT_S)
    except open_agents.AgentCloseTimeout as exc:
        raise TakeoverRefused(still_stopping) from exc
    branch = store.branch_for(row)
    tip = await asyncio.to_thread(_tip_of, cwd, branch)
    minted = str(uuid.uuid4())
    warnings = (
        [w]
        if h.permission_hook == "cursor"
        and (w := await asyncio.to_thread(_hook_install.broken_cursor_hook, cwd))
        else []
    )
    seed = None
    if gt is not None:
        if h.interactive.system_prompt is not None:
            seed = db.read(lambda c: takeover_gate.seed(c, wid, gt.gate)) or None
        else:
            warnings.append(
                f"{agent_name(h)} takes no system prompt, so the session starts without the "
                f"gate's notes: `kraft view threads {wid} --open` lists them"
            )
    argv = _harness.build_interactive_argv(
        h, session_id=minted, resume=resumed[1] if resumed else None, system_prompt=seed
    )
    resumed_from = resumed[0] if resumed else None
    in_place = gt is None and not h.interactive.fork
    if in_place:
        provider_id = resumed[1] if resumed else None
    else:
        provider_id = minted if h.interactive.session_id is not None else None

    def take(conn: sqlite3.Connection) -> None:
        refuse(conn)
        store.take_takeover_lock(
            conn,
            wid,
            pid=pid,
            pid_start=pid_start,
            session_id=minted,
            provider_id=provider_id,
            in_place=in_place,
            resumed_from=resumed_from,
            branch=branch,
            tip=tip,
        )
        started = {"session_id": minted, "resumed_from": resumed_from}
        if gt is not None:
            started |= {
                "gate": gt.gate,
                "handback": gt.handback,
                "handback_node": gt.handback_node,
                "target": gt.target.id,
            }
        events.append(conn, wid, WorkItemEvent.TAKEOVER_STARTED, started)

    await db.write(take)
    env: dict[str, str] = {}
    if h.interactive.private_config:
        try:
            env = await asyncio.to_thread(_private_config, run_dirs, h, wid, minted)
        except OSError as exc:
            await asyncio.to_thread(
                item_paths.remove_tree, item_paths.takeover_config(run_dirs, wid, minted)
            )

            def abandon(conn: sqlite3.Connection) -> None:
                held = store.takeover_lock(conn, wid)
                if held is None or held["takeover_session_id"] != minted:
                    return  # not ours any more: nothing to end
                store.clear_takeover_lock(conn, wid)
                events.append(
                    conn,
                    wid,
                    WorkItemEvent.TAKEOVER_ENDED,
                    {"recorded": False, "warnings": [], "in_place": in_place, "session_id": None},
                )

            await db.write(abandon)  # the lock cleared and TAKEOVER_STARTED matched, in one commit
            raise TakeoverRefused(
                f"could not make the takeover's private config folder: {exc}"
            ) from exc
    return Prepared(
        argv=argv,
        cwd=str(cwd),
        session_id=minted,
        resumed_from=resumed_from,
        in_place=in_place,
        agent=agent_name(h),
        env=env,
        warnings=warnings,
        gate=gt.gate if gt is not None else None,
        handback=gt.handback if gt is not None else None,
    )


async def live(db, run_dirs, work_item_id: str, harnesses: _harness.HarnessSet):
    """The item's takeover lock while it is held (`is_held`): its CLI or its agent
    runs, or the agent may be starting. A lock whose CLI and agent are both gone
    (a SIGKILLed CLI, a closed laptop) is released the way the CLI would have, so
    it never wedges the item; None then. One whose agent may be starting is never
    swept: only the person's explicit release frees it."""
    lock = db.read(lambda c: store.takeover_lock(c, work_item_id))
    if lock is None:
        return None
    if is_held(lock):
        return lock
    try:
        await release(db, run_dirs, work_item_id, harnesses)
    except TakeoverRefused:  # the agent started between the read and the release
        return lock
    return None


async def held(db, run_dirs, work_item_id: str):
    """`live`, for a caller with no harnesses at hand: the lock a running CLI
    holds, or None. Reads the harness files only when a lock is there."""
    if db.read(lambda c: store.takeover_lock(c, work_item_id)) is None:
        return None
    return await live(db, run_dirs, work_item_id, _harness.load(None))


def _warnings(cwd: Path, lock) -> list[str]:
    """What a person left behind that the next run would trip over."""
    if not cwd.is_dir():
        return []
    out = []
    branch, tip = lock["takeover_branch"], lock["takeover_tip"]
    if _git(cwd, "status", "--porcelain").stdout.strip():
        out.append("uncommitted changes in the worktree")
    if _git(cwd, "symbolic-ref", "--quiet", "HEAD").stdout.strip() != f"refs/heads/{branch}":
        out.append(f"HEAD is not on {branch}")
    if (
        tip
        and _git(cwd, "merge-base", "--is-ancestor", tip, f"refs/heads/{branch}").returncode == 1
    ):
        out.append("history was rewritten since the takeover started")
    return out


_GATE_CLOSED = "the gate this takeover was decided on has closed; run `kraft item takeover` again"
_AGENT_RUNNING = "the agent is still running (pid {pid}): quit it, or kill it, then release again"


def _source_provider_id(h: _harness.Harness | None, source) -> str | None:
    """The provider id of the session `prepare` forked (X in `codex fork X`), derived as
    `dispatch._resumable_session` derives it: the id a previous takeover left on the row
    (`cli_session_id`, the second takeover of one session), else the id its log names.
    Reads one file; `source` is the `worker_sessions` row `takeover_resumed_from` names."""
    if source is None:
        return None
    if source["cli_session_id"]:
        return source["cli_session_id"]
    reader = _agent.log_reader(h) if h else None
    if reader is None or not source["log_path"]:
        return None
    return _usage.READERS[reader].session_id(Path(source["log_path"]))


def _session_used(
    h: _harness.Harness | None,
    lock,
    legacy: bool,
    *,
    source,
    cwd: Path,
    notes: list[str],
) -> str | None:
    """The provider id of the session the person used, or None when it can't be
    told. Reads files only: this runs on the start queue's tick. `source` is the
    worker row that was forked (None when nothing was), `cwd` the item's folder, and
    `notes` collects why a lookup recorded nothing."""
    if not legacy and lock["takeover_in_place"]:
        return lock["takeover_provider_id"]  # the worker's own, known since prepare
    interactive = h.interactive if h else None
    lookup = LOOKUPS.get(interactive.lookup) if interactive and interactive.lookup else None
    if lookup is None:
        return None
    provider = lock["takeover_session_id"] if legacy else lock["takeover_provider_id"]
    started = lock["takeover_started_at"]
    return lookup(
        LookupRequest(
            pattern=interactive.session_file,
            provider_id=provider,
            source_id=_source_provider_id(h, source),
            cwd=str(cwd),
            since=datetime.fromisoformat(started).astimezone(UTC) if started else None,
            until=datetime.now(UTC),
            agent_started=lock["takeover_agent_pid"] is not None,
            notes=notes,
        )
    )


async def release(db, run_dirs, work_item_id: str, harnesses: _harness.HarnessSet) -> Released:
    """End the item's takeover: clear the lock, leave the session the person used
    on the worker row it came from when one was found, and report what to check.
    Refused while the agent still runs. A release with no lock held is a no-op,
    so the CLI's own and a stale-lock sweep can race."""
    row = db.read(
        lambda c: c.execute("SELECT * FROM work_items WHERE id = ?", (work_item_id,)).fetchone()
    )
    lock = db.read(lambda c: store.takeover_lock(c, work_item_id))
    if row is None or lock is None:
        return Released(
            status=row["status"] if row else "",
            recorded=False,
            warnings=[],
            in_place=False,
            session_id=None,
        )
    if agent_live(lock):
        raise TakeoverRefused(_AGENT_RUNNING.format(pid=lock["takeover_agent_pid"]))
    token = lock["takeover_session_id"]
    forked = lock["takeover_resumed_from"]
    legacy = lock["takeover_in_place"] is None  # taken before the upgrade: v1's path
    in_place = bool(lock["takeover_in_place"])
    cwd = cwd_of(db, run_dirs, row)
    warnings = await asyncio.to_thread(_warnings, cwd, lock)
    # An in-place lock taken since the upgrade with no agent pid: the agent never
    # started, or its pid was lost, and the session it would continue is the worker's
    # own, so there is nothing to tell. A fork needs no pid: a spawn that failed has no
    # session file under its fresh token, so the lookup itself says whether it ran.
    ran = legacy or not in_place or lock["takeover_agent_pid"] is not None
    # A takeover at a review gate is told apart by what `prepare` kept on its start event.
    gate_start = db.read(lambda c: store.takeover_started(c, work_item_id, token)) or {}
    gate = gate_start.get("gate")
    moved, tip_now, dirty = False, None, []
    if gate:
        tip_now = await asyncio.to_thread(_tip_of, cwd, lock["takeover_branch"])
        moved = tip_now != lock["takeover_tip"]
        dirty = await asyncio.to_thread(_dirty_files, cwd)
    session_id = None
    if forked is not None and ran:
        source = db.read(
            lambda c: c.execute(
                "SELECT harness, cli_session_id, log_path FROM worker_sessions "
                "WHERE work_item_id = ? AND id = ?",
                (work_item_id, forked),
            ).fetchone()
        )
        h = harnesses.valid.get((source["harness"] if source else None) or _DEFAULT_HARNESS)
        notes: list[str] = []
        session_id = await asyncio.to_thread(
            _session_used, h, lock, legacy, source=source, cwd=cwd, notes=notes
        )
        warnings.extend(notes)

    def end(conn: sqlite3.Connection) -> bool:
        held = store.takeover_lock(conn, work_item_id)
        if held is None or held["takeover_session_id"] != token:
            return False  # released, or taken again, by someone else meanwhile
        if agent_live(held):
            raise TakeoverRefused(_AGENT_RUNNING.format(pid=held["takeover_agent_pid"]))
        store.clear_takeover_lock(conn, work_item_id)
        if session_id is not None and forked is not None:
            store.set_cli_session_id(conn, work_item_id, forked, session_id)
        ended = {
            "recorded": session_id is not None,
            "warnings": warnings,
            "in_place": in_place,
            "session_id": session_id,
        }
        if gate:
            if moved:
                # The commits are the person's and nothing has measured them: close the
                # gate they were made under, and stop for a person to say when to verify.
                # Never a run: the callers of `release` are not the person's.
                if store.gate_waiting(conn, work_item_id) == gate:
                    events.append(
                        conn,
                        work_item_id,
                        GateEvent.SUPERSEDED,
                        {"gate": gate, "by": "takeover"},
                    )
                store.mark_needs_human(
                    conn,
                    work_item_id,
                    gate,
                    _HANDBACK_REASON.format(wid=work_item_id, path=gate_start.get("handback")),
                    kind=StopKind.TAKEOVER,
                )
                # A rewind to the node the person stood in for would send a later plain
                # retry back to redo their work, when the hand-back starts past it.
                rewind = store.pending_rewind(conn, work_item_id)
                if rewind is not None and rewind.get("target") == gate_start.get("target"):
                    store.cancel_rewind(conn, work_item_id, rewind["review_id"])
            ended |= {
                "outcome": "moved" if moved else "unchanged",
                "tip": tip_now,
                "handback": gate_start.get("handback"),
                "handback_node": gate_start.get("handback_node"),
                "dirty": dirty,
            }
        events.append(conn, work_item_id, WorkItemEvent.TAKEOVER_ENDED, ended)
        return True

    await db.write(end)
    # Whether or not `end` ended a lock: a token is unique to one takeover, so this can't
    # touch another's folder.
    await asyncio.to_thread(
        item_paths.remove_tree, item_paths.takeover_config(run_dirs, work_item_id, token)
    )
    return Released(
        status=row["status"],
        recorded=session_id is not None,
        warnings=warnings,
        in_place=in_place,
        session_id=session_id,
        outcome=("moved" if moved else "unchanged") if gate else None,
        handback=gate_start.get("handback") if gate else None,
    )
