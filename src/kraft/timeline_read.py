"""What the timeline fold reads for one item, and the fold itself. The route reads on its loop's
thread (`read`) and folds off it (`fold`); `dev/replay_timeline.py` calls both on a copy of a
database."""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from kraft import events, store, timeline, timeline_chain


@dataclass(frozen=True)
class Inputs:
    rows: list  # the item's event rows, payloads not yet decoded
    row: Mapping  # its `work_items` row
    forks: list  # its `RunFork`s, oldest first
    children: list  # (child row as a dict, the child's event rows) for every generation


def read(c: sqlite3.Connection, row: Mapping) -> Inputs:
    wid = row["id"]
    kids = store.children_of(c, wid, every_generation=True)
    return Inputs(
        rows=events.read_rows_after(c, 0, wid),
        row=row,
        forks=store.run_forks(c, wid),
        children=[(k, events.read_rows_after(c, 0, k["id"])) for k in kids],
    )


def fold(inp: Inputs, now: datetime) -> dict:
    """The timeline body (with the server's own `clock_sensitive` flag still in it)."""
    evs = events.decode(inp.rows)
    row = inp.row
    chain = store.chain_view(row)
    history = timeline_chain.history(
        current=chain,
        current_raw=row["run_chain"] or row["materialized_chain"],
        intake_raw=row["materialized_chain"],
        forks=inp.forks,
        evs=evs,
    )
    children = [
        timeline.Child(
            id=k["id"], slice_key=k["slice_key"], title=k["title"], events=events.decode(rows)
        )
        for k, rows in inp.children
    ]
    return timeline.build(
        evs,
        chain=chain,
        now=now,
        history=history,
        overrides=store.work_item_payload(row),
        children=children,
    )
