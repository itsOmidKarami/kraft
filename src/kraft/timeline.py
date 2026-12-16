"""The timeline fold: an item's event log folded into visits, quiet stretches, ticks and
frames. Pure: rows in, dicts out; the route reads the database and passes the events.

The status, stop and gate rules are `kraft.item_rules` and `kraft.store.gates.fold_rounds`,
the same functions the live item detail calls, so a frame draws the past by the present's
rules."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from kraft import item_rules, timeline_chain
from kraft.store import gates as gate_store
from kraft.store import passes as pass_store
from kraft.vocab import (
    ENDED,
    GATE_CLOSED,
    STOPPED,
    ChainEvent,
    DisplayStatus,
    EscalationEvent,
    GateEvent,
    SessionEvent,
    SettingsEvent,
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


def _status(value) -> str | None:
    """`value` as a status this build knows, else None. A payload names the status a writer
    meant; a log can hold one a later build renamed or never wrote."""
    try:
        return WorkItemStatus(value).value
    except (ValueError, TypeError):
        return None


def advance(row: Row, e: Mapping) -> Row:
    """`row` after event `e`. An event type this table does not name changes nothing."""
    t, p, at = e["type"], e["payload"], e["created_at"]
    # The fold never fails on history: a key an old event lacks reads as absent, and an event
    # whose payload is its status (a state record, a dequeue's `to`) is skipped, like an
    # unknown type, when that status is not one this build knows.
    ch: dict = {}
    if t == WorkItemEvent.CREATED:
        ch = {"status": _status(p.get("status")) or _S.PAUSED.value}
    elif t == WorkItemEvent.STATE_RECORDED:
        if (status := _status(p.get("status"))) is not None:
            ch = {
                "status": status,
                "stop_kind": p.get("stop_kind"),
                "current_node_id": p.get("node_id"),
                "retry_at": p.get("retry_at"),
            }
    elif t == ChainEvent.NODE_STARTED:
        if node := p.get("node_id"):
            ch = {"current_node_id": node, "active_node_id": node}
            if row.status in (_S.WAITING, _S.RATE_LIMITED):
                ch |= _active()  # `mark_reentered` wrote no event before this one (old items)
    elif t in (WorkItemEvent.RESUMED, WorkItemEvent.RETRIED, ChainEvent.NODE_SKIPPED):
        ch = _active()
    elif t == GateEvent.APPROVED:
        ch = {"status": _S.ACTIVE.value}
    elif t == GateEvent.REJECTED:
        # A rejection is one whatever `to` says, and it closes the gate and ends its round in
        # every other rule; an unreadable `to` reads as an absent one (what every rejection
        # before `to` was recorded did): the item is active again.
        ch = {"status": _status(p.get("to")) or _S.ACTIVE.value}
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
        if to := _status(p.get("to")):
            ch = {"status": to}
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


#: Events of one write are microseconds apart; a frame is cut after an event unless the
#: next one follows it by less than this. A timing rule, not a guarantee: two real writes
#: inside it collapse into one frame. Visits and quiet stretches do not use it: they read
#: the state after every event.
WRITE_GAP = timedelta(milliseconds=50)

_SESSION_STATUS = {
    SessionEvent.WORKER_SESSION_STARTED: "running",
    SessionEvent.WORKER_SESSION_PAUSED: "paused",
    SessionEvent.SESSION_UNKNOWN: "unknown",
}
_SESSION_EVENTS = (
    *_SESSION_STATUS,
    SessionEvent.WORKER_SESSION_CREATED,
    SessionEvent.WORKER_SESSION_EXITED,
)
_SESSION_KEYS = ("id", "node_id", "hook_point", "round", "attempt", "status")
_HEAVY = (
    "gate_rounds",
    "node_passes",
    "skipped_paths",
    "chain",
    "node_overrides",
    "policy_override",
    "agent_overrides",
)
#: What each override reads as when unset, as `store.work_item_payload` decodes the columns.
_EMPTY = {"node_overrides": {}, "policy_override": None, "agent_overrides": None}
#: event type -> (the frame key it sets, the payload key that carries the full new value)
_OVERRIDES = {
    SettingsEvent.NODE_OVERRIDES_CHANGED: ("node_overrides", "overrides"),
    SettingsEvent.POLICY_OVERRIDE_CHANGED: ("policy_override", "policy"),
    SettingsEvent.AGENT_OVERRIDES_CHANGED: ("agent_overrides", "overrides"),
}
_CONTENTS = ("review", "threads", "first_threads")  # fetched live, not folded


def _without_contents(rounds: dict[str, list[dict]]) -> dict[str, list[dict]]:
    return {
        g: [{k: v for k, v in r.items() if k not in _CONTENTS} for r in rs]
        for g, rs in rounds.items()
    }


class _Fold:
    """The state `build` carries from event to event. `state` is the light read made after
    every event; `frame` is the heavy snapshot made only where a write ends."""

    def __init__(self, chain: dict, now: datetime, overrides: Mapping | None = None):
        self.chain, self.now = chain, now
        self.overrides = dict(overrides or _EMPTY)
        self.order = [n["id"] for n in chain.get("nodes") or []]
        self.row = Row(status=WorkItemStatus.PAUSED.value)
        self.sessions: dict[str, dict] = {}
        self.boundaries: list[dict] = []
        self.skipped_paths: set[str] = set()
        self.skipped_nodes: dict[str, str] = {}
        self.completed: set = set()
        # A rule is recomputed only after an event that can change its answer.
        self.dirty = {"pending": True, "stop": True, "sessions": True, "rounds": True}
        self.saw_clock = False
        self.inferred: list[int] = []  # the `seq` of each event whose status the fold worked out
        self.message_at: str | None = None  # the newest `escalation_message`
        self._pending: str | None = None
        self._stop: tuple = (None, False)
        self._sessions_out: list[dict] = []
        self._node_passes: dict = {}
        self._rounds: dict = {}

    def _inferred(self, e: Mapping) -> bool:
        """Whether this event's new status is one the fold had to work out, because an older
        build recorded none: the three cases `advance` can tell by the event and the row alone.
        (A creation with no status is not one: it was `paused`, as `advance` reads it.)"""
        t, p = e["type"], e["payload"]
        if t in (GateEvent.REJECTED, WorkItemEvent.DEQUEUED):
            return _status(p.get("to")) is None
        if t == ChainEvent.NODE_STARTED:
            return bool(p.get("node_id")) and self.row.status in (_S.WAITING, _S.RATE_LIMITED)
        return False

    def use(self, chain: dict) -> None:
        """Fold the next events on `chain`: a revision or a fork changed it. Passes are numbered
        by the chain's node order, so they are worked out again."""
        if chain is not self.chain:
            self.chain = chain
            self.order = [n["id"] for n in chain.get("nodes") or []]
            self.dirty["sessions"] = True

    def take(self, e: Mapping) -> None:
        t, p = e["type"], e["payload"]
        if t in _OVERRIDES:
            key, field = _OVERRIDES[t]
            self.overrides[key] = p.get(field) or _EMPTY[key]
        if self._inferred(e):
            self.inferred.append(e["seq"])
        before = self.row.status
        self.row = advance(self.row, e)
        if self.row.status != before:  # `stop_payload` reads the status
            self.dirty["stop"] = True
        if t in _SESSION_EVENTS:
            self._session_event(e)
            self.dirty["stop"] = True
        if t in pass_store.PASS_BOUNDARIES:
            self.boundaries.append({"type": t, "payload": p, "created_at": e["created_at"]})
            self.dirty["sessions"] = True
        if t == ChainEvent.SCOPE_SKIPPED:
            if p.get("path"):
                self.skipped_paths.add(p["path"])
                self.dirty["sessions"] = True
        elif t == ChainEvent.NODE_SKIPPED:
            if p.get("node_id"):
                self.skipped_nodes[p["node_id"]] = e["created_at"]
                self.dirty["sessions"] = True
        elif t == ChainEvent.RUN_FORKED:  # a fork starts with none skipped
            self.skipped_paths.clear()
            self.skipped_nodes.clear()
            self.dirty["sessions"] = True
        elif t == ChainEvent.NODE_COMPLETED:
            self.completed.add(p.get("node_id"))
        if t == GateEvent.REQUESTED or t in GATE_CLOSED:
            self.dirty["pending"] = True
        if t in gate_store.ROUND_EVENT_TYPES:
            self.dirty["rounds"] = True
        if t in item_rules.STOP_BOUNDARY:
            self.dirty["stop"] = True
        if t == EscalationEvent.ESCALATION_MESSAGE:
            self.message_at = e["created_at"]
            self.dirty["stop"] = True

    def _session_event(self, e: Mapping) -> None:
        t, p = e["type"], e["payload"]
        sid = p.get("session_id")
        if t == SessionEvent.WORKER_SESSION_CREATED:
            if sid is None:
                return
            # What the `worker_sessions` columns hold for a session an older build made:
            # `round` 0 and `attempt` 1 (the schema's defaults). Neither was always logged.
            self.sessions[sid] = {
                "id": sid,
                "node_id": p.get("node_id") or "",
                "hook_point": p.get("hook_point") or "",
                "round": p.get("round", 0),
                "attempt": p.get("attempt", 1),
                "status": "pending",
                "repository": None,
                "created_at": e["created_at"],
            }
        elif sid in self.sessions:
            self.sessions[sid]["status"] = (
                p.get("status") or "unknown"
                if t == SessionEvent.WORKER_SESSION_EXITED
                else _SESSION_STATUS[t]
            )
        self.dirty["sessions"] = True

    def state(
        self,
        evs: Sequence[Mapping],
        i: int,
        clock: datetime,
        *,
        last: bool,
        slices: dict | None = None,
    ) -> dict:
        """The light state after event `i`, read at `clock`: all `_spans` needs. Made for every
        event, whether or not a frame is cut there. `slices` is the group's counts at this
        moment: a slice that needs a person puts the item under Needs you."""
        e = evs[i]
        if last:
            self.dirty["stop"] = True  # the clock may have moved since it was last read
        if self.dirty["pending"]:
            self._pending = item_rules.pending_gate_in(evs, i + 1)
            self.dirty["pending"] = False
        if self.dirty["stop"]:
            self.saw_clock = False

            def session_status_of(sid):
                s = self.sessions.get(sid)
                if s is None:
                    self.saw_clock = True  # no row: `turn_live` falls back to the clock
                return s["status"] if s else None

            self._stop = item_rules.stop_episode(
                evs, self.row.status, session_status_of, clock, upto=i + 1
            )
            # An answer that fell back on the launch window changes with the clock: read it
            # again at the next event, until the window has closed at that event's own time.
            self.dirty["stop"] = self.saw_clock and self._window_open(clock)
        row = self.row
        kind = item_rules.stop_kind(row.stop_kind, row.status, self._pending, self._stop[0])
        shown = item_rules.display_status(
            row, kind, self._stop[1], self._pending, slices, taken_over=row.takeover is not None
        )
        return {
            "seq": e["seq"],
            "index": i + 1,
            "at": e["created_at"],
            "type": e["type"],
            "status": row.status,
            "active_node_id": row.active_node_id,
            "display_status": str(shown),
        }

    def frame(self, st: dict, evs: Sequence[Mapping], i: int, group: tuple | None = None) -> dict:
        """The full frame after event `i`, from its light state `st`. `group` is a slice group's
        `(slices, children)` at this moment, None for an item with no group."""
        if self.dirty["sessions"]:
            rows = list(self.sessions.values())
            numbered, by_node = pass_store.number_passes(rows, self.boundaries, self.order)
            cut = item_rules.cut_short_ids(rows, frozenset(self.skipped_paths), self.skipped_nodes)
            self._sessions_out = [
                {
                    **{k: s[k] for k in _SESSION_KEYS},
                    **({"pass": numbered[s["id"]]} if s["id"] in numbered else {}),
                    "skipped": s["id"] in cut,
                }
                for s in rows
            ]
            self._node_passes = {n: ps for n, ps in by_node.items() if len(ps) > 1}
            self.dirty["sessions"] = False
        if self.dirty["rounds"]:
            self._rounds = _without_contents(gate_store.fold_rounds(evs, i + 1))
            self.dirty["rounds"] = False
        row = self.row
        core = item_rules.stop_core(row, self._sessions_out, self._pending, self._stop[0])
        if core is not None:
            core.pop("scope")
        return {
            "seq": st["seq"],
            "index": st["index"],
            "at": st["at"],
            "type": st["type"],
            "status": row.status,
            "stop_kind": row.stop_kind,
            "current_node_id": row.current_node_id,
            "active_node_id": row.active_node_id,
            "retry_at": row.retry_at,
            "archived_at": row.archived_at,
            "takeover": row.takeover,
            "paused_by_parent": row.paused_by_parent,
            # The live detail answers `queued` only while the item is queued. The row keeps a
            # blocked item's request (`work_item_unblocked` queues it again with it), but a
            # blocked frame shows none, as the live detail does (the oracle's `blocked` row).
            "queued": row.queued if row.status == WorkItemStatus.QUEUED else None,
            "display_status": st["display_status"],
            "stop": core,
            "pending_gate": self._pending,
            "summary": item_rules.summary(self.chain, self.completed, row, self._sessions_out),
            "gate_rounds": self._rounds,
            "node_passes": self._node_passes,
            "skipped_paths": sorted(self.skipped_paths),
            "worker_sessions": self._sessions_out,
            "chain": self.chain,
            **self.overrides,
            **({"child_id": st["child_id"]} if st.get("child_id") else {}),
            **({"slices": group[0], "children": group[1]} if group else {}),
        }

    def _window_open(self, clock: datetime) -> bool:
        """Whether the newest `escalation_message` is still inside the launch window at `clock`."""
        if self.message_at is None:
            return False
        age = clock - datetime.fromisoformat(self.message_at)
        return age.total_seconds() < item_rules.LAUNCH_WINDOW_S

    def clock_sensitive(self) -> bool:
        """Whether the last answer would change if `now` moved on: the launch window decided
        it (an `escalation_message` with no session row) and is still open."""
        return self.saw_clock and self._window_open(self.now)


NOT_STARTED = "not_started"  # a child in the current generation with no event yet


@dataclass(frozen=True)
class Child:
    """One slice child of the item being folded: its row's `slice_key` and `title`, and its own
    events."""

    id: str
    slice_key: int | None
    title: str
    events: Sequence[Mapping]


class _Kids:
    """The slice group's children, each folded by the rules of an item of its own over its own
    events, so one child's gate or stop never reads as the parent's."""

    def __init__(self, children: Sequence[Child], now: datetime):
        self.meta = {c.id: c for c in children}
        self.folds = {c.id: _Fold({"nodes": []}, now) for c in children}
        self.seen: dict[str, list] = {c.id: [] for c in children}
        self.ids: list[str] = []  # the current generation's children (`slices_forked`)
        self.forked = False  # a `slices_forked` has been folded: the frames are a group's
        self._read: tuple[list[dict], dict | None] = ([], None)
        self._stale = True

    def take(self, cid: str, e: Mapping) -> None:
        self.seen[cid].append(e)
        self.folds[cid].take(e)
        self._stale = True

    def fork(self, payload: Mapping) -> None:
        self.ids = [c for c in payload.get("children") or [] if c in self.meta]
        self.forked = True
        self._stale = True

    def read(self, clock: datetime, last: bool) -> tuple[list[dict], dict | None]:
        """`(children, slices)` now. Read again only after a child's event or a `slices_forked`,
        and at the last event (which is read at `now`): a parent's own events reuse the reading,
        so a child's state is one clock reading earlier than a live page's, and the cost does not
        grow with the parent's events."""
        if not (self._stale or last):
            return self._read
        out = []
        for cid in self.ids:
            meta, seen = self.meta[cid], self.seen[cid]
            if not seen:
                out.append(
                    {
                        "id": cid,
                        "title": meta.title,
                        "slice_key": meta.slice_key,
                        "status": NOT_STARTED,
                        "current_node_id": None,
                        "display_status": NOT_STARTED,
                        "takeover": None,
                    }
                )
                continue
            fold = self.folds[cid]
            shown = fold.state(seen, len(seen) - 1, clock, last=last)["display_status"]
            out.append(
                {
                    "id": cid,
                    "title": meta.title,
                    "slice_key": meta.slice_key,
                    "status": fold.row.status,
                    "current_node_id": fold.row.current_node_id,
                    "display_status": shown,
                    "takeover": fold.row.takeover,
                }
            )
        views = sorted(out, key=lambda c: (c["slice_key"] is None, c["slice_key"] or 0))
        counted = [
            {**v, "status": "queued" if v["status"] == NOT_STARTED else v["status"]} for v in views
        ]
        taken = {v["id"] for v in views if v["takeover"]}
        slices = item_rules.slice_counts(counted, taken) if views else None
        self._read, self._stale = (views, slices), False
        return self._read

    def clock_sensitive(self) -> bool:
        return any(f.clock_sensitive() for f in self.folds.values())


def _group_changes(f: Mapping, before: Mapping | None) -> dict:
    """The wire keys of a group's frame `f` against `before`, the previous frame of the same
    group (None for its first): `slices` when the counts changed, `children` as only those new or
    changed since `before`, and `child_ids` when the current children or their order changed.
    `expand` puts the full list back."""
    out: dict = {}
    if before is None or f["slices"] != before["slices"]:
        out["slices"] = f["slices"]
    known = {k["id"]: k for k in before["children"]} if before else {}
    changed = [k for k in f["children"] if known.get(k["id"]) != k]
    if changed or before is None:
        out["children"] = changed
    ids = [k["id"] for k in f["children"]]
    if before is None or ids != [k["id"] for k in before["children"]]:
        out["child_ids"] = ids
    return out


def _at(e: Mapping) -> datetime:
    return datetime.fromisoformat(e["created_at"])


def build(
    events: Sequence[Mapping],
    *,
    chain: dict,
    now: datetime,
    history: timeline_chain.History | None = None,
    overrides: Mapping | None = None,
    children: Sequence[Child] = (),
) -> dict:
    """Fold `events` (one item's, oldest first, payloads decoded) into the timeline.

    `chain` is `store.chain_view(row)`, the chain the item runs now: the fallback when no
    `history` says what it ran at each event. `overrides` is the row's `node_overrides`,
    `policy_override` and `agent_overrides`, which stand until an event changes them. `now` is
    the clock the last event's state and frame are read at, every earlier one is read at its own
    event time. The log is read once and passed to every rule by index. `children` are a slice
    parent's children (every generation), each with its own events: they are folded apart, and a
    child's event cuts a frame of the parent."""
    evs = list(events)
    hist = history or timeline_chain.single(chain)
    log = timeline_chain.Log.of(evs)
    first_change: dict[str, int] = {}
    for e in evs:
        if e["type"] in _OVERRIDES:
            first_change.setdefault(_OVERRIDES[e["type"]][0], e["seq"])
    # The row holds what the item has now. Intake never records what it was filed with, so a
    # value an event changed starts empty (and its stretch is a gap); one none changed is exact.
    current = overrides or {}
    start = {k: _EMPTY[k] if k in first_change else current.get(k, _EMPTY[k]) for k in _EMPTY}
    fold = _Fold(hist.spans[0].chain, now, start)
    kids = _Kids(children, now)
    stream = sorted(
        [(e["seq"], None, e) for e in evs]
        + [(e["seq"], c.id, e) for c in children for e in c.events],
        key=lambda x: x[0],  # `seq` is global: one table, AUTOINCREMENT
    )
    states: list[dict] = []
    full_frames: list[dict] = []
    previous: dict | None = None
    taken = 0  # the parent's events folded so far
    for k, (seq, cid, e) in enumerate(stream):
        last = k == len(stream) - 1
        clock = now if last else _at(e)
        if cid is None:
            fold.use(hist.at(seq).chain)
            fold.take(e)
            taken += 1
            if e["type"] == WorkItemEvent.SLICES_FORKED:
                kids.fork(e["payload"])
        else:
            kids.take(cid, e)
        if taken == 0:
            continue  # a child's event before the parent's first: nothing of the parent to draw
        views, slices = kids.read(clock, last)
        i = taken - 1
        # plain `last`: a child's event must not mark the parent's stop dirty
        st = fold.state(evs, i, clock, last=last, slices=slices)
        if cid is not None:  # the state after a child's event: its place on the parent's scale
            st = {**st, "seq": seq, "index": taken, "at": e["created_at"], "type": e["type"]}
            st["child_id"] = cid
        states.append(st)
        if not last and _at(stream[k + 1][2]) - _at(e) < WRITE_GAP:
            continue  # the next event belongs to this write: no frame, but the state is kept
        frame = fold.frame(st, evs, i, (slices, views) if kids.forked else None)
        if previous is not None and _content(frame) == _content(previous):
            continue
        full_frames.append(frame)
        previous = frame
    visits, quiet = _spans(states, hist.rank)
    for mark in _marks(evs):
        home = next(
            (
                v
                for v in visits
                if v["start_seq"] <= mark["start_seq"]
                and (v["end_seq"] is None or mark["start_seq"] < v["end_seq"])
            ),
            None,
        )
        if home is not None:  # a session made while the item was between nodes belongs to no visit
            home["marks"].append(mark)
    gaps = [*hist.gaps]
    for seq in fold.inferred:
        if g := timeline_chain.gap("status_inferred", log.span(seq, seq + 1)):
            gaps.append(g)
    for key, seq in first_change.items():
        if g := timeline_chain.gap(f"{key}_unrecorded", log.span(0, seq)):
            gaps.append(g)
    gaps.sort(key=lambda g: (g["start_index"], g["kind"]))
    return {
        "last_seq": stream[-1][0] if stream else 0,
        "events_total": len(evs),
        "children_events_total": sum(len(c.events) for c in children),
        "clock_sensitive": bool(stream) and (fold.clock_sensitive() or kids.clock_sensitive()),
        "visits": visits,
        "quiet": quiet,
        "ticks": _ticks(evs),
        "frames": _compact(full_frames),
        "gaps": gaps,
        "changes": list(hist.changes),
    }


_QUIET = (WorkItemStatus.PAUSED, WorkItemStatus.QUEUED, WorkItemStatus.BLOCKED)
_SEGMENT = {
    DisplayStatus.RUNNING: "working",
    DisplayStatus.WAITING: "waiting",
    DisplayStatus.NEEDS_YOU: "you",
    DisplayStatus.ESCALATED: "you",
    DisplayStatus.TAKEN_OVER: "you",
    DisplayStatus.FAILED: "failed",
}


def _ticks(evs: Sequence[Mapping]) -> list[dict]:
    return [
        {
            "seq": e["seq"],
            "index": i,
            "at": e["created_at"],
            "node_id": e["payload"].get("node_id"),
            "task": e["payload"].get("task"),
            "total": e["payload"].get("total"),
            "title": e["payload"].get("title"),
        }
        for i, e in enumerate(evs, 1)
        if e["type"] == WorkItemEvent.PLAN_PROGRESS
    ]


def _seconds(start: str, end: str | None) -> int | None:
    if end is None:
        return None
    return int((datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds())


def _label(s: Mapping) -> tuple | None:
    """What a state is part of: a quiet stretch of its status, a segment of its node and
    kind, or nothing (ended, no node yet, a status with no kind)."""
    if s["status"] in _QUIET:
        return ("quiet", s["status"])
    node, kind = s["active_node_id"], _SEGMENT.get(s["display_status"])
    if s["status"] in ENDED or node is None or kind is None:
        return None
    return ("segment", node, kind)


IDLE = timedelta(minutes=30)
_MARK_ENDS = {
    SessionEvent.WORKER_SESSION_PAUSED: "paused",
    SessionEvent.SESSION_UNKNOWN: "unknown",
}


def _marks(evs: Sequence[Mapping]) -> list[dict]:
    """One mark for each worker session: from its `worker_session_created` to the exit, pause or
    `session_unknown` that ends it, matched by session id (an exit carries no node)."""
    open_: dict[str, dict] = {}
    out: list[dict] = []
    for index, e in enumerate(evs, 1):
        t, p = e["type"], e["payload"]
        sid = p.get("session_id")
        if sid is None:
            continue
        if t == SessionEvent.WORKER_SESSION_CREATED:
            mark = {
                "session_id": sid,
                "node_id": p.get("node_id"),
                "hook_point": p.get("hook_point"),
                "round": p.get("round", 0),
                "attempt": p.get("attempt", 1),
                "status": None,
                "start": e["created_at"],
                "end": None,
                "start_seq": e["seq"],
                "end_seq": None,
                "start_index": index,
                "end_index": None,
            }
            open_[sid] = mark
            out.append(mark)
        elif sid in open_ and (t == SessionEvent.WORKER_SESSION_EXITED or t in _MARK_ENDS):
            mark = open_.pop(sid)
            exited = t == SessionEvent.WORKER_SESSION_EXITED
            status = (p.get("status") or "unknown") if exited else _MARK_ENDS[t]
            mark |= {
                "status": status,
                "end": e["created_at"],
                "end_seq": e["seq"],
                "end_index": index,
            }
    return out


def _idle(states: Sequence[Mapping], first: int, last: int) -> list[dict]:
    """The stretches of over `IDLE` between two consecutive states of one segment (`first`..`last`,
    and the state after it, where the segment ends). The open tail after the final state is not
    one: it depends on the clock. The caller asks only for `working` segments."""
    out = []
    for j in range(first, last + 1):
        if j + 1 >= len(states):
            break
        a, b = states[j], states[j + 1]
        if datetime.fromisoformat(b["at"]) - datetime.fromisoformat(a["at"]) > IDLE:
            out.append(
                {
                    "start": a["at"],
                    "end": b["at"],
                    "start_seq": a["seq"],
                    "end_seq": b["seq"],
                    "start_index": a["index"],
                    "end_index": b["index"],
                    "seconds": _seconds(a["at"], b["at"]),
                }
            )
    return out


def _spans(
    states: Sequence[Mapping], rank: Callable[[str, int], int]
) -> tuple[list[dict], list[dict]]:
    """(visits, quiet) from the per-event `states`: each state holds until the next event.
    `rank(node, seq)` is the node's place in the chain as it stood at event `seq`."""
    runs: list[list] = []  # [label, first index, last index] of consecutive equal labels
    for i, s in enumerate(states):
        label = _label(s)
        if runs and runs[-1][0] == label:
            runs[-1][2] = i
        else:
            runs.append([label, i, i])
    visits: list[dict] = []
    quiet: list[dict] = []
    for label, first, last in runs:
        if label is None:
            continue
        a = states[first]
        b = states[last + 1] if last + 1 < len(states) else None
        end, end_seq, end_index = (b["at"], b["seq"], b["index"]) if b else (None, None, None)
        span = {
            "start": a["at"],
            "end": end,
            "start_seq": a["seq"],
            "end_seq": end_seq,
            "start_index": a["index"],
            "end_index": end_index,
        }
        if label[0] == "quiet":
            quiet.append({"kind": label[1], **span, "seconds": _seconds(a["at"], end)})
            continue
        _, node, kind = label
        if not visits or visits[-1]["node_id"] != node:
            earlier = [j for j, v in enumerate(visits) if v["node_id"] == node]
            back = bool(earlier) and any(
                rank(v["node_id"], a["seq"]) > rank(node, a["seq"])
                for v in visits[earlier[-1] + 1 :]
            )
            visits.append(
                {"node_id": node, "send_back": back, "segments": [], "marks": [], "idle": []}
            )
        visits[-1]["segments"].append({"kind": kind, **span})
        if kind == "working":  # a `you` or `waiting` segment is the long wait itself
            visits[-1]["idle"].extend(_idle(states, first, last))
    totals: dict[str, int] = {}
    for v in visits:
        totals[v["node_id"]] = totals.get(v["node_id"], 0) + 1
    seen: dict[str, int] = {}
    for v in visits:
        seen[v["node_id"]] = seen.get(v["node_id"], 0) + 1
        first, lastseg = v["segments"][0], v["segments"][-1]
        v.update(
            number=seen[v["node_id"]],
            of=totals[v["node_id"]],
            start=first["start"],
            end=lastseg["end"],
            start_seq=first["start_seq"],
            end_seq=lastseg["end_seq"],
            start_index=first["start_index"],
            end_index=lastseg["end_index"],
            open=lastseg["end"] is None,
        )
    return visits, quiet


def _content(frame: dict) -> dict:
    skip = ("seq", "index", "at", "type", "child_id")
    return {k: v for k, v in frame.items() if k not in skip}


def _compact(frames: list[dict]) -> list[dict]:
    """Full frames to the wire shape: the heavy keys only where they changed, and only the
    sessions (and a group's children) that are new or changed since the previous frame."""
    out: list[dict] = []
    prev: dict | None = None
    skip = ("worker_sessions", "slices", "children")
    for f in frames:
        c = {k: v for k, v in f.items() if k not in _HEAVY and k not in skip}
        for key in _HEAVY:
            # a chain is a large dict and most frames hold the very same object
            if prev is None or (f[key] is not prev[key] and f[key] != prev[key]):
                c[key] = f[key]
        known = {s["id"]: s for s in prev["worker_sessions"]} if prev else {}
        changed = [s for s in f["worker_sessions"] if known.get(s["id"]) != s]
        if changed or prev is None:
            c["worker_sessions"] = changed
        if "children" in f:
            c |= _group_changes(f, prev if prev is not None and "children" in prev else None)
        out.append(c)
        prev = f
    return out


def expand(frames: Sequence[Mapping]) -> list[dict]:
    """The wire frames back to full ones: every key present, sessions in creation order, and a
    group's children in slice order."""
    out: list[dict] = []
    carried: dict = {k: None for k in _HEAVY}
    sessions: dict[str, dict] = {}
    kids: dict[str, dict] = {}
    ids: list[str] = []
    slices: dict | None = None
    grouped = False
    for f in frames:
        for key in _HEAVY:
            if key in f:
                carried[key] = f[key]
        for s in f.get("worker_sessions", []):
            sessions[s["id"]] = s
        for k in f.get("children", []):
            kids[k["id"]] = k
        if "slices" in f:
            slices, grouped = f["slices"], True
        if "child_ids" in f:
            ids = f["child_ids"]
        left_out = ("worker_sessions", "children", "child_ids", "slices")
        out.append(
            {
                **{k: v for k, v in f.items() if k not in left_out},
                **carried,
                "worker_sessions": list(sessions.values()),
                **({"slices": slices, "children": [kids[i] for i in ids]} if grouped else {}),
            }
        )
    return out
