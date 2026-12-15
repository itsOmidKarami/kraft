"""`store/_common.py`: the helpers every store module writes through."""

from __future__ import annotations

from support.store_fixtures import mk_item

from kraft import events
from kraft.store._common import record_state


def _recorded(database, wid="w1") -> list[dict]:
    """The payloads of `work_item_state_recorded`, oldest first."""
    evs = database.read(lambda c: events.read_after(c, 0, wid))
    return [e["payload"] for e in evs if e["type"] == "work_item_state_recorded"]


async def test_record_state_writes_the_row_as_it_stands(database):
    await mk_item(database)
    await database.write(
        lambda c: c.execute(
            "UPDATE work_items SET status = 'waiting', stop_kind = 'wait', "
            "current_node_id = 'verification', retry_at = '2026-12-16T10:00:00+00:00' "
            "WHERE id = 'w1'"
        )
    )
    await database.write(lambda c: record_state(c, "w1", by="test"))
    assert _recorded(database) == [
        {
            "status": "waiting",
            "stop_kind": "wait",
            "node_id": "verification",
            "retry_at": "2026-12-16T10:00:00+00:00",
            "by": "test",
        }
    ]
    [ev] = [
        e
        for e in database.read(lambda c: events.read_after(c, 0, "w1"))
        if e["type"] == "work_item_state_recorded"
    ]
    assert ev["node_id"] == "verification"
