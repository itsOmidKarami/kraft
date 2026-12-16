"""`store/_common.py`: the helpers every store module writes through."""

from __future__ import annotations

import pytest
from support.store_fixtures import mk_item

from kraft import events, store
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


def _waiting(c):
    c.execute(
        "UPDATE work_items SET status = 'waiting', stop_kind = 'wait', "
        "retry_at = '2026-12-16T10:00:00+00:00' WHERE id = 'w1'"
    )


def _paused(c):
    store.pause_work_item(c, "w1", [])


def _queued_from_config_stop(c):
    c.execute("UPDATE work_items SET status = 'needs_human', stop_kind = 'config' WHERE id = 'w1'")
    assert store.queue_work_item(
        c, "w1", verb="retry", body={}, headers={}, from_statuses=["needs_human"]
    )


@pytest.mark.parametrize(
    ("seed", "act", "want"),
    [
        pytest.param(
            _waiting,
            lambda c: store.mark_reentered(c, "w1"),
            {"status": "active", "stop_kind": None, "retry_at": None, "by": "mark_reentered"},
            id="reentered",
        ),
        pytest.param(
            _paused,
            lambda c: store.claim_for_run(c, "w1", from_statuses=["paused"]),
            {"status": "active", "stop_kind": None, "retry_at": None, "by": "claim_for_run"},
            id="claimed",
        ),
        pytest.param(
            _queued_from_config_stop,
            lambda c: store.take_queued(c, "w1"),
            {"status": "needs_human", "stop_kind": "config", "by": "take_queued"},
            id="put-back",
        ),
        pytest.param(
            lambda c: None,
            lambda c: store.load_chain(c, "w1", "env_setup"),
            {"node_id": "env_setup", "by": "load_chain"},
            id="loaded",
        ),
        pytest.param(
            lambda c: None,
            lambda c: store.stand_at(c, "w1", "verify"),
            {"node_id": "verify", "by": "stand_at"},
            id="stood",
        ),
    ],
)
async def test_a_silent_write_records_the_new_state(database, seed, act, want):
    await mk_item(database)
    await database.write(seed)
    before = len(_recorded(database))
    await database.write(act)
    after = _recorded(database)
    assert len(after) == before + 1
    assert want.items() <= after[-1].items()


async def test_a_claim_and_its_callers_event_record_one_state(database):
    await mk_item(database)
    await database.write(lambda c: store.pause_work_item(c, "w1", []))
    await database.write(lambda c: store.claim_for_run(c, "w1", from_statuses=["paused"]))
    await database.write(lambda c: store.resume_work_item(c, "w1", None))
    types = [e["type"] for e in database.read(lambda c: events.read_after(c, 0, "w1"))]
    assert types[-2:] == ["work_item_state_recorded", "work_item_resumed"]
    assert types.count("work_item_state_recorded") == 1


@pytest.mark.parametrize(
    ("status", "act"),
    [
        pytest.param(
            "active",
            lambda c: store.claim_for_run(c, "w1", from_statuses=["paused"]),
            id="claim-wrong-status",
        ),
        pytest.param("active", lambda c: store.take_queued(c, "w1"), id="take-not-queued"),
        pytest.param(
            "completed",
            lambda c: store.claim_for_run(c, "w1", from_statuses=["completed"]),
            id="claim-ended",
        ),
    ],
)
async def test_a_write_that_did_not_take_records_nothing(database, status, act):
    await mk_item(database)
    await database.write(
        lambda c: c.execute("UPDATE work_items SET status = ? WHERE id = 'w1'", (status,))
    )
    await database.write(act)
    assert _recorded(database) == []
