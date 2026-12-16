"""An item's open agent (`open_agents`): its escalation agent while it lives between turns.

One record per work item, keyed by the item, so a second open agent is refused
by the key and a new thread closes the old agent first. The record names
what finds the agent again (its launch key, sandbox and egress) because the
supervisor that launched it does not survive a restart. `current_turn_sid`
is the running turn's session row, NULL while the agent is idle. `closing_at`
is NULL while the agent is open, and when it began closing otherwise.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass

from kraft.store._common import _now
from kraft.vocab import EscalationEvent, SessionStatus


@dataclass(frozen=True)
class AgentRecord:
    work_item_id: str
    thread: int
    job_ref: str
    launch_session_id: str
    launch_key: dict
    policy_hash: str
    harness: str
    sandbox: str | None = None
    egress: bool = False
    current_turn_sid: str | None = None
    closing_at: str | None = None
    created_at: str = ""
    last_turn_at: str | None = None

    @property
    def closing(self) -> bool:
        return self.closing_at is not None

    @property
    def idle(self) -> bool:
        return self.current_turn_sid is None


def _rec(r) -> AgentRecord:
    return AgentRecord(
        work_item_id=r["work_item_id"],
        thread=r["thread"],
        job_ref=r["job_ref"],
        launch_session_id=r["launch_session_id"],
        launch_key=json.loads(r["launch_key"]),
        policy_hash=r["policy_hash"],
        harness=r["harness"],
        sandbox=r["sandbox"],
        egress=bool(r["egress"]),
        current_turn_sid=r["current_turn_sid"],
        closing_at=r["closing_at"],
        created_at=r["created_at"],
        last_turn_at=r["last_turn_at"],
    )


def create(conn: sqlite3.Connection, rec: AgentRecord) -> None:
    """Record a new open agent; `sqlite3.IntegrityError` when the item already has one."""
    conn.execute(
        "INSERT INTO open_agents (work_item_id, thread, job_ref, launch_session_id, launch_key, "
        "sandbox, egress, current_turn_sid, closing_at, policy_hash, harness, created_at, "
        "last_turn_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            rec.work_item_id,
            rec.thread,
            rec.job_ref,
            rec.launch_session_id,
            json.dumps(rec.launch_key),
            rec.sandbox,
            int(rec.egress),
            rec.current_turn_sid,
            rec.closing_at,
            rec.policy_hash,
            rec.harness,
            rec.created_at or _now(),
            rec.last_turn_at,
        ),
    )


def get(conn: sqlite3.Connection, work_item_id: str) -> AgentRecord | None:
    r = conn.execute("SELECT * FROM open_agents WHERE work_item_id = ?", (work_item_id,)).fetchone()
    return _rec(r) if r is not None else None


def get_by_launch(
    conn: sqlite3.Connection, work_item_id: str, launch_session_id: str
) -> AgentRecord | None:
    """The item's record when `launch_session_id` is its agent's: the launch id is
    unique only within an item."""
    r = conn.execute(
        "SELECT * FROM open_agents WHERE work_item_id = ? AND launch_session_id = ?",
        (work_item_id, launch_session_id),
    ).fetchone()
    return _rec(r) if r is not None else None


def set_turn(conn: sqlite3.Connection, work_item_id: str, turn_sid: str) -> bool:
    """Name `turn_sid` as the agent's running turn. Whether it did: the update holds only
    while the agent is idle and not closing, so a delivery racing another turn or a close
    loses by the row, and a caller in a write rolls back on False."""
    cur = conn.execute(
        "UPDATE open_agents SET current_turn_sid = ? WHERE work_item_id = ? "
        "AND current_turn_sid IS NULL AND closing_at IS NULL",
        (turn_sid, work_item_id),
    )
    return cur.rowcount == 1


def clear_turn(conn: sqlite3.Connection, work_item_id: str) -> None:
    """The turn ended: the agent is idle, and `last_turn_at` says when."""
    conn.execute(
        "UPDATE open_agents SET current_turn_sid = NULL, last_turn_at = ? WHERE work_item_id = ?",
        (_now(), work_item_id),
    )


def end_turn(
    conn: sqlite3.Connection, work_item_id: str, *, retry_since: int | None, job: bool = False
) -> str | None:
    """A turn ended, in one write: the agent is idle, and it is `closing` in the same write when
    the turn asked for itself to be retried (`work_item_self_retry_requested` after the event
    `retry_since`) or left a job running. Closing here and not afterwards means no delivery can
    start a turn between the end and the close, and the retry the turn asked for runs only once
    the close is confirmed. Why it closed (`job`, `retry`), None when it stays open."""
    clear_turn(conn, work_item_id)
    why = "job" if job else None
    if why is None and retry_since is not None:
        asked = conn.execute(
            "SELECT 1 FROM events WHERE work_item_id = ? AND type = ? AND seq > ? LIMIT 1",
            (work_item_id, EscalationEvent.WORK_ITEM_SELF_RETRY_REQUESTED, retry_since),
        ).fetchone()
        why = "retry" if asked is not None else None
    if why is not None:
        mark_closing(conn, work_item_id)
    return why


def mark_closing(conn: sqlite3.Connection, work_item_id: str, *, idle_only: bool = False) -> bool:
    """Mark the agent closing, keeping the first `closing_at`. Whether it is closing now,
    through this call or an earlier one. With `idle_only` the update holds only while no turn
    runs: a delivery that committed first wins, and False says so (the caller leaves the agent
    open), where a close of a working agent never asks it."""
    conn.execute(
        "UPDATE open_agents SET closing_at = ? WHERE work_item_id = ? AND closing_at IS NULL"
        + (" AND current_turn_sid IS NULL" if idle_only else ""),
        (_now(), work_item_id),
    )
    rec = get(conn, work_item_id)
    return rec is not None and rec.closing


def delete(conn: sqlite3.Connection, work_item_id: str) -> None:
    conn.execute("DELETE FROM open_agents WHERE work_item_id = ?", (work_item_id,))


def all(conn: sqlite3.Connection) -> list[AgentRecord]:  # noqa: A001 -- the module's verb
    return [_rec(r) for r in conn.execute("SELECT * FROM open_agents ORDER BY created_at")]


def turn_of(conn: sqlite3.Connection, work_item_id: str, caller_sid: str) -> str:
    """The session row a call stands for: the agent's current turn when `caller_sid`
    is its launch id and a turn runs, else `caller_sid` itself."""
    rec = get_by_launch(conn, work_item_id, caller_sid)
    if rec is not None and rec.current_turn_sid is not None:
        return rec.current_turn_sid
    return caller_sid


def slots_ended_at_stop(conn: sqlite3.Connection) -> int:
    """How many of the local worker's running steps (`store.running_local_sessions`, what
    `slots_used` counts) belong to an open agent: its launch row and its running turn's. A stop
    kills them by the launch key and nothing adopts them, so they are not kept running."""
    return int(
        conn.execute(
            "SELECT COUNT(*) FROM worker_sessions s JOIN open_agents a "
            "ON a.work_item_id = s.work_item_id "
            "AND (s.id = a.launch_session_id OR s.id = a.current_turn_sid) "
            "WHERE s.status = ? AND s.runner IS NULL AND s.pid IS NOT NULL",
            (SessionStatus.RUNNING,),
        ).fetchone()[0]
    )
