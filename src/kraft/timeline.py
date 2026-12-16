"""The timeline fold: an item's event log folded into visits, quiet stretches, ticks and
frames. Pure: rows in, dicts out; the route reads the database and passes the events.

The status, stop and gate rules are `kraft.item_rules` and `kraft.store.gates.fold_rounds`,
the same functions the live item detail calls, so a frame draws the past by the present's
rules."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from kraft.vocab import (
    ENDED,
    STOPPED,
    ChainEvent,
    GateEvent,
    WorkItemEvent,
    WorkItemStatus,
)

_S = WorkItemStatus
_STATUS_KEYS = ("status", "stop_kind", "retry_at")
#: The writes that are never refused: an ending is the one move an item may always make.
_ENDINGS = (
    WorkItemEvent.MANUALLY_COMPLETED,
    WorkItemEvent.CANCELLED,
    WorkItemEvent.COMPLETED,
    WorkItemEvent.ABANDONED,
)


@dataclass(frozen=True)
class Row:
    """The columns of a `work_items` row the page shows, rebuilt from events."""

    status: str
    stop_kind: str | None = None
    current_node_id: str | None = None
    active_node_id: str | None = None  # the node the walk last entered (`node_started`)
    retry_at: str | None = None
    archived_at: str | None = None
    takeover: dict | None = None
    paused_by_parent: bool = False
    queued: dict | None = None

    def __getitem__(self, key: str):  # `display_status` and `stop_core` read a row by key
        return getattr(self, key)


def _active() -> dict:
    return {"status": _S.ACTIVE.value, "retry_at": None}


def advance(row: Row, e: Mapping) -> Row:
    """`row` after event `e`. An event type this table does not name changes nothing."""
    t, p, at = e["type"], e["payload"], e["created_at"]
    ch: dict = {}
    if t == WorkItemEvent.CREATED:
        ch = {"status": p.get("status") or _S.PAUSED.value}
    elif t == WorkItemEvent.STATE_RECORDED:
        ch = {
            "status": p["status"],
            "stop_kind": p.get("stop_kind"),
            "current_node_id": p.get("node_id"),
            "retry_at": p.get("retry_at"),
        }
    elif t == ChainEvent.NODE_STARTED:
        ch = {"current_node_id": p["node_id"], "active_node_id": p["node_id"]}
        if row.status in (_S.WAITING, _S.RATE_LIMITED):
            ch |= _active()  # `mark_reentered` wrote no event before this one (old items)
    elif t in (WorkItemEvent.RESUMED, WorkItemEvent.RETRIED, ChainEvent.NODE_SKIPPED):
        ch = _active()
    elif t == GateEvent.APPROVED:
        ch = {"status": _S.ACTIVE.value}
    elif t == GateEvent.REJECTED:
        ch = {"status": p.get("to") or _S.ACTIVE.value}
        if p.get("cursor"):
            ch["current_node_id"] = p["cursor"]
    elif t == GateEvent.REQUESTED:
        ch = {"status": _S.NEEDS_HUMAN.value}
    elif t == WorkItemEvent.NEEDS_HUMAN:
        ch = {"status": _S.NEEDS_HUMAN.value, "stop_kind": p.get("kind"), "retry_at": None}
    elif t == WorkItemEvent.WAITING:
        slices = p.get("reason") == "slices"
        ch = {
            "status": _S.WAITING.value,
            "stop_kind": "slices" if slices else "wait",
            "retry_at": None if slices else p.get("retry_at"),
        }
    elif t == WorkItemEvent.RATE_LIMITED:
        ch = {
            "status": _S.RATE_LIMITED.value,
            "stop_kind": "rate_limit",
            "retry_at": p.get("retry_at"),
        }
    elif t in (
        WorkItemEvent.PAUSE_REQUESTED,
        WorkItemEvent.PAUSED_BY_BROKEN_BASE,
        WorkItemEvent.BLOCKED_BY_DEPENDENCY,
    ):
        ch = {"status": _S.PAUSED.value, "retry_at": None}
    elif t == WorkItemEvent.QUEUED:
        held = {k: p[k] for k in ("why", "held_by", "held_by_title") if k in p}
        ch = {
            "status": _S.QUEUED.value,
            "retry_at": None,
            "queued": {"verb": p.get("verb"), **held},
        }
    elif t == WorkItemEvent.BLOCKED:
        ch = {"status": _S.BLOCKED.value, "retry_at": None, "queued": {"verb": p.get("verb")}}
    elif t == WorkItemEvent.UNBLOCKED:
        ch = {"status": _S.QUEUED.value}
    elif t == WorkItemEvent.DEQUEUED:
        if p.get("to"):
            ch = {"status": p["to"]}
    elif t == WorkItemEvent.MANUALLY_COMPLETED:
        ch = {"status": _S.COMPLETED.value, "retry_at": None}
    elif t == WorkItemEvent.CANCELLED:
        ch = {"status": _S.ABANDONED.value, "retry_at": None}
    elif t == WorkItemEvent.COMPLETED:
        ch = {"status": _S.COMPLETED.value}
    elif t == WorkItemEvent.ABANDONED:
        ch = {"status": _S.ABANDONED.value}
    elif t == WorkItemEvent.ARCHIVED:
        ch = {"archived_at": at}
    elif t == WorkItemEvent.RESTORED:
        ch = {"archived_at": None}
    elif t == WorkItemEvent.TAKEOVER_STARTED:
        ch = {"takeover": {"since": at}}
    elif t == WorkItemEvent.TAKEOVER_ENDED:
        ch = {"takeover": None}
    elif t == WorkItemEvent.SLICE_PAUSED:
        ch = {"paused_by_parent": True}
    if not ch:
        return row
    if row.status in ENDED and t not in _ENDINGS:
        # `write_status` refuses every non-ending write on an ended item; endings are unguarded.
        ch = {k: v for k, v in ch.items() if k not in _STATUS_KEYS}
    new = replace(row, **ch)
    if new.status not in STOPPED:  # the one trigger, `work_items_stop_kind_clear`
        new = replace(new, stop_kind=None)
    # Deliberate normalisation, not the database's behaviour (Task 3, rule 3): no event
    # clears these two, so they are shown only while the status they belong to holds.
    if new.status not in (_S.QUEUED, _S.BLOCKED):
        new = replace(new, queued=None)
    if new.status != _S.PAUSED:
        new = replace(new, paused_by_parent=False)
    return new


def fold_row(events: Sequence[Mapping]) -> Row:
    """The row after every event, from a new item's start: paused, no node."""
    row = Row(status=_S.PAUSED.value)
    for e in events:
        row = advance(row, e)
    return row
