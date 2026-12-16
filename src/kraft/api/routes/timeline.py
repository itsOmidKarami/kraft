"""`GET /api/work-items/{wid}/timeline`: an item's history, folded once on the server."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from fastapi import Request

from kraft import events, store, timeline
from kraft.api import api_router, deps
from kraft.api.schemas import Timeline

_CACHE_SIZE = 64
#: Events across every cached body. A body grows with the item's events (a frame per write),
#: so this bounds memory where the count alone would not: one 10,000-event item is a few
#: megabytes. An answer bigger than the budget is built each time and not kept.
_CACHE_EVENTS = 20_000


def _cache_key(c, wid: str) -> int:
    """The `seq` of the item's newest event: an answer is current while it has not moved.
    (A slice parent's children are not read in this release; PR 3 adds their newest `seq`
    here, with the test that fails without it.)"""
    (last,) = c.execute(
        "SELECT COALESCE(MAX(seq), 0) FROM events WHERE work_item_id = ?", (wid,)
    ).fetchone()
    return last


def _fold(rows, chain) -> dict:
    """Decode the payloads and fold them: the work that needs no connection, off the loop."""
    return timeline.build(events.decode(rows), chain=chain, now=datetime.now(UTC))


@api_router.get("/work-items/{wid}/timeline", responses={200: {"model": Timeline}})
async def get_timeline(wid: str, request: Request):
    """The item's path through its chain, folded from its events: the visits to each node, the
    quiet stretches between them, the plan task starts, and the item's state after each write,
    as the item page shows it. Read-only. Answers 404 for an unknown item."""
    st = request.app.state
    row = deps._work_item_row(st, wid)
    cache = st.timeline_cache  # set at startup, beside `st.db`: one per start of the app
    last = st.db.read(lambda c: _cache_key(c, wid))
    hit = cache.get(wid)
    if hit is not None and hit[0] == last:
        cache.move_to_end(wid)
        return hit[1]
    # The database connection belongs to the loop's thread: the rows are fetched here, and
    # the JSON decode of every payload and the fold run in a worker thread.
    rows = st.db.read(lambda c: events.read_rows_after(c, 0, wid))
    chain = store.chain_view(row)
    body = await asyncio.to_thread(_fold, rows, chain)
    if body.pop("clock_sensitive"):  # still inside the launch window: stale in a minute
        cache.pop(wid, None)
        return body
    cache.pop(wid, None)
    if body["events_total"] <= _CACHE_EVENTS:
        cache[wid] = (body["last_seq"], body)  # the seq actually folded, not the one read before
        while len(cache) > _CACHE_SIZE or sum(b["events_total"] for _, b in cache.values()) > (
            _CACHE_EVENTS
        ):
            cache.popitem(last=False)
    return body
