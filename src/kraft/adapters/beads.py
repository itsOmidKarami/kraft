from __future__ import annotations

import asyncio
import json
import subprocess

#: `bd create` refuses a title longer than this. A fact about the tracker, kept
#: next to the call that hits it rather than in the API that guards it, so the
#: number and the reason for it live together. Not asked of `bd` at runtime: a
#: subprocess round trip to learn a constant.
MAX_TITLE = 500

#: How intake starts its reason when there was no `bd` to run.
NOT_INSTALLED = "bd is not installed"


async def intake(title: str, *, description: str | None = None, cwd: str | None = None) -> str:
    proc = await asyncio.to_thread(
        subprocess.run,
        [
            "bd",
            "create",
            "--json",
            "--title",
            title,
            "-d",
            description or "Created by the Kraft orchestrator.",
            "--type",
            "task",
        ],
        cwd=cwd,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        # Not check=True: CalledProcessError's message names the argv and the
        # exit status and not `proc.stderr`, so "no beads database found" never
        # reached the caller (Kraft-ibwj). Raise bd's own words instead — at the
        # source, so the log line, the event payload and every future caller get
        # the cause, not just the one call site that formats the exception.
        detail = (proc.stderr or proc.stdout or "").strip() or "no output"
        raise RuntimeError(f"bd create failed (exit {proc.returncode}): {detail}")
    out = proc.stdout
    # --json prints the issue object to stdout; slice from the first "{" in case
    # bd prepends an advisory line.
    if "{" not in out:
        raise RuntimeError(f"bd create emitted no JSON: {out!r} stderr={proc.stderr!r}")
    return json.loads(out[out.index("{") :])["id"]


async def complete(bead_id: str, *, cwd: str | None = None, reason: str | None = None) -> None:
    await asyncio.to_thread(
        subprocess.run,
        ["bd", "close", bead_id, *(["--reason", reason] if reason else [])],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    )


async def annotate(bead_id: str, text: str, *, cwd: str | None = None) -> None:
    """Append a comment to a bead, leaving it open."""
    await asyncio.to_thread(
        subprocess.run,
        ["bd", "comments", "add", bead_id, text],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    )


async def search(q: str, *, cwd: str | None = None, limit: int = 5) -> list[dict]:
    """Live bead search — a thin `bd search --json` passthrough (06 §6.1).

    Live, not indexed: the search overlay's own results are a lagging shadow of
    the repo, and this footer strip is the one line in it that is not.

    `--status all` because a completed work item closes its bead: without it the
    finished work is exactly what the strip cannot find (Kraft-evm). Callers get
    the status per row and can say so.

    Best-effort by contract: no `bd` on PATH is a missing footer strip, not a
    500 on the search route (Kraft-9m4).
    """
    try:
        proc = await asyncio.to_thread(
            subprocess.run,
            ["bd", "search", q, "--json", "--status", "all"],
            cwd=cwd,
            capture_output=True,
            text=True,
        )
    except (OSError, ValueError):
        return []
    if proc.returncode != 0 or "[" not in proc.stdout:
        return []
    try:
        rows = json.loads(proc.stdout[proc.stdout.index("[") :])
    except json.JSONDecodeError:
        return []
    return [
        {
            "id": r.get("id"),
            "title": r.get("title"),
            "status": r.get("status"),
            "issue_type": r.get("issue_type"),
        }
        for r in rows[:limit]
        if isinstance(r, dict)
    ]


async def ready(*, cwd: str | None = None) -> list[dict]:
    """Beads with no unmet blockers — a thin `bd ready --json` passthrough.

    Best-effort: a repo with no beads workspace, a `bd` that is not installed,
    a non-zero exit, or output that is not JSON all answer `[]`. The only
    caller is a poller, and a poller that raises kills its own task and
    silently stops picking work up.
    """
    try:
        proc = await asyncio.to_thread(
            subprocess.run,
            ["bd", "ready", "--json"],
            cwd=cwd,
            capture_output=True,
            text=True,
        )
    except (OSError, ValueError):
        # OSError: bd is not installed / cwd does not exist. ValueError: text=True
        # decodes stdout as UTF-8, which raises UnicodeDecodeError (a ValueError
        # subclass) on a bd that emits invalid bytes.
        return []
    if proc.returncode != 0 or "[" not in proc.stdout:
        return []
    try:
        rows = json.loads(proc.stdout[proc.stdout.index("[") :])
    except json.JSONDecodeError:
        return []
    return [
        {
            "id": r.get("id"),
            "title": r.get("title"),
            "priority": r.get("priority"),
            "issue_type": r.get("issue_type"),
            # The bead's own brief. Auto-intake has no human to retype it, so a
            # description dropped here is a description lost.
            "description": r.get("description"),
        }
        for r in rows
        if isinstance(r, dict) and r.get("id") and r.get("title")
    ]


async def blocked_by(bead_ids: list[str], *, cwd: str | None = None) -> list[str]:
    """The union of unmet blockers across every id in `bead_ids` -- a thin
    `bd blocked --json` passthrough, one call for the whole set.

    Best-effort, the same contract as `ready`/`search`: no `bd`, a bad `cwd`,
    a non-zero exit, or output that is not JSON all answer `[]`, never raise.
    Scans `bd blocked`'s own list once and collects `blocked_by` from every
    row whose `id` is in `bead_ids` -- `[]` when none of them appear (none
    blocked) just as much as when bd could not be asked at all. The caller
    cannot tell "no bd" from "not blocked" apart from this return value, and
    does not need to: either way, nothing here should stop a dispatch.

    `bead_ids` empty short-circuits to `[]` without shelling out -- an item
    with no bead at all (bd was down at intake) and no `implements_beads`
    passes nothing here to ask about.
    """
    if not bead_ids:
        return []
    try:
        proc = await asyncio.to_thread(
            subprocess.run,
            ["bd", "blocked", "--json"],
            cwd=cwd,
            capture_output=True,
            text=True,
        )
    except (OSError, ValueError):
        # OSError: bd is not installed / cwd does not exist. ValueError:
        # text=True decodes stdout as UTF-8, which raises UnicodeDecodeError
        # (a ValueError subclass) on a bd that emits invalid bytes. Same
        # unparenthesised PEP 758 form beads.py's own existing `except`
        # clauses already use (plan-review finding 6) -- not `except
        # (OSError, ValueError):`.
        return []
    if proc.returncode != 0 or "[" not in proc.stdout:
        return []
    try:
        rows = json.loads(proc.stdout[proc.stdout.index("[") :])
    except json.JSONDecodeError:
        return []
    wanted = set(bead_ids)
    seen: list[str] = []
    for r in rows:
        if not isinstance(r, dict) or r.get("id") not in wanted:
            continue
        for blocker in r.get("blocked_by") or []:
            if blocker not in seen:
                seen.append(blocker)
    return seen
