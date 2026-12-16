"""The hand-built event logs the timeline tests fold: `ev` makes one event, `START` a short run."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from kraft import timeline

T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
NOW = T0 + timedelta(days=1)
CHAIN = {
    "nodes": [
        {"id": "plan"},
        {"id": "build"},
        {"id": "review", "gate_after": "review"},
        {"id": "ship"},
    ]
}


def ev(seq, type_, payload=None, *, at=None):
    """An event `seq` stamped `at` seconds after T0 (default: ten seconds per seq)."""
    when = T0 + timedelta(seconds=seq * 10 if at is None else at)
    return {"seq": seq, "type": type_, "payload": payload or {}, "created_at": when.isoformat()}


def build(evs, now=NOW):
    return timeline.build(evs, chain=CHAIN, now=now)


def full(evs, now=NOW):
    return timeline.expand(build(evs, now)["frames"])


def session(seq, sid, node, hook, *, round=0, attempt=1):
    return ev(
        seq,
        "worker_session_created",
        {
            "session_id": sid,
            "node_id": node,
            "hook_point": hook,
            "round": round,
            "attempt": attempt,
            "thread": 1,
        },
    )


CREATED = ev(1, "work_item_created", {"title": "t", "repo": "r", "status": "paused"})
START = [CREATED, ev(2, "work_item_resumed"), ev(3, "node_started", {"node_id": "build"})]
