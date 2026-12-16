"""What an ACP agent asked a person about (`agent_asks`, agent chat part 5).

An ask is written when the driver's `ask` frame reaches its desk (`kraft.asks`), never by the
permission gate: the gate only says a call is askable. It is decided once: a person's answer,
the clock, or the end of its turn, whichever writes first, with a conditional update. Each
decision appends one `permission_decision` that says who decided (`decided_by`).

Nothing here reads a log. Which cards show, and what they say, comes from these rows."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timedelta

from kraft import events
from kraft.store._common import _now
from kraft.vocab import LIVE, EscalationEvent, SessionEvent

PENDING, ALLOWED, DENIED, EXPIRED = "pending", "allowed", "denied", "expired"

#: Who decided, as `permission_decision.decided_by` and the row say. `policy` is a frame the
#: desk refused to ask about; `lost` an allow that never reached the agent. A decision with
#: no `decided_by` is the gate's own.
PERSON, TIMEOUT, STOP, RESTART, TURN, WITHDRAWN, POLICY, LOST = (
    "person",
    "timeout",
    "stop",
    "restart",
    "turn",
    "withdrawn",
    "policy",
    "lost",
)

#: The `reason` a session's exit carries when a restart ended it (`open_agents.RESTARTED`).
RESTARTED_REASON = "Kraft restarted"

_WHY = {
    TIMEOUT: "nobody answered",
    STOP: "Stopped by you",
    RESTART: "Kraft restarted",
    TURN: "the turn ended",
    WITHDRAWN: "the agent withdrew the request",
    LOST: "Kraft could not reach the agent with your answer",
}

#: How much of a decided ask's arguments is kept, and shown: the digest (`input_sha`) stays
#: whole. Past it only a pending ask holds the full text, which a person is answering.
DECIDED_INPUT = 1024

#: What `answer` returns when it ended the ask as a timeout itself: nobody has told the driver.
LAPSED = "lapsed"


def _later(seconds: float) -> str:
    return (datetime.fromisoformat(_now()) + timedelta(seconds=seconds)).isoformat()


def node_of(conn: sqlite3.Connection, wid: str, sid: str) -> str | None:
    row = conn.execute(
        "SELECT node_id FROM worker_sessions WHERE work_item_id = ? AND id = ?", (wid, sid)
    ).fetchone()
    return row[0] if row is not None else None


def person_turn(conn: sqlite3.Connection, wid: str, sid: str) -> bool:
    """Was turn `sid` started by a person's message? Its `escalation_message` says so, before
    the turn runs (`auto: false`); Kraft's own automatic turn says `auto: true`, and a launch
    with no such event is nobody's turn. The same event `caps.for_session` reads."""
    return (
        conn.execute(
            "SELECT 1 FROM events WHERE work_item_id = ? AND type = ? "
            "AND json_extract(payload, '$.session_id') = ? "
            "AND json_extract(payload, '$.auto') = 0",
            (wid, EscalationEvent.ESCALATION_MESSAGE, sid),
        ).fetchone()
        is not None
    )


def _decision(conn: sqlite3.Connection, ask, allow: bool, by: str, reason: str) -> None:
    tools = json.loads(ask["tools"])
    events.append(
        conn,
        ask["work_item_id"],
        SessionEvent.PERMISSION_DECISION,
        {
            "session_id": ask["session_id"],
            "node_id": node_of(conn, ask["work_item_id"], ask["session_id"]),
            "tool": tools[0] if tools else "",
            "decision": "allow" if allow else "deny",
            "reason": reason,
            "harness": None,
            "cli_tool": None,
            "grant": None,
            "decided_by": by,
        },
    )


def _get(conn: sqlite3.Connection, wid: str, ask_id: str):
    return conn.execute(
        "SELECT * FROM agent_asks WHERE work_item_id = ? AND id = ?", (wid, ask_id)
    ).fetchone()


def create(
    conn: sqlite3.Connection,
    wid: str,
    *,
    session_id: str,
    node_id: str | None,
    frame_id: str,
    call_id: str,
    tools: list[str],
    title: str,
    text: str,
    sha: str,
    why: str,
    ask_s: float,
) -> str | None:
    """Record an ask and append `agent_asking`, in one write. The new id, or None when this
    turn already holds an ask for the call (a re-sent frame), or its session is no longer
    live (it ended after the desk looked, and its ends have already run): nothing changes."""
    live = conn.execute(
        "SELECT status FROM worker_sessions WHERE work_item_id = ? AND id = ?",
        (wid, session_id),
    ).fetchone()
    if live is None or live[0] not in LIVE:
        return None
    ask_id = uuid.uuid4().hex[:12]
    try:
        conn.execute(
            "INSERT INTO agent_asks (id, work_item_id, session_id, frame_id, call_id, "
            "tools, title, input, input_sha, why, state, created_at, expires_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                ask_id,
                wid,
                session_id,
                frame_id,
                call_id,
                json.dumps(tools),
                title,
                text,
                sha,
                why,
                PENDING,
                _now(),
                _later(ask_s),
            ),
        )
    except sqlite3.IntegrityError as exc:
        if "UNIQUE" not in str(exc):  # only the re-sent frame; any other constraint is a bug
            raise
        return None
    events.append(
        conn,
        wid,
        EscalationEvent.AGENT_ASKING,
        {"ask_id": ask_id, "session_id": session_id, "node_id": node_id},
        node_id=node_id,
    )
    return ask_id


def settle(
    conn: sqlite3.Connection, wid: str, ask_id: str, by: str, reason: str | None = None
) -> bool:
    """End a still-pending ask unanswered: `expired`, by `by`. True when this call ended it."""
    ask = _get(conn, wid, ask_id)
    if ask is None:
        return False
    why = reason or _WHY[by]
    cur = conn.execute(
        "UPDATE agent_asks SET state = ?, decided_by = ?, reason = ?, decided_at = ?, "
        "input = substr(input, 1, ?) WHERE work_item_id = ? AND id = ? AND state = ?",
        (EXPIRED, by, why, _now(), DECIDED_INPUT, wid, ask_id, PENDING),
    )
    if cur.rowcount != 1:
        return False
    _decision(conn, ask, False, by, why)
    return True


def expire_session(conn: sqlite3.Connection, wid: str, sid: str, by: str) -> int:
    """Every ask still pending on turn `sid` ends, because that turn did. Idempotent."""
    ids = [
        r[0]
        for r in conn.execute(
            "SELECT id FROM agent_asks WHERE work_item_id = ? AND session_id = ? AND state = ?",
            (wid, sid, PENDING),
        )
    ]
    return sum(settle(conn, wid, i, by) for i in ids)


def expire_all(conn: sqlite3.Connection, by: str = RESTART) -> int:
    """Every pending ask, of every item: at startup, nothing that was waiting is still asked."""
    rows = conn.execute("SELECT work_item_id, id FROM agent_asks WHERE state = ?", (PENDING,))
    return sum(settle(conn, wid, i, by) for wid, i in rows.fetchall())


def answer(
    conn: sqlite3.Connection,
    wid: str,
    ask_id: str,
    *,
    allow: bool,
    device_id: str | None,
    device_agent: str | None,
):
    """A person's answer. The ask's row when this call decided it; otherwise its state, as
    a string (`"unknown"` for an id this item does not have): the first answer wins, and a
    late one is refused. An ask past its time is ended as a timeout here, and `LAPSED` says
    so: the caller tells the agent, as the clock would have."""
    ask = _get(conn, wid, ask_id)
    if ask is None:
        return "unknown"
    cur = conn.execute(
        "UPDATE agent_asks SET state = ?, decided_by = ?, reason = ?, device_id = ?, "
        "device_agent = ?, decided_at = ?, input = substr(input, 1, ?) "
        "WHERE work_item_id = ? AND id = ? AND state = ? "
        "AND julianday(expires_at) > julianday(?)",
        (
            ALLOWED if allow else DENIED,
            PERSON,
            "the person allowed it" if allow else "the person declined it",
            device_id,
            device_agent,
            _now(),
            DECIDED_INPUT,
            wid,
            ask_id,
            PENDING,
            _now(),
        ),
    )
    if cur.rowcount != 1:
        # Past its time, and no desk timer ran. Ended here, so the caller says who lost.
        if settle(conn, wid, ask_id, TIMEOUT):
            return LAPSED
        return _get(conn, wid, ask_id)["state"]
    done = _get(conn, wid, ask_id)
    _decision(conn, done, allow, PERSON, done["reason"])
    return done


def lose(conn: sqlite3.Connection, wid: str, ask_id: str) -> bool:
    """A person's answer that could not be sent to the agent: the ask reads `expired`, and a
    corrective decision says the agent was never told. True when it rewrote the row."""
    ask = _get(conn, wid, ask_id)
    if ask is None:
        return False
    cur = conn.execute(
        "UPDATE agent_asks SET state = ?, decided_by = ?, reason = ? "
        "WHERE work_item_id = ? AND id = ? AND state IN (?, ?) AND decided_by = ?",
        (EXPIRED, LOST, _WHY[LOST], wid, ask_id, ALLOWED, DENIED, PERSON),
    )
    if cur.rowcount != 1:
        return False
    _decision(conn, ask, False, LOST, _WHY[LOST])
    return True


def _lapsed(ask: dict) -> bool:
    return ask["state"] == PENDING and datetime.fromisoformat(
        ask["expires_at"]
    ) <= datetime.fromisoformat(_now())


def for_item(conn: sqlite3.Connection, wid: str) -> list[dict]:
    """The item's asks, oldest first. A read: a pending ask past its time (no desk timer ran,
    or the server was down) reads as expired by timeout, and is written so when someone acts
    on it (`answer`) or the server starts (`expire_all`)."""
    out = []
    for r in conn.execute(
        "SELECT * FROM agent_asks WHERE work_item_id = ? ORDER BY rowid", (wid,)
    ).fetchall():
        d = dict(r)
        d["tools"] = json.loads(d["tools"])
        if _lapsed(d):
            d |= {"state": EXPIRED, "decided_by": TIMEOUT, "reason": _WHY[TIMEOUT]}
        if d["state"] != PENDING and len(d["input"]) > DECIDED_INPUT:
            d["input"] = d["input"][:DECIDED_INPUT]
        out.append(d)
    return out


def pending(conn: sqlite3.Connection, wid: str) -> bool:
    """Does the item have an ask still waiting for its person, and still in time?"""
    return wid in pending_items(conn, wid)


def by_frame(conn: sqlite3.Connection, wid: str, frame_id: str) -> str | None:
    """The id of the pending ask the driver calls `frame_id`, for the item."""
    row = conn.execute(
        "SELECT id FROM agent_asks WHERE work_item_id = ? AND frame_id = ? AND state = ? "
        "ORDER BY rowid DESC",
        (wid, frame_id, PENDING),
    ).fetchone()
    return row[0] if row is not None else None


def refused(conn: sqlite3.Connection, wid: str, sid: str, tool: str, reason: str) -> None:
    """The policy refused to ask about a frame the driver sent (it holds no row): one
    `permission_decision`, so the refusal is on the record."""
    events.append(
        conn,
        wid,
        SessionEvent.PERMISSION_DECISION,
        {
            "session_id": sid,
            "node_id": node_of(conn, wid, sid),
            "tool": tool,
            "decision": "deny",
            "reason": reason,
            "harness": None,
            "cli_tool": None,
            "grant": None,
            "decided_by": POLICY,
        },
    )


def get(conn: sqlite3.Connection, wid: str, ask_id: str):
    return _get(conn, wid, ask_id)


def pending_items(conn: sqlite3.Connection, wid: str | None = None) -> set[str]:
    """The items with an ask still waiting for a person and still in time (`wid`: just that
    one): one read for the board's list."""
    return {
        r[0]
        for r in conn.execute(
            "SELECT DISTINCT work_item_id FROM agent_asks WHERE state = ? "
            "AND julianday(expires_at) > julianday(?) AND (? IS NULL OR work_item_id = ?)",
            (PENDING, _now(), wid, wid),
        )
    }
