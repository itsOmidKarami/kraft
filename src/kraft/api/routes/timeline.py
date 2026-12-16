"""`GET /api/work-items/{wid}/timeline`: an item's history, folded once on the server."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from fastapi import Request

from kraft import events, store, timeline
from kraft.api import api_router, deps
from kraft.api.schemas import Timeline

_CACHE_SIZE = 64


def _cache_key(c, wid: str) -> int:
    """The `seq` of the item's newest event: an answer is current while it has not moved.
    (A slice parent's children are not read in this release; PR 3 adds their newest `seq`
    here, with the test that fails without it.)"""
    (last,) = c.execute(
        "SELECT COALESCE(MAX(seq), 0) FROM events WHERE work_item_id = ?", (wid,)
    ).fetchone()
    return last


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
    evs = st.db.read(lambda c: events.read_after(c, 0, wid))
    chain = store.chain_view(row)
    body = await asyncio.to_thread(timeline.build, evs, chain=chain, now=datetime.now(UTC))
    if body.pop("clock_sensitive"):  # still inside the launch window: stale in a minute
        cache.pop(wid, None)
        return body
    cache[wid] = (body["last_seq"], body)  # the seq actually folded, not the one read before it
    while len(cache) > _CACHE_SIZE:
        cache.popitem(last=False)
    return body
