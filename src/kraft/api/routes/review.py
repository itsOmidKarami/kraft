"""Review threads and reviews on a pending gate
(docs/superpowers/specs/2026-09-27-review-flow-backend-design.md §3).

Human routes refuse a worker session outright: agents speak only through
`POST /threads/{tid}/replies`, where the author comes from their session.
"""

from __future__ import annotations

import asyncio

from fastapi import HTTPException, Query, Request
from pydantic import BaseModel, field_validator, model_validator

from kraft import config as config_mod
from kraft import executor, inplace, review_reply, store, when_free
from kraft import review as review_mod
from kraft.api import api_router, deps
from kraft.api.routes import board, lifecycle
from kraft.api.routes import gates as gate_routes
from kraft.executor import stops
from kraft.vocab import (
    RUNNING,
    DiffSide,
    ReplyClaim,
    ReviewOutcome,
    ThreadLabel,
    ThreadState,
    WorkItemStatus,
)


class Suggestion(BaseModel):
    start_line: int
    end_line: int
    replacement: str


#: A quote is the lines a comment's range covered; the review page sends at most 200.
QUOTE_MAX_CHARS = 64_000


def _clipped(quote: str | None) -> str | None:
    if quote is None or len(quote) <= QUOTE_MAX_CHARS:
        return quote
    return quote[: QUOTE_MAX_CHARS - 1] + "…"


class ThreadIn(BaseModel):
    body: str
    node_id: str | None = None
    file_path: str | None = None
    side: DiffSide | None = None
    start_line: int | None = None
    end_line: int | None = None
    # `start_line`'s side when it differs from `side` (`end_line`'s): a range
    # across sides, such as a removed line through its replacement. Omitted, `side`.
    start_side: DiffSide | None = None
    # The range's lines as the diff showed them, each led by its diff mark.
    # Clipped, never refused: a quote is context, and must not block a comment.
    quote: str | None = None
    label: ThreadLabel | None = None
    suggestion: Suggestion | None = None
    anchor_sha: str | None = None

    @field_validator("quote")
    @classmethod
    def _clip_quote(cls, quote: str | None) -> str | None:
        return _clipped(quote)

    @model_validator(mode="after")
    def _ranges(self):
        lines = (self.side, self.start_line, self.end_line)
        if any(v is not None for v in lines) and not all(v is not None for v in lines):
            raise ValueError("side, start_line and end_line are all set or all omitted")
        if self.start_line is None and (self.start_side is not None or self.quote is not None):
            raise ValueError("start_side and quote need a line range")
        # A path in the repository, as `PUT /viewed` takes one: it is read by
        # host git to quote the range.
        if self.file_path is not None and (
            self.file_path.startswith("/") or ".." in self.file_path.split("/")
        ):
            raise ValueError("file_path must be a path inside the repository")
        if self.start_line is not None:
            if self.file_path is None:
                raise ValueError("a line range needs a file_path")
            # Across sides the two numbers count different files, so only each is checked.
            if _across(self.side, self.start_side):
                if self.start_line < 1 or self.end_line < 1:
                    raise ValueError("start_line and end_line must be >= 1")
            elif not 1 <= self.start_line <= self.end_line:
                raise ValueError("start_line must be >= 1 and <= end_line")
        _check_suggestion(
            self.suggestion,
            self.start_line,
            self.end_line,
            _across(self.side, self.start_side),
            self.side,
        )
        if not self.body.strip():
            raise ValueError("body is empty")
        return self


def _across(side: str | None, start_side: str | None) -> bool:
    return start_side is not None and start_side != side


def _check_suggestion(
    s: Suggestion | None,
    start: int | None,
    end: int | None,
    across: bool = False,
    side: str | None = None,
) -> None:
    if s is None:
        return
    if start is None:
        raise ValueError("a suggestion needs a thread with a line range")
    # A suggestion replaces new-side lines; a range across sides is not one run of them.
    if across:
        raise ValueError("a suggestion needs a range on one side")
    # Nor are old-side lines, which the change already removed or kept: replacing
    # "lines 2-3" would edit the new file's lines 2-3, which are other lines.
    if side == DiffSide.OLD:
        raise ValueError("a suggestion replaces new-side lines, not a range on the old side")
    if not (start <= s.start_line <= s.end_line <= end):
        raise ValueError(f"the suggestion's lines must sit inside {start}-{end}")


def _check_row_suggestion(s: Suggestion | None, row) -> None:
    """`_check_suggestion` against a stored thread's range, as a 422."""
    try:
        _check_suggestion(
            s,
            row["start_line"],
            row["end_line"],
            _across(row["side"], row["start_side"]),
            row["side"],
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


class ThreadPatch(BaseModel):
    body: str | None = None
    label: ThreadLabel | None = None
    suggestion: Suggestion | None = None


class CommentIn(BaseModel):
    body: str
    suggestion: Suggestion | None = None


def _refuse_agents(request: Request) -> None:
    if deps.caller(request).worker_session:
        raise HTTPException(403, "worker agents reply through POST /threads/{id}/replies")


def _thread_or_404(st, tid: str):
    row = st.db.read(lambda c: store.thread_row(c, tid))
    if row is None:
        raise HTTPException(404, f"unknown thread {tid!r}")
    return row


def _one(st, wid: str, tid: str) -> dict:
    return next(t for t in st.db.read(lambda c: store.threads_for(c, wid)) if t["id"] == tid)


@api_router.get("/work-items/{wid}/threads")
async def list_threads(
    wid: str,
    request: Request,
    gate: str | None = None,
    round_n: int | None = Query(None, alias="round", ge=1),
):
    """The item's review threads, drafts included. With `gate` and `round`, the
    threads that round's count covers (`store.threads_in_round`), drafts
    excluded."""
    st = request.app.state
    deps._work_item_row(st, wid)
    if round_n is None:
        return st.db.read(lambda c: store.threads_for(c, wid))
    if gate is None:
        raise HTTPException(400, "round needs gate")
    got = st.db.read(lambda c: store.threads_in_round(c, wid, gate, round_n))
    if got is None:
        raise HTTPException(404, f"{gate} has no round {round_n}")
    return got


@api_router.post("/work-items/{wid}/threads", status_code=201)
async def create_thread(wid: str, body: ThreadIn, request: Request):
    """Start a review thread, on a line of a file or on the whole item."""
    _refuse_agents(request)
    st = request.app.state
    row = deps._live_work_item_row(st, wid)
    gate = board._pending_gate(st, wid)
    anchor = body.anchor_sha or config_mod.git_read(
        inplace.item_folder(st.run_dirs, row), "rev-parse", inplace.head_ref(row)
    )
    if not anchor:
        raise HTTPException(409, "this work item has no commit to anchor a thread to")
    quote = body.quote if body.quote is not None else await _quote(st, row, body, anchor)
    tid = await st.db.write(
        lambda c: store.create_thread(
            c,
            wid=wid,
            gate=gate,
            anchor_sha=anchor,
            body=body.body,
            node_id=body.node_id,
            file_path=body.file_path,
            side=body.side,
            start_line=body.start_line,
            end_line=body.end_line,
            start_side=body.start_side,
            quote=quote,
            label=body.label,
            suggestion=body.suggestion.model_dump() if body.suggestion else None,
        )
    )
    return _one(st, wid, tid)


async def _quote(st, row, body: ThreadIn, anchor: str) -> str | None:
    """The range's lines, when the client sent none: the CLI and MCP draw no
    diff to quote from, and a thread with no quote reaches the agent as a bare
    line number (R10F-04). Best effort: None when the lines cannot be read,
    and never host git in a sandboxed worktree a live session can write."""
    if body.start_line is None or not row["base_ref"]:
        return None
    worktree = inplace.item_folder(st.run_dirs, row)
    if not worktree.is_dir():
        return None
    try:
        await stops.close_idle_agent_first(st.db, row, deps.launch(st, row["repo"]))
        stops.refuse_live_sandboxed_session(
            st.db, row, deps.launch(st, row["repo"]), what="a quote"
        )
    except RuntimeError:
        return None
    # Off the event loop: two git calls on the worktree.
    quote = await asyncio.to_thread(
        review_mod.quote_range,
        worktree,
        row["base_ref"],
        anchor,
        body.file_path,
        body.side,
        body.start_line,
        body.end_line,
        body.start_side,
    )
    return _clipped(quote)


def _draft_thread_or_409(st, tid):
    row = _thread_or_404(st, tid)
    if not st.db.read(lambda c: store.is_draft_thread(c, tid)):
        raise HTTPException(409, "this thread has been submitted; reply to it instead")
    return row


@api_router.patch("/threads/{tid}")
async def patch_thread(tid: str, body: ThreadPatch, request: Request):
    """Edit a thread's label or the text of its first comment."""
    _refuse_agents(request)
    st = request.app.state
    row = _draft_thread_or_409(st, tid)
    fields = body.model_fields_set
    if "suggestion" in fields:
        _check_row_suggestion(body.suggestion, row)
    kw = {}
    if "label" in fields:
        kw["label"] = body.label
    if "suggestion" in fields:
        kw["suggestion"] = body.suggestion.model_dump() if body.suggestion else None
    await st.db.write(lambda c: store.update_draft_thread(c, tid, body=body.body, **kw))
    return _one(st, row["work_item_id"], tid)


@api_router.delete("/threads/{tid}", status_code=204)
async def delete_thread(tid: str, request: Request):
    """Delete a draft thread."""
    _refuse_agents(request)
    st = request.app.state
    _draft_thread_or_409(st, tid)
    await st.db.write(lambda c: store.delete_draft_thread(c, tid))


@api_router.post("/threads/{tid}/comments", status_code=201)
async def add_comment(tid: str, body: CommentIn, request: Request):
    """Add a reply to a thread."""
    _refuse_agents(request)
    st = request.app.state
    row = _thread_or_404(st, tid)
    deps._live_work_item_row(st, row["work_item_id"])
    _check_row_suggestion(body.suggestion, row)
    cid = await st.db.write(
        lambda c: store.add_draft_reply(
            c,
            tid,
            body=body.body,
            suggestion=body.suggestion.model_dump() if body.suggestion else None,
        )
    )
    return st.db.read(lambda c: store.comment_dict(store.comment_row(c, cid)))


def _draft_comment_or_409(st, cid):
    row = st.db.read(lambda c: store.comment_row(c, cid))
    if row is None:
        raise HTTPException(404, f"unknown comment {cid!r}")
    if row["author"] != store.YOU or row["review_id"] is not None:
        raise HTTPException(409, "only an unsubmitted comment of yours can change")
    return row


@api_router.patch("/comments/{cid}")
async def patch_comment(cid: str, body: CommentIn, request: Request):
    """Edit a comment."""
    _refuse_agents(request)
    st = request.app.state
    row = _draft_comment_or_409(st, cid)
    t = _thread_or_404(st, row["thread_id"])
    _check_row_suggestion(body.suggestion, t)
    await st.db.write(
        lambda c: store.update_draft_comment(
            c,
            cid,
            body=body.body,
            suggestion=body.suggestion.model_dump() if body.suggestion else None,
        )
    )
    return st.db.read(lambda c: store.comment_dict(store.comment_row(c, cid)))


@api_router.delete("/comments/{cid}", status_code=204)
async def delete_comment(cid: str, request: Request):
    """Delete a draft comment."""
    _refuse_agents(request)
    st = request.app.state
    _draft_comment_or_409(st, cid)
    await st.db.write(lambda c: store.delete_draft_comment(c, cid))


async def _set_state(tid: str, request: Request, state: str):
    _refuse_agents(request)
    st = request.app.state
    row = _thread_or_404(st, tid)
    if st.db.read(lambda c: store.is_draft_thread(c, tid)):
        raise HTTPException(409, "a draft thread has nothing to resolve yet")
    agent = deps.caller(request).agent_payload()
    await st.db.write(lambda c: store.set_thread_state(c, tid, state, agent=agent))
    return _one(st, row["work_item_id"], tid)


@api_router.post("/threads/{tid}/resolve")
async def resolve_thread(tid: str, request: Request):
    """Mark a thread resolved."""
    return await _set_state(tid, request, ThreadState.RESOLVED)


@api_router.post("/threads/{tid}/reopen")
async def reopen_thread(tid: str, request: Request):
    """Reopen a resolved thread."""
    return await _set_state(tid, request, ThreadState.OPEN)


class ReviewIn(BaseModel):
    outcome: ReviewOutcome
    summary: str | None = None
    node: str | None = None
    #: A chain revision's digest, passed to the gate approval as `POST .../approve` takes it.
    digest: str | None = None
    #: The head the person was shown at the final gate, passed on the same way.
    head: str | None = None


async def _submit(st, request: Request, row, gate: str | None, body: ReviewIn):
    wid = row["id"]
    if body.outcome != ReviewOutcome.COMMENT or gate is not None:
        # Starts a walk or a reply agent; a comment on no gate starts nothing.
        when_free.refuse_if_claimed()
    nodes = gate_routes.gate_nodes(st, row) if gate is not None else None
    # Every refusal before the review is written: a refused review records nothing.
    if gate is None and body.outcome == ReviewOutcome.APPROVE:
        raise HTTPException(409, "nothing to approve: no gate is pending")
    if body.outcome == ReviewOutcome.APPROVE:
        blocking = st.db.read(lambda c: store.open_must_fix(c, wid))
        if blocking:
            raise HTTPException(
                409, f"must-fix review threads are not resolved: {', '.join(blocking)}"
            )
    if gate is not None and body.outcome == ReviewOutcome.REQUEST_CHANGES:
        try:
            executor.reject_target(nodes, executor.gate_node_index(nodes, gate), body.node)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
    if (
        gate is None
        and body.outcome == ReviewOutcome.COMMENT
        and not lifecycle.review_reachable(row)
    ):
        raise HTTPException(
            409,
            "nothing ahead in this chain will read these threads; use `kraft item retry --steer`",
        )
    folder = inplace.item_folder(st.run_dirs, row)
    head = config_mod.git_read(folder, "rev-parse", inplace.head_ref(row))
    if not head:
        # A review's `head_sha` is what `last_review` compares from; never ''.
        raise HTTPException(409, "git could not read this work item's HEAD; nothing was recorded")
    if gate is not None:
        attempts = st.db.read(lambda c: store.gate_attempts(c, wid, gate))
        base = attempts[-1]["base_sha"] if attempts else (row["base_ref"] or head)
    else:
        base = row["base_ref"] or head
    if gate is None and body.outcome == ReviewOutcome.REQUEST_CHANGES:
        return await _request_changes_now(st, request, row, body, head, base)
    note = None
    if body.outcome == ReviewOutcome.REQUEST_CHANGES:
        threads = st.db.read(lambda c: store.threads_for(c, wid))
        note = store.render_note(threads, body.summary) or "Changes requested."
    # Recorded *before* the gate call (Kraft-dl5fl): a reject starts the walk,
    # and the re-run agent may reply to these threads before this route
    # returns -- they must not still be drafts. `approve_gate`/`reject_gate`
    # can still refuse after every check above (missing final-review
    # artifact, stale chain-revision digest, invalid policy, a running walk),
    # so a refusal undoes the record: a refused review records nothing.
    rid = await st.db.write(
        lambda c: store.record_review(
            c,
            wid=wid,
            gate=gate,
            outcome=body.outcome,
            summary=body.summary,
            head_sha=head,
            base_sha=base or head,
        )
    )
    if body.outcome != ReviewOutcome.COMMENT:
        try:
            if body.outcome == ReviewOutcome.APPROVE:
                result = await gate_routes.approve_gate(
                    wid, gate, request, gate_routes.GateApprove(digest=body.digest, head=body.head)
                )
            else:
                result = await gate_routes.reject_gate(
                    wid, gate, gate_routes.GateReject(note=note, node=body.node), request
                )
        except Exception:
            await st.db.write(lambda c: store.unrecord_review(c, rid))
            raise
        await st.db.write(
            lambda c: store.publish_review(c, rid, agent=deps.caller(request).agent_payload())
        )
        return result
    await st.db.write(
        lambda c: store.publish_review(c, rid, agent=deps.caller(request).agent_payload())
    )
    if gate is None:
        # Nothing pending to reply for: no gate, no reply agent to launch.
        return {
            "review_id": rid,
            "outcome": ReviewOutcome.COMMENT,
            "gate": None,
            "reply_agent": False,
        }
    return {
        "review_id": rid,
        "outcome": ReviewOutcome.COMMENT,
        "gate": gate,
        **await _start_reply(st, request, row, gate, nodes),
    }


#: Where a reply agent's item can be: at its gate, or paused there.
_REPLY_FROM = (WorkItemStatus.PAUSED, WorkItemStatus.NEEDS_HUMAN)


class HeldReply(BaseModel):
    """A reply agent queued for the checkout: the gate whose threads it answers."""

    gate: str


async def _start_reply(st, request: Request, row, gate: str, nodes) -> dict:
    """Spawn the reply agent for `gate`'s threads; queued as `reply` while
    another in-place item is using the item's checkout."""
    wid = row["id"]
    launch = deps.launch(st, row["repo"])
    if await review_reply.refused_without_channel(st.db, row, launch, gate):
        return {"reply_agent": False}
    if row["status"] == WorkItemStatus.QUEUED and (
        inplace.is_in_place(row) or (store.queued_request_of(row) or {}).get("verb") == "reply"
    ):
        # Its reply already waits, and answers every unanswered thread then;
        # in place, nothing may start in the checkout ahead of its queued start.
        return {"reply_agent": False, "id": wid, "status": WorkItemStatus.QUEUED}
    if holder := st.db.read(lambda c: store.checkout_holder(c, wid)):
        held = await lifecycle.queued_answer(
            request, wid, "reply", HeldReply(gate=gate), _REPLY_FROM, held_by=holder
        )
        return {"reply_agent": False, **held}
    headers = deps.caller_headers(request)
    # The reply agent works in the item's worktree: an idle chat agent there goes first, here and
    # not in the task below, where a close that times out would be nobody's 409.
    await deps.close_open_agent(st, wid, idle_only=True)

    async def reply() -> None:
        try:
            await review_reply.run(
                st.db, st.run_dirs, work_item_id=wid, gate=gate, nodes=nodes, launch=launch
            )
        except store.CheckoutBusy as exc:
            # Taken since the check above: waits for it as if found then.
            holder = exc.holder
            await st.db.write(
                lambda c: store.queue_work_item(
                    c,
                    wid,
                    verb="reply",
                    body={"gate": gate},
                    headers=headers,
                    from_statuses=_REPLY_FROM,
                    held_by=holder,
                )
            )

    try:
        deps.spawn(request.app, wid, reply())
        spawned = True
    except deps.AlreadyRunning:
        spawned = False  # an auto-review is still running; the threads wait for the next comment
    return {"reply_agent": spawned}


async def reply_held(wid: str, body: dict, request: Request) -> None:
    """The start queue's replay of a reply agent that waited for the checkout
    (`HeldReply`): the review is already published, so only the agent runs."""
    st = request.app.state
    row = deps._live_work_item_row(st, wid)
    gate = HeldReply(**body).gate
    if board._pending_gate(st, wid) != gate:
        raise HTTPException(409, f"gate {gate!r} is not pending")
    await _start_reply(st, request, row, gate, gate_routes.gate_nodes(st, row))


async def _request_changes_now(st, request, row, body, head, base):
    """A `request_changes` with no gate pending (review threads anywhere §1):
    record the review and a rewind at the right node, then act on the item's
    current status without ever making the review wait on a gate that isn't
    there. `action` in the response is one of:

    - `"retried"`: the item was stopped (`needs_human`) with nothing else to
      claim it, so this retries it at the target right now.
    - `"rerun"`: the target is the node that is currently running -- pause and
      resume it immediately, carrying the note.
    - `"queued"`: the item is paused, or running an earlier target than the
      one this review names -- the rewind sits recorded and is honoured by
      the next `/resume`, `/retry`, or the running node's own completion
      (`walk.run_once`), never by stopping work in flight.

    Any exception from the retry/pause/resume calls below means the action
    itself was refused (Review Focus 4: e.g. a 409 because a walk is already
    running) -- the rewind is cancelled and the review unrecorded so nothing
    later honours a request that never actually landed, and the exception
    propagates so the caller sees the same refusal.
    """
    from kraft import review as review_mod
    from kraft.api.routes import lifecycle

    wid = row["id"]
    nodes = gate_routes.gate_nodes(st, row)
    current = next(i for i, n in enumerate(nodes) if n.id == row["current_node_id"])
    threads = st.db.read(lambda c: store.threads_for(c, wid))
    if body.node:
        idx = next((i for i, n in enumerate(nodes) if n.id == body.node), None)
        if idx is None or idx > current:
            raise HTTPException(
                400, f"cannot request changes at {body.node!r}: not at or before the current node"
            )
        why = "requested"
    else:
        runs = st.db.read(lambda c: store.node_run_rows(c, wid))
        try:
            idx, why = review_mod.changes_target(
                inplace.item_folder(st.run_dirs, row), nodes, current, threads, runs
            )
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
    target = nodes[idx].id
    note = store.render_note(threads, body.summary) or "Changes requested."
    rid = await st.db.write(
        lambda c: store.record_review(
            c,
            wid=wid,
            gate=None,
            outcome=ReviewOutcome.REQUEST_CHANGES,
            summary=body.summary,
            head_sha=head,
            base_sha=base or head,
        )
    )
    await st.db.write(
        lambda c: store.request_rewind(c, wid, review_id=rid, target=target, note=note)
    )
    try:
        if row["status"] == WorkItemStatus.NEEDS_HUMAN:
            await lifecycle.retry_work_item(wid, lifecycle.Retry(), request)
            action = "retried"
        elif row["status"] in RUNNING and idx == current:
            await lifecycle.pause_work_item(wid, request)
            try:
                await lifecycle.resume_work_item(wid, lifecycle.Resume(), request)
            except Exception:
                # The pause already landed; a failed resume must not leave the
                # item silently stuck paused, so retry once before concluding
                # the action failed. Only if the retry itself also fails does
                # this propagate to the outer handler that cancels the rewind
                # -- a retry that succeeds means the rewind is genuinely
                # running, so it must not be reported as refused.
                await lifecycle.resume_work_item(wid, lifecycle.Resume(), request)
            action = "rerun"
        else:  # paused, or running with an earlier target
            action = "queued"
    except Exception:
        await st.db.write(lambda c: store.cancel_rewind(c, wid, rid))
        await st.db.write(lambda c: store.unrecord_review(c, rid))
        raise
    await st.db.write(
        lambda c: store.publish_review(c, rid, agent=deps.caller(request).agent_payload())
    )
    return {
        "review_id": rid,
        "outcome": ReviewOutcome.REQUEST_CHANGES,
        "gate": None,
        "target": target,
        "target_reason": why,
        "action": action,
    }


# The review flow plan's Task 4.
@api_router.post("/work-items/{wid}/review")
async def submit_item_review(wid: str, body: ReviewIn, request: Request):
    """The review submission route that acts on whatever gate is pending, if
    any -- the item-level door beside the gate-keyed one below, now
    that a review or a thread belongs to the item rather than to a gate."""
    _refuse_agents(request)
    st = request.app.state
    row = deps._live_work_item_row(st, wid)
    return await _submit(st, request, row, board._pending_gate(st, wid), body)


@api_router.post("/work-items/{wid}/gates/{gate:path}/review")
async def submit_review(wid: str, gate: str, body: ReviewIn, request: Request):
    """Submit the draft threads as a review at the gate: comment, approve or request changes."""
    _refuse_agents(request)
    st = request.app.state
    row = deps._live_work_item_row(st, wid)
    gate_routes._gate_or_404(gate_routes.gate_nodes(st, row), gate)
    if board._pending_gate(st, wid) != gate:
        raise HTTPException(409, f"gate {gate!r} is not pending")
    return await _submit(st, request, row, gate, body)


class ReplyIn(BaseModel):
    body: str
    claim: ReplyClaim | None = None


@api_router.post("/threads/{tid}/replies", status_code=201)
async def agent_reply(tid: str, body: ReplyIn, request: Request):
    """The one door an agent speaks through. Author and item come from its
    session, never from the request body."""
    st = request.app.state
    # One session or none. A bare id is a pre-upgrade one, unique on its own
    # (`deps.caller_ref`), but should two rows ever share one, it names neither.
    callers = deps.caller_sessions(st, request)
    session = callers[0] if len(callers) == 1 else None
    if session is None or session["node_id"] is None:  # no node: no author to write
        raise HTTPException(403, "only a Kraft worker session can reply to a thread")
    row = _thread_or_404(st, tid)
    if row["work_item_id"] != session["work_item_id"]:
        raise HTTPException(403, "that thread belongs to another work item")
    if st.db.read(lambda c: store.is_draft_thread(c, tid)):
        raise HTTPException(404, f"unknown thread {tid!r}")
    if not body.body.strip():
        raise HTTPException(422, "body is empty")
    wid, gate = row["work_item_id"], row["gate"]
    if gate is None:
        attempt = None
    else:
        n = len(st.db.read(lambda c: store.gate_attempts(c, wid, gate)))
        attempt = n if board._pending_gate(st, wid) == gate else n + 1
    cid = await st.db.write(
        lambda c: store.agent_reply(
            c, tid, author=session["node_id"], body=body.body, claim=body.claim, attempt=attempt
        )
    )
    return st.db.read(lambda c: store.comment_dict(store.comment_row(c, cid)))
