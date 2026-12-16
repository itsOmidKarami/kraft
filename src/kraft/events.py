from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime

from kraft import redact
from kraft.vocab import BY_VALUE, EventType


def _now() -> str:
    return datetime.now(UTC).isoformat()


def append(
    conn: sqlite3.Connection,
    work_item_id: str,
    type: EventType,
    payload: dict,
    *,
    node_id: str | None = None,
) -> int:
    """Append one event. `node_id` defaults to the payload's own `node_id` or
    `node` key (whichever is a string) -- which covers every emitter that
    already names its node in its payload without touching its call. An
    emitter that knows its node but does not name it in the payload passes
    `node_id=` explicitly (Kraft UI v2 · B13). A `type` outside `kraft.vocab`'s
    event families is refused: a misspelled type would be written and never
    read."""
    if type not in BY_VALUE:
        raise ValueError(f"{type!r} is not an event type")
    if node_id is None:
        default = payload.get("node_id", payload.get("node"))
        node_id = default if isinstance(default, str) else None
    cur = conn.execute(
        "INSERT INTO events (work_item_id, type, payload, node_id, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (work_item_id, type, redact.redact(json.dumps(payload)), node_id, _now()),
    )
    return cur.lastrowid


def amend(conn: sqlite3.Connection, seq: int, payload: dict) -> None:
    """Replace the payload of the event at `seq`, redacted as `append` does.

    For the one record a measurement writes and then completes
    (`findings_measured`, amended when a declined early start continues it)."""
    conn.execute(
        "UPDATE events SET payload = ? WHERE seq = ?", (redact.redact(json.dumps(payload)), seq)
    )


def read_after(
    conn: sqlite3.Connection,
    after_seq: int,
    work_item_id: str | None = None,
    *,
    limit: int | None = None,
) -> list[dict]:
    """Events after `after_seq`, oldest first. `limit`, when given, caps it to
    the first `limit` of them (`GET /work-items/{id}/events`, Kraft UI v2 ·
    B13's paging)."""
    return decode(read_rows_after(conn, after_seq, work_item_id, limit=limit))


def read_rows_after(
    conn: sqlite3.Connection,
    after_seq: int,
    work_item_id: str | None = None,
    *,
    limit: int | None = None,
) -> list[sqlite3.Row]:
    """`read_after`'s rows before their payloads are decoded: the part that needs the
    connection. `decode` turns them into events, on any thread."""
    sql = "SELECT seq, work_item_id, type, payload, node_id, created_at FROM events WHERE seq > ?"
    params: tuple = (after_seq,)
    if work_item_id is not None:
        sql += " AND work_item_id = ?"
        params += (work_item_id,)
    sql += " ORDER BY seq ASC"
    if limit is not None:
        sql += " LIMIT ?"
        params += (limit,)
    return conn.execute(sql, params).fetchall()


def decode(rows: list[sqlite3.Row]) -> list[dict]:
    """Event dicts from `read_rows_after`'s rows (JSON-decodes every payload)."""
    return [_row_dict(r) for r in rows]


def last_seq(conn: sqlite3.Connection, work_item_id: str) -> int:
    """The newest event's seq on `work_item_id`, 0 with none: a turn's cursor."""
    return int(
        conn.execute(
            "SELECT COALESCE(MAX(seq), 0) FROM events WHERE work_item_id = ?", (work_item_id,)
        ).fetchone()[0]
    )


def read_before(
    conn: sqlite3.Connection,
    before_seq: int,
    work_item_id: str,
    *,
    limit: int,
) -> list[dict]:
    """The last `limit` events with `seq < before_seq`, returned oldest first
    (the same row shape `read_after` returns) -- paging backward through a
    work item's timeline."""
    rows = conn.execute(
        "SELECT seq, work_item_id, type, payload, node_id, created_at FROM events "
        "WHERE work_item_id = ? AND seq < ? ORDER BY seq DESC LIMIT ?",
        (work_item_id, before_seq, limit),
    ).fetchall()
    return [_row_dict(r) for r in reversed(rows)]


def _row_dict(r: sqlite3.Row) -> dict:
    return {
        "seq": r["seq"],
        "work_item_id": r["work_item_id"],
        "type": r["type"],
        "payload": json.loads(r["payload"]),
        "node_id": r["node_id"],
        "created_at": r["created_at"],
    }
