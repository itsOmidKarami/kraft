"""Response shapes the OpenAPI schema documents for the board's routes.

These only describe: a route lists one under `responses={200: {"model": ...}}`,
never `response_model=`, which would make FastAPI filter and validate every
answer and could silently drop a field a client reads. So each model allows
extra fields and names only the stable ones, and `tests/api/test_openapi.py`
validates a real answer against it so the two cannot drift apart.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict


class _Shape(BaseModel):
    model_config = ConfigDict(extra="allow")


class OneOffSummary(_Shape):
    """What a one-off chain item's own chain adds to the chain it extends."""

    extends: str | None = None
    custom: int | None = None
    needs_review: bool | None = None
    approval: dict[str, Any] | None = None


class MrRef(_Shape):
    number: int | str | None = None
    url: str | None = None


class Stop(_Shape):
    """Why a `needs_human`, `waiting` or `rate_limited` item stopped."""

    kind: str | None = None
    node: str | None = None
    reason: str | None = None


class WorkItemRow(_Shape):
    """The keys the documented list row and detail object share. A few of the
    board's own keys (`children`, `slices`, `in_place` and others) are left out."""

    id: str
    title: str
    description: str | None = None
    repo: str
    status: str
    display_status: str
    chain_template: str | None = None
    chain_definition: dict[str, Any] | None = None
    current_node_id: str | None = None
    bead_id: str | None = None
    created_at: str
    updated_at: str
    retry_at: str | None = None
    archived_at: str | None = None
    archived_by: str | None = None
    attachments: list[dict[str, Any]] = []
    pending_gate: str | None = None
    one_off: OneOffSummary | None = None
    stop: Stop | None = None
    step: dict[str, Any] | None = None
    mr_ref: MrRef | None = None
    actions: list[str] = []
    worktree_exists: bool | None = None
    takeover: dict[str, Any] | None = None


class WorkItemList(_Shape):
    """`GET /api/work-items`: the board's items, and the event cursor to resume from."""

    items: list[WorkItemRow]
    cursor: int


class WorkItemDetail(WorkItemRow):
    """`GET /api/work-items/{id}`: the stored row and the fields computed on read."""

    branch: str | None = None
    base_ref: str | None = None
    stop_kind: str | None = None
    stop_reason: str | None = None
    effective_chain: dict[str, Any] | None = None
    usage: dict[str, Any] | None = None
    worktree_path: str | None = None
    head_sha: str | None = None
    review_head: str | None = None
    reject_default: str | None = None
    started_at: str | None = None
    ended_at: str | None = None
    dependencies: list[dict[str, Any]] = []
    suggested_action: dict[str, Any] | None = None
    ended_reason: str | None = None
    needs_context_question: str | None = None
    #: An advising agent's answer to the current question, for the person to send.
    agent_answer: dict[str, Any] | None = None
    steerable: bool | None = None
    budget_cap: dict[str, Any] | None = None
    running_time: dict[str, Any] | None = None
    summary: dict[str, Any] | None = None
    worker_sessions: list[dict[str, Any]] = []


class TimelineSegment(_Shape):
    kind: str  # working | waiting | you | failed
    start: str
    end: str | None = None
    start_seq: int
    end_seq: int | None = None
    start_index: int
    end_index: int | None = None


class TimelineMark(_Shape):
    """One worker session inside a visit: an attempt or a round, from its creation to the exit,
    pause or `session_unknown` that ended it (`status`; null while it runs)."""

    session_id: str
    node_id: str | None = None
    hook_point: str | None = None
    round: int
    attempt: int
    status: str | None = None
    start: str
    end: str | None = None
    start_seq: int
    end_seq: int | None = None
    start_index: int
    end_index: int | None = None


class TimelineIdle(_Shape):
    """A stretch of over 30 minutes with no event between two events of a working segment."""

    start: str
    end: str
    start_seq: int
    end_seq: int
    start_index: int
    end_index: int
    seconds: int


class TimelineVisit(_Shape):
    node_id: str
    number: int
    of: int
    send_back: bool
    start: str
    end: str | None = None
    start_seq: int
    end_seq: int | None = None
    start_index: int
    end_index: int | None = None
    open: bool
    segments: list[TimelineSegment]
    marks: list[TimelineMark] = []
    idle: list[TimelineIdle] = []


class TimelineQuiet(_Shape):
    kind: str  # paused | queued | blocked
    start: str
    end: str | None = None
    start_seq: int
    end_seq: int | None = None
    start_index: int
    end_index: int | None = None
    seconds: int | None = None


class TimelineTick(_Shape):
    seq: int
    index: int
    at: str
    node_id: str | None = None
    task: int | None = None
    total: int | None = None
    title: str | None = None


class TimelineGap(_Shape):
    """What the log cannot say. The span ends where a visit's does: `end_*` is the event after
    the last one covered (null at the end of the log)."""

    kind: str
    note: str
    start: str
    end: str | None = None
    start_seq: int
    end_seq: int | None = None
    start_index: int
    end_index: int | None = None


class TimelineChange(_Shape):
    """A write that replaced the chain the item runs, and the event that made it."""

    kind: str  # fork | revision | reread | unrecorded
    seq: int
    index: int
    at: str


class TimelineChild(_Shape):
    """A slice child as its parent's frame shows it. `not_started` is a child of the current
    generation with no event yet."""

    id: str
    title: str
    slice_key: int | None = None
    status: str
    current_node_id: str | None = None
    display_status: str
    takeover: dict[str, Any] | None = None


class TimelineFrame(_Shape):
    """The item's state after one write, closed by the event `seq` / `type`. `index` is that
    event's 1-based place among the item's events (`seq` counts every item's); for a frame closed
    by a slice child's event it is the number of the item's own events at or before it, so
    several frames can share an `index` and frames are keyed by `seq`. `gate_rounds`,
    `node_passes`, `skipped_paths`, `chain` and the three overrides appear only when they changed
    since the previous frame; `worker_sessions` holds the sessions new or changed since then."""

    seq: int
    index: int
    at: str
    type: str
    status: str
    stop_kind: str | None = None
    current_node_id: str | None = None
    active_node_id: str | None = None
    retry_at: str | None = None
    archived_at: str | None = None
    takeover: dict[str, Any] | None = None
    paused_by_parent: bool
    queued: dict[str, Any] | None = None
    display_status: str
    stop: dict[str, Any] | None = None
    pending_gate: str | None = None
    summary: dict[str, Any]
    gate_rounds: dict[str, list[dict[str, Any]]] | None = None
    node_passes: dict[str, Any] | None = None
    skipped_paths: list[str] | None = None
    worker_sessions: list[dict[str, Any]] | None = None
    chain: dict[str, Any] | None = None
    node_overrides: dict[str, Any] | None = None
    policy_override: dict[str, Any] | None = None
    agent_overrides: dict[str, Any] | None = None
    slices: dict[str, int] | None = None
    children: list[TimelineChild] | None = None
    child_ids: list[str] | None = None
    child_id: str | None = None


class Timeline(_Shape):
    """`GET /api/work-items/{wid}/timeline`. `events_total` is how many events were folded:
    a frame is cut per write and dropped when it repeats, so it is not the frame count. A frame's
    `index` is at most this. For a slice parent `children_events_total` counts its children's
    events and `last_seq` is the newest event of the whole family."""

    last_seq: int
    events_total: int
    children_events_total: int = 0
    visits: list[TimelineVisit]
    quiet: list[TimelineQuiet]
    ticks: list[TimelineTick]
    frames: list[TimelineFrame]
    gaps: list[TimelineGap] = []
    changes: list[TimelineChange] = []
