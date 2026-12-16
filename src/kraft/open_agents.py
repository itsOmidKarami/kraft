"""Closing an item's open agent (`store.agents`), and the registry of closes in flight.

A leaf: it imports no `api` module, so a door, a guard, startup and the stop
path all close an agent through the same code. `close` is the door's call (it
waits for the agent to be gone, or raises `AgentCloseTimeout`); `begin_close`
is the stoppers' (they have already signalled the turn, and only need the
rest of the agent to follow). Both share the one task per item in `_closing`,
so two callers wait on the same teardown.

What tears an agent down is a `Closer`. This part installs `KeyCloser`, which
works from the record alone (the supervisor that launched the agent does not
survive a restart): a group kill by the stored launch key, the sandbox
closed, the item's refs synced out, then a poll until nothing of the agent
is left. If it cannot tell whether the agent is gone it counts it as alive,
and the record stays `closing` for the next door to close again.
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import time
from pathlib import Path
from typing import Protocol

from kraft import events, proc_identity, store
from kraft.store.agents import AgentRecord
from kraft.vocab import EscalationEvent
from kraft.worker import backends as _backends

logger = logging.getLogger(__name__)

#: How long `kill_by_key` waits for the agent's members to be gone.
GONE_WAIT_S = 10.0
#: How long a caller outside the API (which passes `deps.STOPPED_EXIT_S`) waits for a close.
CLOSE_WAIT_S = 15.0
_POLL_S = 0.1


class AgentCloseTimeout(RuntimeError):
    """The agent's sandbox did not empty in time. A `RuntimeError` so a caller that
    already catches one keeps its handling; a route answers it with 409."""


class Closer(Protocol):
    async def close(self, rec: AgentRecord) -> None:
        """Tear the agent down; return once membership is empty."""


_closer: Closer | None = None
#: The close in flight for each item. Never raises: see `_run`.
_closing: dict[str, asyncio.Task] = {}
#: When each item's last close failed, and that task: `leaving_task` reuses it for `RETRY_AFTER_S`
#: so a closer that keeps failing is not restarted by every tick of the start queue.
_failed: dict[str, tuple[float, asyncio.Task]] = {}
RETRY_AFTER_S = 5.0


def install(closer: Closer | None) -> None:
    global _closer
    _closer = closer


def current() -> Closer:
    if _closer is None:
        raise RuntimeError("no open-agent closer is installed")
    return _closer


async def _members_left(rec: AgentRecord, *, killed: bool) -> bool:
    """Whether anything of the agent is left. A group that cannot be read, or a
    backend that cannot answer, counts as left."""
    from kraft.worker import reattach  # a lazy import: reattach pulls in the executor

    key = _backends.LaunchKey.from_json(rec.launch_key)
    if key.pgid is not None:
        if killed:
            reattach._reap(key.pgid)  # a zombie leader still counts as a member
        if proc_identity.group_alive(key.pgid, key.pid_start_time):
            return True
    if rec.sandbox is None:
        return False
    for backend in _backends.for_session(rec.sandbox):
        try:
            if await backend.alive(key):
                return True
        except Exception:
            logger.exception(
                "open agent %s: could not tell if its sandbox is gone", rec.work_item_id
            )
            return True
    return False


async def kill_by_key(
    rec: AgentRecord, *, db, run_dirs, grace: float = 0, wait_s: float = GONE_WAIT_S
) -> None:
    """Kill the agent from its record alone: its process group (only one the launch key's
    identity confirms), its sandbox, the item branch out of it, then wait for nothing
    to be left. Raises `AgentCloseTimeout` when something is."""
    from kraft.worker import reattach

    wid = rec.work_item_id
    key = _backends.LaunchKey.from_json(rec.launch_key)
    killed = False
    if key.pgid is not None and reattach.launched_group(key.pgid, key.pid_start_time):
        if grace > 0:
            await reattach._kill_group(key.pgid, grace, reap=lambda: reattach._reap(key.pgid))
        else:
            try:
                os.killpg(key.pgid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        killed = True
    await reattach._close_sandbox(rec.sandbox, wid, rec.launch_session_id, egress=rec.egress)
    if rec.sandbox is not None:
        await reattach._sync_item_refs(db, run_dirs, wid)
    deadline = time.monotonic() + wait_s
    while await _members_left(rec, killed=killed):
        if time.monotonic() >= deadline:
            raise AgentCloseTimeout("Couldn't stop the agent")
        await asyncio.sleep(_POLL_S)


class KeyCloser:
    """The closer 2c installs: `kill_by_key`, with no supervisor to ask first."""

    def __init__(self, db, run_dirs, *, wait_s: float = GONE_WAIT_S):
        self.db, self.run_dirs, self.wait_s = db, run_dirs, wait_s

    async def close(self, rec: AgentRecord) -> None:
        await kill_by_key(rec, db=self.db, run_dirs=self.run_dirs, wait_s=self.wait_s)


class AgentLeftForStop(RuntimeError):
    """The agent's supervisor left because the server is stopping: nothing was settled or
    deleted, and the record stays for the next start. A close that raises it is not a failure."""


async def _run(db, wid: str) -> None:
    """The one close for `wid`. Never raises (a task `deps.hold` awaits re-raises its
    exception): a failure is logged and leaves the record `closing`."""
    try:
        rec = db.read(lambda c: store.agents.get(c, wid))
        if rec is None:
            return
        await db.write(lambda c: store.agents.mark_closing(c, wid))
        await current().close(rec)
        await db.write(lambda c: store.agents.delete(c, wid))
    except asyncio.CancelledError:
        raise
    except AgentLeftForStop:
        logger.debug("open agent %s: left for the server's stop; the next start settles it", wid)
        task = asyncio.current_task()
        if task is not None:
            _failed[wid] = (time.monotonic(), task)
    except Exception:
        logger.exception("open agent %s: could not be closed", wid)
        task = asyncio.current_task()
        if task is not None:
            _failed[wid] = (time.monotonic(), task)
    finally:
        if _closing.get(wid) is asyncio.current_task():
            del _closing[wid]


def _task(db, wid: str) -> asyncio.Task:
    task = _closing.get(wid)
    if task is None or task.done():
        task = _closing[wid] = asyncio.get_running_loop().create_task(_run(db, wid))
    return task


def closing_task(wid: str) -> asyncio.Task | None:
    task = _closing.get(wid)
    return task if task is not None and not task.done() else None


def begin_close(db, wid: str) -> asyncio.Task | None:
    """Start closing the item's agent, if it has one, and return at once: for a stopper that
    has signalled the turn already. The task is the one `close` would join."""
    if closing_task(wid) is None and db.read(lambda c: store.agents.get(c, wid)) is None:
        return None
    return _task(db, wid)


def leaving_task(db, wid: str) -> asyncio.Task | None:
    """What `deps.leaving` waits on: the close in flight, or a new one for a record left
    `closing` with nothing closing it. An idle open agent is not leaving."""
    task = closing_task(wid)
    if task is not None:
        return task
    rec = db.read(lambda c: store.agents.get(c, wid))
    if rec is None or not rec.closing:
        _failed.pop(wid, None)
        return None
    failed = _failed.get(wid)
    if failed is not None and time.monotonic() - failed[0] < RETRY_AFTER_S:
        return failed[1]  # a done task: the item still counts as leaving, with no new close
    return _task(db, wid)


async def close(db, wid: str, *, idle_only: bool = False, timeout: float) -> bool:
    """Close the item's agent and wait until it is gone. Whether this call closed one:
    False with no record, or with `idle_only` and an open agent (never a `closing` one) that has
    a turn running (the caller refuses that). A `closing` record always joins or restarts the
    close and waits, whatever turn it still names: a close that failed mid-turn leaves it so, and
    its sandbox may be alive. `AgentCloseTimeout` when it is not gone within `timeout`, the
    record left `closing`."""
    rec = db.read(lambda c: store.agents.get(c, wid))
    if rec is None or (idle_only and not rec.closing and not rec.idle):
        return False
    if idle_only and not rec.closing:
        # The read above is stale by the time anything is acted on: a delivery may commit a turn
        # meanwhile. The write decides, and a turn that began first is left alone.
        if not await db.write(lambda c: store.agents.mark_closing(c, wid, idle_only=True)):
            return False
    _failed.pop(wid, None)
    task = _task(db, wid)
    await asyncio.wait({task}, timeout=timeout)
    if db.read(lambda c: store.agents.get(c, wid)) is not None:
        raise AgentCloseTimeout("Couldn't stop the agent")
    return True


#: How long a stop spends closing open agents' sandboxes, after their groups are killed.
#: Shorter than the stop's own wait (`cli.admin._STOP_WAIT_S`); the next start finishes the rest.
STOP_KILL_BUDGET_S = 3.0
RESTARTED = "Kraft restarted"


async def _settle_turn(db, rec: AgentRecord) -> None:
    """The turn that was running when the server went down is over: failed, with usage read
    from its log where there is one."""
    from kraft.vocab import SessionStatus
    from kraft.worker import reattach

    sid, wid = rec.current_turn_sid, rec.work_item_id
    if sid is None:
        return
    row = db.read(
        lambda c: c.execute(
            "SELECT log_path, result_path, harness FROM worker_sessions "
            "WHERE work_item_id = ? AND id = ?",
            (wid, sid),
        ).fetchone()
    )
    if row is None:
        return
    reader = reattach._reader_of(row)
    usage = None
    try:
        from kraft import usage as _usage

        usage = _usage.read(Path(row["log_path"]), Path(row["result_path"]), reader)
    except Exception:  # a log that cannot be read costs the figure, not the settling
        logger.exception("open agent %s: could not read the usage of turn %s", wid, sid)

    def settle(c) -> None:
        store.session_exited(
            c,
            sid,
            SessionStatus.FAILED,
            usage=usage,
            reader=reader,
            work_item_id=wid,
            reason=RESTARTED,
        )

    await db.write(settle)


async def _settle_guarded(db, rec: AgentRecord) -> None:
    """`_settle_turn`, never raising. When it cannot settle the turn it marks the row failed
    by itself, so `reattach` never adopts a turn that reads `running`."""
    try:
        await _settle_turn(db, rec)
        return
    except Exception:
        logger.exception("open agent %s: could not settle its turn", rec.work_item_id)
    sid = rec.current_turn_sid
    if sid is None:
        return
    try:
        from kraft.vocab import SessionStatus

        await db.write(
            lambda c: store.session_exited(
                c,
                sid,
                SessionStatus.FAILED,
                work_item_id=rec.work_item_id,
                reason=RESTARTED,
            )
        )
    except Exception:
        logger.exception("open agent %s: could not mark its turn failed", rec.work_item_id)


async def _kill_at_startup(db, run_dirs, rec: AgentRecord) -> None:
    wid = rec.work_item_id
    try:
        await kill_by_key(rec, db=db, run_dirs=run_dirs)
    except Exception:
        # A kill that failed leaves the record `closing`: the next door closes it again.
        logger.exception("open agent %s: could not be killed at startup", wid)
        await db.write(lambda c: store.agents.mark_closing(c, wid))
        await _settle_guarded(db, rec)
        return
    await _settle_guarded(db, rec)

    def done(c) -> None:
        # The chat's divider, once per record and in the write that deletes it: an idle agent
        # has no turn to settle, and a kill that failed leaves the record for the next start.
        events.append(c, wid, EscalationEvent.OPEN_AGENT_CLOSED, {"reason": "restart"})
        store.agents.delete(c, wid)

    await db.write(done)


async def kill_all_at_startup(db, run_dirs) -> list[str]:
    """At startup, before `reap_stopped` and `reattach`: kill every open agent through its
    launch key (they run in parallel), settle each running turn as failed because Kraft restarted,
    and delete the record. Before them, so `hold()` never records a second job for a process
    that is still going, and a turn row that reads `running` is not adopted. Never refuses the
    boot. The item ids it handled."""
    recs = db.read(store.agents.all)
    await asyncio.gather(*(_kill_at_startup(db, run_dirs, r) for r in recs), return_exceptions=True)
    return [r.work_item_id for r in recs]


async def kill_at_stop(db, run_dirs, *, budget: float | None = None) -> None:
    """At a stop: kill every open agent with no TERM grace (group SIGKILLs first, which are
    instant), then close the sandboxes within `budget` (`STOP_KILL_BUDGET_S`, read when called).
    A close still going at the budget is abandoned, not awaited: the stop is bounded, and the
    next start ends it. The records stay: the next start settles their turns and deletes them,
    so a crash and a clean stop end the same way."""
    from kraft.worker import reattach

    budget = STOP_KILL_BUDGET_S if budget is None else budget
    recs = db.read(store.agents.all)
    for rec in recs:
        try:
            key = _backends.LaunchKey.from_json(rec.launch_key)
            if key.pgid is not None and reattach.launched_group(key.pgid, key.pid_start_time):
                os.killpg(key.pgid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        except Exception:  # one record's trouble never keeps the others alive
            logger.exception("open agent %s: could not be killed at stop", rec.work_item_id)

    async def close(rec: AgentRecord) -> None:
        try:
            await reattach._close_sandbox(
                rec.sandbox, rec.work_item_id, rec.launch_session_id, egress=rec.egress
            )
        except Exception:
            logger.exception("open agent %s: could not close its sandbox", rec.work_item_id)

    tasks = [asyncio.ensure_future(close(r)) for r in recs]
    if not tasks:
        return
    _, pending = await asyncio.wait(tasks, timeout=budget)
    if pending:
        logger.warning(
            "open agents: %d sandbox(es) still closing after %ss; the next start ends them",
            len(pending),
            budget,
        )
