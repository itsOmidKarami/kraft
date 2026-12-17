"""Which work item a session is standing in, and the self-action guard that
reads it."""

from __future__ import annotations

import os
from pathlib import Path

from kraft import config
from kraft.client import transport
from kraft.paths import RunDirs, default_run_dir


def absolute_path(path: str) -> str:
    """`path` made absolute against the caller's cwd, `~` expanded.

    The server resolves a relative path against its OWN cwd, so `kraft repo
    connect .` connected whatever directory the daemon started in (Kraft-9efnk.32).
    Every client call that sends a filesystem path goes through this first. An
    absolute path comes back unchanged (no symlink resolution): the server
    already matches either spelling (`deps._connected`).

    A remote console sends a path on the server's disk, so it goes as given.
    """
    if transport.is_remote():
        return path
    return os.path.abspath(os.path.expanduser(path))


#: What a client given `--server` refuses, before it sends anything: the server
#: would resolve this machine's paths against its own disk.
REMOTE_ATTACHMENT = (
    "a spec or plan is read from the server's own disk, so it can't be attached "
    "from another machine: file the item without one"
)
REMOTE_REPO_PATH = "name the repo by its absolute path on the server's machine"
REMOTE_NO_ITEM = "no work item: pass a work item id"


def repo_path(path: str | None) -> str:
    """The repo path to send: `path`, else the cwd, made absolute. From another
    machine only a path on the server's disk will do: absolute, or `~/...`,
    which the server expands against its own home."""
    if transport.is_remote():
        if not path or not (os.path.isabs(path) or path.startswith("~")):
            raise transport.ClientError(REMOTE_REPO_PATH, kind=transport.Failure.REFUSED)
        return path
    return absolute_path(path or os.getcwd())


def no_work_item(local: str) -> transport.ClientError:
    """The refusal for a call that names no item and stands in none: `local`
    names this machine's worktrees, which mean nothing to a remote server."""
    return transport.ClientError(
        REMOTE_NO_ITEM if transport.is_remote() else local, kind=transport.Failure.REFUSED
    )


def attachment_paths(spec: str | None, plan: str | None) -> list[dict] | None:
    """A spec and a plan to attach, as `create_work_item` takes them, each
    made absolute against the caller's cwd. The server joins a relative path
    onto a candidate root (the repo, or the worktree the call is made from),
    never onto the cwd, so `specs/x.md` from a subdirectory of either would
    miss both; absolute, it is still accepted only if it lands inside one of
    them. None for neither."""
    found = [
        {"kind": kind, "path": str(Path(value).expanduser().resolve())}
        for kind, value in (("spec", spec), ("plan", plan))
        if value
    ]
    return found or None


def resolve_context(cwd: Path | None = None) -> tuple[str | None, str]:
    """`(work_item_id, origin)` for the session calling us.

    `origin` is `"worker"` only when `$KRAFT_WORK_ITEM_ID` is set, which the
    executor injects into sessions it starts. The self-action guard keys on it,
    so a worker that lost the variable would read as a human — which is why the
    guard and the injection have to ship together (design §4).

    A human-started session is identified by its directory instead: the executor
    lays worktrees out as `run_dirs.worktrees / work_item_id`.
    """
    if transport.is_remote():
        return None, "user"  # this machine's worktrees are not the server's
    wid = os.environ.get("KRAFT_WORK_ITEM_ID")
    if wid:
        return wid, "worker"
    worktrees = RunDirs(Path(os.environ.get("KRAFT_RUN_DIR") or default_run_dir())).worktrees
    try:
        worktrees = worktrees.resolve()
        here = (cwd or Path.cwd()).resolve()
    except OSError:
        return None, "user"
    for candidate in (here, *here.parents):
        if candidate.parent == worktrees:
            return candidate.name, "user"
    return None, "user"


async def in_place_item(cwd: Path | None = None) -> str | None:
    """The in-place item of the cwd's connected repo whose branch is checked
    out there, or None. Kraft names every item's branch `kraft/...`, so on any
    other branch the server is not asked."""
    branch = config.git_read(
        cwd or Path.cwd(), "symbolic-ref", "--short", "-q", "HEAD", expected_failure=True
    )
    if not branch or not branch.startswith("kraft/"):
        return None
    repo = await resolve_repo(cwd)
    if repo is None:
        return None
    # shortcut: reads the whole board to find one row; a `?branch=` filter on
    # the list route if boards grow large enough for that to matter.
    items = (await transport._get("/work-items"))["items"]
    # `.get`: an older server's rows carry no `in_place`.
    return next(
        (
            i["id"]
            for i in items
            if i.get("in_place") and i.get("branch") == branch and i["repo"] == repo
        ),
        None,
    )


async def standing_item(cwd: Path | None = None) -> tuple[str | None, str]:
    """`resolve_context`, else the in-place item checked out where the
    session stands (`in_place_item`)."""
    wid, origin = resolve_context(cwd)
    if wid or transport.is_remote():  # this machine's checkout is not the server's
        return wid, origin
    return await in_place_item(cwd), origin


async def resolve_repo(cwd: Path | None = None) -> str | None:
    """The connected repo the cwd is inside, or None.

    Reads `GET /repos` rather than parsing `repos.yaml`: a local YAML read would
    work with the server down, but it puts a second reader on config the API
    already owns and shapes, and every verb that uses this answer needs the
    server anyway.

    Parents are walked so a submodule checkout resolves to the connected
    superproject. `config.normalized_repo_root`, not a bare `--show-toplevel`,
    so a linked worktree ($KRAFT_HOME worktree or any other) resolves to its
    main checkout instead of having no connected ancestor at all (Kraft-tc33).

    Auto-connected child repos (`managed: false`, from `_auto_connect_children`)
    are skipped rather than returned: Phase 1 registers submodules as disabled
    entries for the Settings screen, but does not change item routing, so
    walking outward past a nearer disabled child still lands on the nearest
    *managed* ancestor, not the outermost one (Kraft, review of repos.py:173,
    context.py:60).
    """
    if transport.is_remote():
        return None  # the cwd is on this machine, the repos are on the server's
    here = cwd or Path.cwd()
    root = config.normalized_repo_root(here)
    if root is None:
        return None
    payload = await transport._get("/repos")
    connected = {entry["path"]: entry for entry in payload["repos"]}
    for candidate in (root, *root.parents):
        entry = connected.get(str(candidate))
        if entry is not None and entry.get("managed", True):
            return str(candidate)
    return None


#: The server's `kraft.store.MIN_PREFIX`: below it a value is never read as
#: the start of a work item id. The client imports neither `kraft.store` nor
#: `kraft.api`, so the number is kept here too.
_MIN_PREFIX = 4


async def _forbid_self_action(work_item_id: str | None) -> str:
    """Resolve the target of an act call, refusing a worker's own item.

    Design §6 rule 2. A worker session approving its own gate would collapse the
    human-gate model, so the refusal sits at the boundary the agent cannot route
    around rather than in a skill's prose. Client-side because `origin` is known
    only here: `kraft.api.perimeter` sees an authenticated local caller either way.

    A value the worker's own id starts with, `_MIN_PREFIX` characters or more,
    is its own item too: the server reads it as that id whenever no other id
    starts the same way, and no other id is the whole of it, since intake
    refuses a new id that is the start of an existing one.
    """
    resolved, origin = resolve_context() if work_item_id else await standing_item()
    target = work_item_id or resolved
    if target is None:
        raise no_work_item("no work item: pass an id, or run from a Kraft worktree")
    own = target == resolved or (
        resolved is not None and len(target) >= _MIN_PREFIX and resolved.startswith(target)
    )
    if origin == "worker" and own:
        raise PermissionError(
            f"a worker session cannot act on its own work item ({resolved}). "
            "Gates are where a human decides; report what you found instead."
        )
    return target


async def resolve_work_item(work_item_id: str | None) -> str:
    """An explicit id, or the item this session is standing in.

    Not `_forbid_self_action`: reading your own logs is exactly what a worker
    session should be able to do. The guard is about acting, not looking.

    Public because `cli.py` must not become a second definition of what a
    work item is (Kraft-t5s9).
    """
    if work_item_id:
        return work_item_id
    resolved, _origin = await standing_item()
    if resolved is None:
        raise no_work_item("no work item: pass an id, or run from a Kraft worktree")
    return resolved
