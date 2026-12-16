from __future__ import annotations

import asyncio
import logging

from fastapi import HTTPException, Query, Request

from kraft import config as config_mod
from kraft import events, inplace, item_paths, review, reviewed_head, slices, store
from kraft.api import api_router, deps, perimeter
from kraft.api.routes import board
from kraft.api.routes.search import OpenDocument, _launch_editor
from kraft.executor import entry, join, stops
from kraft.index import ingest as ingest_mod
from kraft.templates import revision
from kraft.vocab import GateEvent
from kraft.worker.worktree_read import read_worktree_file, worktree_file_path

logger = logging.getLogger(__name__)

#: Diff bodies larger than this are cut at a file boundary. Protects the
#: browser; not a user decision, so not policy.
DIFF_MAX_BYTES = 1_000_000
#: The most context lines `/compare` asks git for: enough for a whole file.
CONTEXT_MAX_LINES = 1_000_000


def _truncate_at_file_boundary(diff: str, limit: int) -> tuple[str, bool]:
    """Cut a unified diff to `limit` bytes on a `diff --git` boundary.

    A single file bigger than `limit` has no boundary to cut at — the whole
    first chunk is kept unconditionally so at least one file always survives
    truncation. That file is then cut at the last newline that fits, so a
    committed lockfile or vendored blob doesn't come back whole.
    """
    if len(diff.encode()) <= limit:
        return diff, False
    kept: list[str] = []
    size = 0
    for chunk in diff.split("\ndiff --git ")[:1] + [
        "\ndiff --git " + c for c in diff.split("\ndiff --git ")[1:]
    ]:
        if size + len(chunk.encode()) > limit and kept:
            break
        kept.append(chunk)
        size += len(chunk.encode())
    result = "".join(kept)
    encoded = result.encode()
    if len(kept) == 1 and len(encoded) > limit:
        cut = encoded[:limit].rfind(b"\n")
        encoded = encoded[: cut if cut != -1 else limit]
        result = encoded.decode(errors="ignore")
    return result, True


# The two ranges: Kraft-nceo.
@api_router.get("/work-items/{wid}/diff")
async def get_work_item_diff(wid: str, request: Request, ignore_whitespace: bool = False):
    """The changes an agent made, for a reviewer with no filesystem access.

    Two ranges, kept apart. `landed` is `base_ref..HEAD` -- what the chain's
    nodes committed, the chain's own spec and plan documents among it, and by a
    review gate the code under review too, since Kraft commits after every
    task. The top level is `HEAD`..working tree, the uncommitted part: usually
    empty at a gate. One combined range spent the viewer's open-line budget on
    paperwork before the code was reached.
    """
    st = request.app.state
    row = deps._work_item_row(st, wid)  # 404s on an unknown work item
    base = row["base_ref"]
    if not base:
        # Pre-migration items (and any future template with no env_setup node)
        # never got a base_ref stamped, and are also the likeliest to have had
        # their worktree cleaned up since — check this before the worktree, so
        # that combination degrades to "no diff" rather than a 404.
        return {
            "work_item_id": wid,
            "base_ref": None,
            "files": [],
            "diff": "",
            "untracked": [],
            "truncated": False,
            "ignore_whitespace": ignore_whitespace,
            "landed": {"commits": [], "files": [], "diff": "", "truncated": False},
            "diff_max_bytes": DIFF_MAX_BYTES,
            "worktree_path": str(inplace.item_folder(st.run_dirs, row)),
        }
    # A joined slice's worktree is gone with its archive: its commits are read
    # on its parent's branch, all landed, nothing uncommitted.
    await _close_idle_agents(st, row)
    on_parent = _slice_on_parent(st, row)
    if on_parent:
        worktree, since, head = on_parent
    else:
        since = base
        worktree = inplace.item_folder(st.run_dirs, row)
        if not worktree.is_dir():
            raise deps.worktree_missing(row)
        try:
            # No host git in a sandboxed worktree while its worker can still
            # write it (Kraft-69rwp): a 409 a reviewer can act on.
            stops.refuse_live_sandboxed_session(
                st.db, row, deps.launch(st, row["repo"]), what="the diff"
            )
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc
        head = _branch_tip(st, row) if inplace.is_in_place(row) else "HEAD"
    # In place the working tree is the person's: the uncommitted part is the
    # empty range `head..head`, never their files.
    change = review.read_change(
        worktree, head, head=None if head == "HEAD" else head, ignore_whitespace=ignore_whitespace
    )
    landed = review.read_change(worktree, since, head=head, ignore_whitespace=ignore_whitespace)
    if change is None or landed is None:
        # None means git itself failed (and git_read has already logged the
        # command and stderr). Returning an empty diff here would be
        # indistinguishable from "no changes" to the human approving the gate,
        # and the worktree path is a server filesystem detail a remote
        # reviewer's browser has no business seeing.
        raise HTTPException(500, "git could not read this work item's worktree")

    diff, truncated = _truncate_at_file_boundary(change.diff, DIFF_MAX_BYTES)
    # Each side against the whole cap, independently: the in-flight change is
    # what the reviewer is deciding about and must not be squeezed by the size
    # of the documents ahead of it.
    landed_diff, landed_truncated = _truncate_at_file_boundary(landed.diff, DIFF_MAX_BYTES)
    return {
        "work_item_id": wid,
        "base_ref": base,
        "files": change.files,
        "diff": diff,
        "untracked": change.untracked,
        "truncated": truncated,
        "ignore_whitespace": ignore_whitespace,
        "landed": {
            "commits": landed.commits,
            "files": landed.files,
            "diff": landed_diff,
            "truncated": landed_truncated,
        },
        # A reviewer told the diff is partial and not told how much is missing
        # or where the rest is has been given half a warning (spec F §2.2).
        # `worktree_path` is no new disclosure: GET /work-items/{wid} has always
        # returned it, to the same authenticated caller.
        "diff_max_bytes": DIFF_MAX_BYTES,
        "worktree_path": str(worktree),
    }


def _resolve_target(st, row, gate: str | None, target: str) -> tuple[str | None, str]:
    """`(sha, base_sha)` for a compare target; sha None is the working tree."""
    wid = row["id"]
    attempts = st.db.read(lambda c: store.gate_attempts(c, wid, gate)) if gate else []
    if target == "base":
        return row["base_ref"], row["base_ref"]
    if target == "latest":
        base = attempts[-1]["base_sha"] if attempts else row["base_ref"]
        if not inplace.is_in_place(row):
            return None, base
        # In place the working tree is the person's: latest is the branch's tip.
        return _branch_tip(st, row), base
    if target == "last_review":
        rev = st.db.read(lambda c: store.last_review(c, wid))
        if rev is None:
            raise HTTPException(404, "no review has been submitted for this gate")
        return rev["head_sha"], rev["base_sha"]
    if target.startswith("attempt:") and target[8:].isdigit():
        n = int(target[8:])
        hit = next((a for a in attempts if a["n"] == n), None)
        if hit is None:
            raise HTTPException(404, f"no attempt {n} for this gate")
        return hit["sha"], hit["base_sha"]
    raise HTTPException(400, f"unknown compare target {target!r}")


def _branch_tip(st, row) -> str:
    """An in-place item's branch tip; a 404 once an abandon or archive has
    deleted the branch (the checkout itself is still there)."""
    tip = config_mod.git_read(
        inplace.item_folder(st.run_dirs, row),
        "rev-parse",
        "--verify",
        "-q",
        inplace.head_ref(row),
        expected_failure=True,
    )
    if not tip:
        raise HTTPException(404, "this work item's branch is gone")
    return tip


async def _close_idle_agents(st, row) -> None:
    """Host git is about to read the item's worktree (and its parent's, for a joined slice): an
    idle open agent in a sandbox goes first. A working one is refused by the sync guard. With no
    open agent it reads one record and returns. An item whose own worktree is gone (no parent to
    read it on) is refused before the agent is closed, as the read would refuse it after."""
    held = [
        i
        for i in (row["id"], row["parent_id"])
        if i is not None and st.db.read(lambda c, i=i: store.agents.get(c, i)) is not None
    ]
    if not held:
        return
    if not row["parent_id"] and not inplace.item_folder(st.run_dirs, row).is_dir():
        raise deps.worktree_missing(row)
    for i in held:
        r = row if i == row["id"] else deps._work_item_row(st, i)
        try:
            await stops.close_idle_agent_first(st.db, r, deps.launch(st, r["repo"]))
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc


def _readable_worktree(st, row):
    worktree = inplace.item_folder(st.run_dirs, row)
    if not worktree.is_dir():
        raise deps.worktree_missing(row)
    try:
        stops.refuse_live_sandboxed_session(
            st.db, row, deps.launch(st, row["repo"]), what="the diff"
        )
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc
    return worktree


def _slice_on_parent(st, row):
    """A joined slice whose own worktree is gone: `(worktree, base, head)`, its
    commits as the join picked them onto its parent's branch, read in the
    parent's worktree. None for any other item, or once the parent's worktree
    is gone too."""
    if not row["parent_id"] or inplace.item_folder(st.run_dirs, row).is_dir():
        return None
    state = st.db.read(lambda c: store.group_state(c, row["parent_id"]))
    if state is None or state.generation != row["slice_generation"] or not state.fork_commit:
        return None
    recorded = state.recorded.get(row["slice_key"]) or []
    parent = deps._work_item_row(st, row["parent_id"])
    worktree = inplace.item_folder(st.run_dirs, parent)
    if not recorded or not worktree.is_dir():
        return None
    try:
        stops.refuse_live_sandboxed_session(
            st.db, parent, deps.launch(st, parent["repo"]), what="the diff"
        )
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc
    tip = _branch_tip(st, parent) if inplace.is_in_place(parent) else "HEAD"
    picked = join.picks_of(worktree, state.fork_commit, recorded, head=tip)
    # A slice's picks are contiguous: the join replays one slice at a time.
    return (worktree, f"{picked[0]}^", picked[-1]) if picked else None


def _targets(st, row, *targets: str):
    """The worktree a compare reads, each target's `(sha, base_sha)`, and
    whether it is a joined slice's. A joined slice has only base and latest,
    its commits on its parent's branch: its own gate attempts and reviews named
    commits its archive took with it."""
    on_parent = _slice_on_parent(st, row)
    if on_parent is None:
        gate = board._pending_gate(st, row["id"])
        worktree = _readable_worktree(st, row)
        return worktree, [_resolve_target(st, row, gate, t) for t in targets], False
    worktree, base, head = on_parent
    ends = {"base": base, "latest": head}
    if any(t not in ends for t in targets):
        raise HTTPException(404, "a joined slice compares only base and latest")
    return worktree, [(ends[t], base) for t in targets], True


def _blob_at(worktree, to_sha: str | None, path: str) -> str | None:
    """The file's blob id at `to_sha` (None: the working tree); None if absent there."""
    if to_sha:
        return config_mod.git_read(worktree, "rev-parse", f"{to_sha}:{path}", expected_failure=True)
    return config_mod.git_read(worktree, "hash-object", "--", path, expected_failure=True)


async def _set_viewed(wid: str, request: Request, mark: bool):
    st = request.app.state
    row = deps._work_item_row(st, wid)
    q = request.query_params
    path, to = q.get("file", ""), q.get("to", "latest")
    if not path or path.startswith("/") or ".." in path.split("/"):
        raise HTTPException(400, "`file` must be a path inside the repository")
    await _close_idle_agents(st, row)
    worktree, [(to_sha, _)], _ = _targets(st, row, to)
    blob = _blob_at(worktree, to_sha, path)
    if mark:
        await st.db.write(lambda c: store.mark_viewed(c, wid, path, to_sha or "worktree", blob))
    else:
        await st.db.write(lambda c: store.unmark_viewed(c, wid, path, blob))
    return {"file": path, "to": to, "viewed": mark}


@api_router.put("/work-items/{wid}/viewed")
async def mark_viewed(wid: str, request: Request):
    """Mark a file viewed at the compare target `to`; it holds while the file's content does."""
    return await _set_viewed(wid, request, True)


@api_router.delete("/work-items/{wid}/viewed")
async def unmark_viewed(wid: str, request: Request):
    """Clear a file's viewed mark in the diff."""
    return await _set_viewed(wid, request, False)


# The review flow spec, §2.
@api_router.get("/work-items/{wid}/compare")
async def compare_work_item(
    wid: str,
    request: Request,
    nodes: str | None = None,
    ignore_whitespace: bool = False,
    file: str | None = None,
    context: int | None = Query(None, ge=0, le=CONTEXT_MAX_LINES),
):
    """Any two review targets of the pending gate, diffed. `file` keeps one
    file and `context` widens its hunks: how the review page reads the
    unchanged lines around a change."""
    st = request.app.state
    row = deps._work_item_row(st, wid)
    q = request.query_params
    frm, to = q.get("from", "base"), q.get("to", "latest")
    if frm == "latest":
        raise HTTPException(400, "`from` cannot be the working tree")
    if not row["base_ref"]:
        raise HTTPException(409, "this work item has no base commit to compare against")
    if file is not None and (
        not file or "\0" in file or file.startswith("/") or ".." in file.split("/")
    ):
        raise HTTPException(400, "`file` must be a path inside the repository")
    await _close_idle_agents(st, row)
    worktree, [(from_sha, from_base), (to_sha, to_base)], joined = _targets(st, row, frm, to)
    # One file is diffed alone, with its old path beside it when it was renamed.
    paths = (
        list(dict.fromkeys((review.renamed_from(worktree, from_sha, to_sha, file) or file, file)))
        if file
        else []
    )
    change = review.read_change(
        worktree,
        from_sha,
        head=to_sha,
        context=context,
        ignore_whitespace=ignore_whitespace,
        paths=paths,
    )
    if change is None:
        raise HTTPException(500, "git could not diff these two targets")
    # A joined slice's node runs ended on its own commits, not on the picks the
    # parent holds, so no file can be traced to one of its nodes.
    runs = [] if joined else st.db.read(lambda c: store.node_run_rows(c, wid))
    head = to_sha or config_mod.git_read(worktree, "rev-parse", "HEAD")
    attribution = review.touched_by(worktree, runs, from_sha, head)
    marks = st.db.read(
        lambda c: store.viewed_marks(c, wid, {review.new_path(f["path"]) for f in change.files})
    )
    files = [
        {
            **f,
            "path": (p := review.new_path(f["path"])),
            "touched_by": attribution.get(p, []),
            "viewed": bool(marks.get(p)) and _blob_at(worktree, to_sha, p) in marks[p],
        }
        for f in change.files
    ]
    groups: list[dict] = []
    diff = change.diff
    if nodes:
        wanted = [n for n in nodes.split(",") if n]
        keep = {f["path"] for f in files if set(f["touched_by"]) & set(wanted)}
        files = [f for f in files if f["path"] in keep]
        groups = [
            {"node_id": n, "files": [f["path"] for f in files if n in f["touched_by"]]}
            for n in wanted
        ]
        diff = review.filter_diff(diff, keep)
    if file:
        # Git read `file` as a path, and a directory's is every file under it.
        files = [f for f in files if f["path"] == file]
        diff = review.filter_diff(diff, {file})
    diff, truncated = _truncate_at_file_boundary(diff, DIFF_MAX_BYTES)
    return {
        "from": {"target": frm, "sha": from_sha},
        "to": {"target": to, "sha": to_sha},
        "rebased": from_base != to_base,
        "files": files,
        "groups": groups,
        "diff": diff,
        "untracked": change.untracked,
        "truncated": truncated,
        "ignore_whitespace": ignore_whitespace,
        "diff_max_bytes": DIFF_MAX_BYTES,
    }


async def _refuse_artifact(st, wid: str, rel: str, reason: str) -> None:
    """Record why an artifact read was refused, on the item's own timeline.

    Spec §4's premise is a reviewer with no access to the server's log, so a
    `logger.warning` is not a substitute for this -- it is what this replaces.
    Not called for `rel is None` (`_gate_artifact` found no file): that is the
    ordinary state of a gate whose agent session has not finished yet, and a
    UI that polls the detail endpoint while it waits would turn "no document
    yet" into an event on every poll. Everything past that point means
    `_gate_artifact` *did* find a file and something went wrong reading the
    one it found, which is the actual refusal this exists to explain.
    """
    payload = {"path": rel, "reason": reason}
    await st.db.write(lambda c: events.append(c, wid, GateEvent.ARTIFACT_REFUSED, payload))


async def _read_worktree_artifact(st, wid: str, rel: str) -> tuple[str, bool] | None:
    """Safely read the document `rel` names -- under the run folder for one in
    the item's `docs/`, else out of `wid`'s worktree (`item_paths.locate`) --
    via `worktree_read.read_worktree_file` (resolve, check containment, open
    with no symlink followed anywhere along the path, cap the read at
    `DIFF_MAX_BYTES`), and record why via `_refuse_artifact` on any failure --
    shared by the reviewer-facing read and gate-approval ingestion
    (`approve_gate`) so both trust the exact same containment walk.
    """
    result, reason = read_worktree_file(*item_paths.locate(st.run_dirs, wid, rel), DIFF_MAX_BYTES)
    if result is None:
        await _refused(st, wid, rel, reason)
        return None
    return result.text, result.truncated


async def _refused(st, wid: str, rel: str, reason: str) -> None:
    """A refused read, recorded on the item's timeline (`_refuse_artifact`)."""
    if reason == "escaped_containment":
        # A reviewer's browser learns nothing about the server's disk;
        # this warning is for whoever is watching the server's own log.
        logger.warning("artifact for %s resolves outside its worktree: %s", wid, rel)
    await _refuse_artifact(st, wid, rel, reason)


@api_router.get("/work-items/{wid}/attachments/{kind}")
async def get_work_item_attachment(wid: str, kind: str, request: Request):
    """A spec or plan attached at intake, read from the copy Kraft stored then.

    Before the item starts there is no worktree and nothing indexed, so this is
    the only way to read what was attached. It is the snapshot under
    `run/items/<wid>/filed/` (`run/attachments/<wid>/` for an item filed
    before that folder), the one the worktree will get, read with the same
    containment walk as a gate's artifact."""
    st = request.app.state
    row = deps._work_item_row(st, wid)  # 404s on an unknown work item
    if kind not in ("spec", "plan"):
        # A kind no item can have is the caller's mistake, not a missing file.
        raise HTTPException(422, f"no attachment kind {kind!r}: use spec or plan")
    a = next((a for a in entry.attachments_of(row) if a.get("kind") == kind), None)
    if a is None:
        raise HTTPException(404, f"this work item has no {kind} attached")
    stored = item_paths.filed_copy(st.run_dirs, wid, a.get("source"))
    result = read_worktree_file(*stored, DIFF_MAX_BYTES)[0] if stored else None
    if result is None:
        raise HTTPException(404, f"Kraft no longer has the copy of this work item's {kind}")
    fm, body = ingest_mod.split_front_matter(result.text)
    return {
        "work_item_id": wid,
        "kind": kind,
        "path": a["path"],
        "title": ingest_mod.derive_title(a["path"], fm, body),
        "content": body,
        "truncated": result.truncated,
    }


@api_router.get("/work-items/{wid}/artifact")
async def get_work_item_artifact(wid: str, request: Request):
    """The pending gate's document, for a reviewer with no filesystem access.

    Read off disk rather than out of the index: the index ingests committed
    files on its own schedule, and a reviewer who is looking at the gate right
    now must see what the agent just wrote.
    """
    st = request.app.state
    row = deps._work_item_row(st, wid)  # 404s on an unknown work item
    gate = board._pending_gate(st, wid)
    rel = board._gate_artifact(st, row, gate)
    if rel is None:
        raise HTTPException(404, "this work item's gate has no artifact")
    result = await _read_worktree_artifact(st, wid, rel)
    if result is None:
        raise HTTPException(404, "this work item's gate has no artifact")
    text, truncated = result
    chain = store.materialized_chain_of(row)
    shown = None
    body = None
    if chain is not None and any(
        n.id == gate and n.node.artifact == revision.CHAIN_REVISION for n in chain.chain.nodes
    ):
        # A change set is JSON for Kraft to apply; the person deciding reads
        # it rendered, with the diff it makes and anything that stops it.
        body, revised = revision.render(
            text,
            chain,
            gate,
            st.library,
            deps.item_repo_id(st, row),
            slices.slicing_input(st.run_dirs, row, deps.max_slices(st)),
        )
        # What an approval must still apply (Kraft-ze1yj).
        if revised is not None and revised is not chain:
            shown = revision.digest(revised)
            await st.db.write(lambda c: store.show_revision(c, wid, gate, shown))
    elif chain is not None and any(
        n.id == gate and n.node.artifact == "plan" for n in chain.chain.nodes
    ):
        # The plan gate shows the split Kraft reads from its `## Slices` section,
        # or why it will not slice, so a bad section is fixed before approval.
        described = slices.describe(text, max_slices=deps.max_slices(st))
        if described is not None:
            body = f"{ingest_mod.split_front_matter(text)[1].rstrip()}\n\n---\n\n{described}"
    head = reviewed_head.review_head(st.db, row, gate, inplace.item_folder(st.run_dirs, row))
    return {
        **_worktree_document(st, wid, rel, text, truncated, body),
        # A chain revision's approval sends this back (Kraft-ec66w); absent
        # where approving applies nothing.
        **({"digest": shown} if shown else {}),
        # The final review's approval sends this back (`kraft.reviewed_head`).
        **({"head": head} if head else {}),
        "artifact_max_bytes": DIFF_MAX_BYTES,
    }


def _worktree_document(st, wid: str, rel: str, text: str, truncated: bool, body=None) -> dict:
    """A document read off `wid`'s worktree as the viewer takes it. `body`: what
    to show in place of the file's own, as a rendered chain revision."""
    fm, own = ingest_mod.split_front_matter(text)
    body = own if body is None else body
    return {
        "work_item_id": wid,
        "path": rel,
        # Where the file is on this machine, for the viewer's Open in editor and Copy path.
        "absolute_path": str(item_paths.path_of(st.run_dirs, wid, rel)),
        "title": ingest_mod.derive_title(rel, fm, body),
        # Front matter stripped: it is the contract's plumbing, not the
        # document, and a reviewer reading a spec should not have to skip it.
        "content": body,
        "truncated": truncated,
    }


def _open_in_worktree(request: Request, wid: str, editor: str | None, rel_of, missing: str) -> dict:
    """Launch an editor on the document `rel_of(st, row)` names: in `wid`'s
    folder, or in its worktree for an older one (`item_paths.locate`).

    The same loopback-only rule as `POST /documents/{id}/open`, checked first so a
    remote caller learns nothing about the item, and the walk the reads go
    through: a symlink anywhere on the path is refused there, so it is refused
    here (R14e-03)."""
    if not perimeter._client_is_local(request):
        raise HTTPException(403, "this server only opens editors for a client on its own machine")
    st = request.app.state
    row = deps._work_item_row(st, wid)
    rel = rel_of(st, row)
    path = worktree_file_path(*item_paths.locate(st.run_dirs, wid, rel)) if rel else None
    if path is None:
        raise HTTPException(404, missing)
    return {"work_item_id": wid, **_launch_editor(request, editor, path)}


@api_router.post("/work-items/{wid}/artifact/open")
async def open_work_item_artifact(wid: str, body: OpenDocument, request: Request):
    """Launch an editor on the pending gate's document. The gate's artifact
    has no index row, so the path is found the way `GET /artifact` reads it."""
    return _open_in_worktree(
        request,
        wid,
        body.editor,
        lambda st, row: board._gate_artifact(st, row, board._pending_gate(st, wid)),
        "this work item's gate has no artifact",
    )


def _produced_path(st, row, kind: str) -> str:
    """Where a task with `produces: <kind>` wrote its document
    (`item_paths.document`, the new place first, else the new name), or a 404
    when the item's chain names no such kind: no node produces it and no gate
    decides it (its `artifact`). Checked against the chain rather than the
    kind's spelling: only a kind the chain names becomes part of a path."""
    chain = store.materialized_chain_of(row)
    nodes = chain.chain.nodes if chain else ()
    kinds = {k for n in nodes for k in n.produces() if k}
    kinds |= {n.node.artifact for n in nodes if getattr(n.node, "artifact", None)}
    if kind not in kinds:
        raise HTTPException(404, f"no task of this work item produces {kind!r}")
    return item_paths.document(st.run_dirs, row["id"], kind) or item_paths.document_name(
        row["id"], kind
    )


@api_router.get("/work-items/{wid}/artifacts/{kind}")
async def get_produced_artifact(wid: str, kind: str, request: Request):
    """The document a task produced (its `produces: <kind>`), whether or not a gate
    is pending on it: what that task's Output shows, rather than the session
    note that only says where the document is.

    Read off the worktree as `GET /artifact` reads the pending gate's, so a task
    that has just written it shows what it wrote, and a chain revision rendered
    as its gate shows it. A file that is there and refused is refused here too,
    with why on the item's timeline. Once the worktree no longer has it, the copy
    the gate's approval indexed (`_ingest_approved_gate_artifact`) is the only
    one left, so that is read instead; with neither, a 404.
    """
    st = request.app.state
    row = deps._work_item_row(st, wid)  # 404s on an unknown work item
    rel = _produced_path(st, row, kind)
    result, reason = read_worktree_file(*item_paths.locate(st.run_dirs, wid, rel), DIFF_MAX_BYTES)
    if result is not None:
        body = None
        if kind == revision.CHAIN_REVISION:
            chain = store.materialized_chain_of(row)
            gates = (n.id for n in chain.chain.nodes if getattr(n.node, "artifact", None) == kind)
            gate = next(gates, None)
            if gate is not None:
                repo_id = deps.item_repo_id(st, row)
                slicing = slices.slicing_input(st.run_dirs, row, deps.max_slices(st))
                body = revision.render(result.text, chain, gate, st.library, repo_id, slicing)[0]
        shown = _worktree_document(st, wid, rel, result.text, result.truncated, body)
        return {"kind": kind, **shown}
    if reason != "absent":
        # The reason stays on the timeline (`artifact_refused`); the answer is
        # the one an absent file gets, so it cannot tell a reader which.
        await _refused(st, wid, rel, reason)
        raise HTTPException(404, f"this work item has no {kind}")
    # Indexed at approval under the name it had then: an item that ran before
    # the upgrade wrote it in its worktree's `.engineering/`.
    names = (rel, item_paths.legacy_document_name(wid, kind))
    indexed = next((d for d in st.indexer.documents_for_work_item(wid) if d["path"] in names), None)
    doc = indexed and st.indexer.get_document(indexed["document_id"])
    if not doc:
        raise HTTPException(404, f"this work item has no {kind}")
    return {
        "work_item_id": wid,
        "kind": kind,
        "path": indexed["path"],
        "title": doc["title"],
        "content": doc["content"],
        "truncated": False,
        # Kraft's own copy: the viewer offers no editor for it (as for a session note).
        "origin": doc.get("origin"),
    }


@api_router.post("/work-items/{wid}/artifacts/{kind}/open")
async def open_produced_artifact(wid: str, kind: str, body: OpenDocument, request: Request):
    """Launch an editor on a task's produced document, where it is on disk."""
    return _open_in_worktree(
        request,
        wid,
        body.editor,
        lambda st, row: _produced_path(st, row, kind),
        f"this work item has no {kind} on disk",
    )


async def _ingest_approved_gate_artifact(st, row, gate: str) -> None:
    """Persist the gate's artifact into the index now that it is approved.

    Approval, not the worktree's eventual removal, is the hook: it is the
    first moment the content is accepted rather than still being drafted, and
    it is a point every artifact-carrying gate already passes through. The
    document itself stays in the item's `docs/` until the item is abandoned
    (an older item's, in its worktree's `.engineering/`, which is never
    committed (`forge._work_product_pathspec`), goes with its worktree), so
    this copy is what search finds, and what an older item has left once
    archived.

    Best-effort end to end: a missing or unreadable artifact is
    `_read_worktree_artifact` recording why on the item's own timeline, and an
    indexer failure (a locked index, a read-only file, a model that will not
    load) is caught and logged rather than raised -- same contract
    `ingest_session_summary` gives the event-drain loop. The document is read
    here, before the approval moves the chain, but the ingest itself (which
    embeds it, and a missing model host can stall that for minutes) runs after
    the answer: a gate the agent already satisfied must not be held from
    clearing by the index's own health.
    """
    rel = board._gate_artifact(st, row, gate)
    if rel is None:
        return
    result = await _read_worktree_artifact(st, row["id"], rel)
    if result is None:
        return
    text, _truncated = result
    task = asyncio.ensure_future(_ingest_gate_artifact(st, row, rel, text))
    _ingest_tasks.add(task)
    task.add_done_callback(_ingest_tasks.discard)


#: Strong references to in-flight ingests; the loop holds tasks weakly.
_ingest_tasks: set[asyncio.Future] = set()


async def _ingest_gate_artifact(st, row, rel: str, text: str) -> None:
    try:
        await st.indexer.ingest_gate_artifact(
            repo=row["repo"], work_item_id=row["id"], path=rel, content=text
        )
    except Exception:  # noqa: BLE001
        logger.exception("gate artifact ingest failed for %s (%s)", row["id"], rel)
