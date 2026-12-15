"""A person's chat messages to an item's escalation agent (`chat_messages`).

A message is a record from the moment `/escalate` takes it until its turn's
session row is written: that write deletes it (`store.create_session`'s
`chat_message_id`), and only while it is still `waiting`, so a withdraw that
got there first stops the turn. A message that never gets a turn keeps its
record, as `refused` (the pre-turn check turned it away, with the cap it hit)
or `returned` (whatever carried it ended first, with why). Those two only show
in the chat: the next message, or dismissing it, deletes them.
"""

from __future__ import annotations

import json
import sqlite3

from kraft.store._common import _now

WAITING = "waiting"
REFUSED = "refused"
RETURNED = "returned"

#: Why a waiting message was returned, by what ended it.
RETRIED = "Not sent: you retried the item"
PAUSED = "Not sent: you paused the item"
SKIPPED = "Not sent: you skipped the step"
DECIDED = "Not sent: the gate was decided"
TAKEN_OVER = "Not sent: you took over the item"
RESTARTED = "Not sent: Kraft restarted"
CANCELLED_START = "Not sent: its start was cancelled"
FAILED_START = "Not sent: the turn failed to start"


def ended(action: str) -> str:
    """The reason for a message an ending action returned: abandon, cancel, complete."""
    done = {"abandon": "abandoned", "cancel": "cancelled", "complete": "completed"}
    return f"Not sent: you {done.get(action, action)} the item"


class MessageWithdrawn(Exception):
    """The message a turn was starting for is no longer waiting: withdrawn, or
    returned by a door that took the item elsewhere. Nothing started."""


def _row(r) -> dict:
    out = dict(r)
    out["new_thread"] = bool(out["new_thread"])
    out["breach"] = json.loads(out["breach"]) if out["breach"] else None
    return out


def _prune(conn: sqlite3.Connection, work_item_id: str) -> None:
    """A new message replaces whatever refused or returned one the chat still shows."""
    conn.execute(
        "DELETE FROM chat_messages WHERE work_item_id = ? AND state != ?",
        (work_item_id, WAITING),
    )


def create(
    conn: sqlite3.Connection,
    work_item_id: str,
    *,
    thread: int,
    text: str,
    sender: str,
    new_thread: bool = False,
) -> int:
    """A new `waiting` message; returns its id."""
    _prune(conn, work_item_id)
    cur = conn.execute(
        "INSERT INTO chat_messages (work_item_id, thread, text, sender, new_thread, state, "
        "created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (work_item_id, thread, text, sender, int(new_thread), WAITING, _now()),
    )
    return int(cur.lastrowid)


def refuse(
    conn: sqlite3.Connection,
    work_item_id: str,
    *,
    reason: str,
    breach: dict | None,
    message_id: int | None = None,
    thread: int = 1,
    text: str = "",
    sender: str = "",
    new_thread: bool = False,
) -> int:
    """Record a message the pre-turn check refused: `message_id`'s, when the
    message already has a record (and it still waits), else a new one. Returns its id."""
    if message_id is None:
        _prune(conn, work_item_id)
        cur = conn.execute(
            "INSERT INTO chat_messages (work_item_id, thread, text, sender, new_thread, state, "
            "reason, breach, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                work_item_id,
                thread,
                text,
                sender,
                int(new_thread),
                REFUSED,
                reason,
                json.dumps(breach) if breach is not None else None,
                _now(),
            ),
        )
        return int(cur.lastrowid)
    conn.execute(
        "UPDATE chat_messages SET state = ?, reason = ?, breach = ? "
        "WHERE id = ? AND work_item_id = ? AND state = ?",
        (
            REFUSED,
            reason,
            json.dumps(breach) if breach is not None else None,
            message_id,
            work_item_id,
            WAITING,
        ),
    )
    return message_id


def get(conn: sqlite3.Connection, work_item_id: str, message_id: int) -> dict | None:
    r = conn.execute(
        "SELECT * FROM chat_messages WHERE id = ? AND work_item_id = ?",
        (message_id, work_item_id),
    ).fetchone()
    return _row(r) if r is not None else None


def messages(conn: sqlite3.Connection, work_item_id: str) -> list[dict]:
    """Every record the item has, oldest first."""
    return [
        _row(r)
        for r in conn.execute(
            "SELECT * FROM chat_messages WHERE work_item_id = ? ORDER BY id", (work_item_id,)
        )
    ]


def newest(conn: sqlite3.Connection, work_item_id: str) -> dict | None:
    r = conn.execute(
        "SELECT * FROM chat_messages WHERE work_item_id = ? ORDER BY id DESC LIMIT 1",
        (work_item_id,),
    ).fetchone()
    return _row(r) if r is not None else None


def waiting(conn: sqlite3.Connection, work_item_id: str) -> dict | None:
    """The item's waiting message, if it has one: it holds the `escalate` door."""
    r = conn.execute(
        "SELECT * FROM chat_messages WHERE work_item_id = ? AND state = ? ORDER BY id LIMIT 1",
        (work_item_id, WAITING),
    ).fetchone()
    return _row(r) if r is not None else None


def newest_states(conn: sqlite3.Connection) -> dict[str, str]:
    """Each item's newest record's state, plus `waiting` for any item that has a
    waiting one: the board list's one grouped read."""
    out = {
        r[0]: r[1]
        for r in conn.execute(
            "SELECT work_item_id, state FROM chat_messages WHERE id IN "
            "(SELECT MAX(id) FROM chat_messages GROUP BY work_item_id)"
        )
    }
    for (wid,) in conn.execute(
        "SELECT DISTINCT work_item_id FROM chat_messages WHERE state = ?", (WAITING,)
    ):
        out[wid] = WAITING
    return out


def consume(conn: sqlite3.Connection, work_item_id: str, message_id: int) -> None:
    """Delete a waiting message as its turn's row is written; `MessageWithdrawn`
    when it is no longer waiting, which rolls the write back."""
    cur = conn.execute(
        "DELETE FROM chat_messages WHERE id = ? AND work_item_id = ? AND state = ?",
        (message_id, work_item_id, WAITING),
    )
    if cur.rowcount != 1:
        raise MessageWithdrawn(f"message {message_id} is no longer waiting")


def _queued_message(conn: sqlite3.Connection, work_item_id: str) -> int | None:
    """The message id the item's queued `escalate` request carries, if it is queued with one."""
    r = conn.execute(
        "SELECT status, queued_request FROM work_items WHERE id = ?", (work_item_id,)
    ).fetchone()
    if r is None or r["status"] not in ("queued", "blocked") or not r["queued_request"]:
        return None
    request = json.loads(r["queued_request"])
    if request.get("verb") != "escalate":
        return None
    mid = (request.get("body") or {}).get("message_id")
    return mid if isinstance(mid, int) else None


def return_message(
    conn: sqlite3.Connection, work_item_id: str, message_id: int, reason: str
) -> bool:
    """Return one message, if it is still waiting. Whether it did."""
    cur = conn.execute(
        "UPDATE chat_messages SET state = ?, reason = ? "
        "WHERE id = ? AND work_item_id = ? AND state = ?",
        (RETURNED, reason, message_id, work_item_id, WAITING),
    )
    return cur.rowcount == 1


def return_held(conn: sqlite3.Connection, work_item_id: str, request: dict, reason: str) -> None:
    """A dropped start request (`queued_request`) took its message with it:
    an `escalate` one's message is returned with `reason`."""
    mid = (request.get("body") or {}).get("message_id")
    if request.get("verb") == "escalate" and isinstance(mid, int):
        return_message(conn, work_item_id, mid, reason)


def return_waiting(
    conn: sqlite3.Connection, work_item_id: str, reason: str, *, queued_too: bool = False
) -> int:
    """Return the item's waiting messages with `reason`, except one its queue
    still holds for a replay (unless `queued_too`: the queue is being emptied).
    How many it returned."""
    keep = None if queued_too else _queued_message(conn, work_item_id)
    cur = conn.execute(
        "UPDATE chat_messages SET state = ?, reason = ? "
        "WHERE work_item_id = ? AND state = ? AND id IS NOT ?",
        (RETURNED, reason, work_item_id, WAITING, keep),
    )
    return cur.rowcount


def withdraw(conn: sqlite3.Connection, work_item_id: str) -> dict | None:
    """Delete the item's waiting message and hand back `{id, text}`; None when
    none waits."""
    w = waiting(conn, work_item_id)
    if w is None:
        return None
    conn.execute("DELETE FROM chat_messages WHERE id = ?", (w["id"],))
    return {"id": w["id"], "text": w["text"]}


def dismiss(conn: sqlite3.Connection, work_item_id: str, message_id: int) -> bool:
    """Delete a refused or returned message. Whether it did."""
    cur = conn.execute(
        "DELETE FROM chat_messages WHERE id = ? AND work_item_id = ? AND state != ?",
        (message_id, work_item_id, WAITING),
    )
    return cur.rowcount == 1


def sweep(conn: sqlite3.Connection) -> int:
    """At startup: return every waiting message its item's queue no longer
    holds, since nothing else will start it. How many."""
    n = 0
    for (wid,) in conn.execute(
        "SELECT DISTINCT work_item_id FROM chat_messages WHERE state = ?", (WAITING,)
    ).fetchall():
        n += return_waiting(conn, wid, RESTARTED)
    return n
