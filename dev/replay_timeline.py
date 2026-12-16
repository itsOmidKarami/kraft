#!/usr/bin/env python
"""Replay the timeline fold over a COPY of a real database and compare every item's last frame
(and its slice children) with the stored rows. It reads the live database as its source,
read-only, by copying: the copy is made with SQLite's backup API (the source opened `mode=ro`;
the write-ahead log comes with it) into a scratch folder, the copy is opened read-only, and any
path under the live run directory (`~/.kraft/run`, `$KRAFT_HOME/run`, `$KRAFT_RUN_DIR`) is
refused, scratch included. Never run from a test: `main` refuses under pytest.

    uv run python dev/replay_timeline.py [--source PATH] [--scratch DIR] [--keep]

Each mismatch class (field, stored value, folded value) is listed with the items it hits. One
class is known and left as it is: an abandoned item whose stored row keeps a `retry_at` or a
`current_node_id` it no longer has (on one real database, 3 of 360 items; the rest fold with no
mismatch). A class that is not that one is a bug to fix in the fold or to record as a
gap, never to draw silently. The fold time of each item is measured, and the five slowest are
printed (the fold is quadratic in places: Kraft-131gd).

Exit status: 0 when every last frame matches, 1 when some do not, 2 when the replay did not run
(a refused path, a source that cannot be opened, or a run from a test)."""

from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

from kraft import store, timeline, timeline_read


class Refused(Exception):
    """A path the replay will not touch."""


def protected_dirs() -> list[Path]:
    dirs = [Path.home() / ".kraft" / "run"]
    if home := os.environ.get("KRAFT_HOME"):
        dirs.append(Path(home) / "run")
    if run := os.environ.get("KRAFT_RUN_DIR"):
        dirs.append(Path(run))
    return [d.resolve() for d in dirs]


def refuse_if_protected(path: Path) -> Path:
    """`path` resolved (symlinks followed), or `Refused` when it is, or is under, a live run
    directory."""
    real = Path(path).expanduser().resolve()
    for live in protected_dirs():
        if real == live or real.is_relative_to(live):
            raise Refused(
                f"{path} is under {live}, the live run directory: the replay never writes or "
                "opens there"
            )
    return real


def copy_database(source: Path, scratch: Path) -> Path:
    """`source` copied into `scratch/orchestrator.db` with the backup API. The source is opened
    read-only; the scratch folder is checked before it is made."""
    scratch = refuse_if_protected(scratch)
    dest = scratch / "orchestrator.db"
    if dest.exists():
        raise Refused(f"{dest} already exists: the replay does not overwrite a copy")
    # opened and read before the scratch folder is made: a missing or unreadable source leaves
    # nothing behind
    src = sqlite3.connect(Path(source).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        src.execute("SELECT 1 FROM sqlite_master LIMIT 1")
        scratch.mkdir(parents=True, exist_ok=True)
        dst = sqlite3.connect(dest)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    return dest


def open_readonly(copy: Path) -> sqlite3.Connection:
    real = refuse_if_protected(copy)
    conn = sqlite3.connect(real.as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    return conn


_FIELDS = ("status", "stop_kind", "current_node_id", "retry_at")


def mismatches(row, frame) -> list[tuple]:
    """(field, stored, folded) for each column of the stored row that the item's last frame
    disagrees with. `archived_at` is compared as set or not: the event's time is not the
    column's."""
    out = [(k, row[k], frame[k]) for k in _FIELDS if row[k] != frame[k]]
    if (row["archived_at"] is None) != (frame["archived_at"] is None):
        out.append(
            ("archived_at", row["archived_at"] is not None, frame["archived_at"] is not None)
        )
    return out


def current_children(children: Sequence[Mapping], row: Mapping) -> list[Mapping]:
    """The children of the parent's current generation, as the live slices summary filters them:
    the generation of the parent's group state. A parent with no group state shows every child
    live, but the fold only knows the generation an event forked, so there the newest generation
    stands in for it (it would otherwise report every earlier generation as a mismatch)."""
    state = store.GroupState.from_json(row["group_state"]) if row["group_state"] else None
    if state is not None:
        generation = state.generation
    else:
        generation = max((k["slice_generation"] or 0 for k in children), default=None)
    return [k for k in children if generation is None or k["slice_generation"] == generation]


def child_mismatches(stored: Sequence[Mapping], folded: Sequence[Mapping] | None) -> list[tuple]:
    """(field, stored, folded) where the last frame's `children` disagree with the item's stored
    child rows of the current generation: the number of children when their ids differ, then
    each shared child's status."""
    folded = folded or []
    out: list[tuple] = []
    if sorted(k["id"] for k in stored) != sorted(k["id"] for k in folded):
        out.append(("children", len(stored), len(folded)))
    by_id = {k["id"]: k for k in folded}
    out += [
        ("child status", k["status"], by_id[k["id"]]["status"])
        for k in stored
        if k["id"] in by_id and by_id[k["id"]]["status"] != k["status"]
    ]
    return out


def slowest(timings: Sequence[tuple], n: int = 5) -> list[tuple]:
    """The `n` largest `(seconds, item id, events)`, slowest first."""
    return sorted(timings, reverse=True)[:n]


def replay(
    conn: sqlite3.Connection, now: datetime
) -> tuple[int, dict[tuple, list[str]], list[tuple]]:
    """(items folded, mismatch class -> item ids, `(seconds, id, events)` of each fold). An item
    that cannot be read or folded is a class of its own (`("error", type, message)`), so one bad
    item does not hide the rest."""
    classes: dict[tuple, list[str]] = defaultdict(list)
    timings: list[tuple] = []
    done = 0
    for row in conn.execute("SELECT * FROM work_items ORDER BY created_at").fetchall():
        try:
            inp = timeline_read.read(conn, row)
            started = time.perf_counter()
            body = timeline_read.fold(inp, now)
            timings.append((time.perf_counter() - started, row["id"], len(inp.rows)))
        except Exception as exc:  # noqa: BLE001 - a diagnostic reports what breaks, whatever it is
            classes[("error", type(exc).__name__, str(exc)[:80])].append(row["id"])
            continue
        done += 1
        if body["frames"]:
            last = timeline.expand(body["frames"])[-1]
            found = mismatches(row, last)
            stored = current_children(
                store.children_of(conn, row["id"], every_generation=True), row
            )
            found += child_mismatches(stored, last.get("children"))
            for m in found:
                classes[m].append(row["id"])
    return done, dict(classes), timings


def _default_source() -> Path:
    run = (
        os.environ.get("KRAFT_RUN_DIR")
        or Path(os.environ.get("KRAFT_HOME") or Path.home() / ".kraft") / "run"
    )
    return Path(run) / "orchestrator.db"


def main(argv: list[str] | None = None) -> int:
    if "PYTEST_CURRENT_TEST" in os.environ or "pytest" in sys.modules:
        print(
            "refusing: the replay reads a real database and is never run from a test",
            file=sys.stderr,
        )
        return 2
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--source", type=Path, default=_default_source())
    parser.add_argument(
        "--scratch", type=Path, help="folder for the copy (default: a new temporary one)"
    )
    parser.add_argument("--keep", action="store_true", help="leave the copy in the scratch folder")
    args = parser.parse_args(argv)
    return run(args.source, args.scratch, args.keep)


def run(source: Path, scratch_dir: Path | None, keep: bool) -> int:
    scratch = scratch_dir or Path(tempfile.mkdtemp(prefix="kraft-replay-"))
    try:
        copy = copy_database(source, scratch)
        conn = open_readonly(copy)
        try:
            done, classes, timings = replay(conn, datetime.now(UTC))
        finally:
            conn.close()
    except Refused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    except (sqlite3.Error, OSError) as exc:  # not 1: that is "mismatches found"
        print(f"cannot read {source}: {exc}", file=sys.stderr)
        return 2
    finally:
        if not keep and scratch_dir is None:
            shutil.rmtree(scratch, ignore_errors=True)
    print(f"folded {done} items from a copy of {source} in {sum(t[0] for t in timings):.2f}s")
    print("  slowest folds:")
    for seconds, wid, events in slowest(timings):
        print(f"    {seconds:.3f}s  {wid}  ({events} events)")
    for (field, stored, folded), ids in sorted(classes.items(), key=lambda kv: -len(kv[1])):
        sample = ", ".join(ids[:5])
        print(f"  {field}: stored {stored!r}, folded {folded!r}: {len(ids)} items, e.g. {sample}")
    if not classes:
        print("  every last frame matches its stored row")
    return 1 if classes else 0


if __name__ == "__main__":
    raise SystemExit(main())
