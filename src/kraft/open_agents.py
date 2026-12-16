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
from typing import Protocol

from kraft import proc_identity, store
from kraft.store.agents import AgentRecord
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
    except Exception:
        logger.exception("open agent %s: could not be closed", wid)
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
    return _task(db, wid) if rec is not None and rec.closing else None


async def close(db, wid: str, *, idle_only: bool = False, timeout: float) -> bool:
    """Close the item's agent and wait until it is gone. Whether this call closed one:
    False with no record, or with `idle_only` and a turn running (the caller refuses
    that). `AgentCloseTimeout` when it is not gone within `timeout`, the record
    left `closing`."""
    rec = db.read(lambda c: store.agents.get(c, wid))
    if rec is None or (idle_only and not rec.idle):
        return False
    task = _task(db, wid)
    await asyncio.wait({task}, timeout=timeout)
    if db.read(lambda c: store.agents.get(c, wid)) is not None:
        raise AgentCloseTimeout("Couldn't stop the agent")
    return True
