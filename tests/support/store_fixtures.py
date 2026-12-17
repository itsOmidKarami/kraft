"""Shared scaffolding for the `test_store_*` files split out of `test_store.py`."""

import json

from kraft import db, events, store

CHAIN = json.dumps(
    {
        "template_id": "quick-task",
        "nodes": [
            {"id": "env_setup", "tasks": ["on.env.prepare"], "gate_after": None},
            {"id": "verify", "tasks": ["on.test.run"], "gate_after": None},
        ],
    }
)


async def open_db(tmp_path):
    return await db.Database.open(tmp_path / "orchestrator.db")


def mk_item(database, wid="w1"):
    return database.write(
        lambda c: store.create_work_item(
            c,
            id=wid,
            bead_id="B-1",
            title="t",
            repo="/r",
            chain_template="quick-task",
            chain_definition=CHAIN,
        )
    )


def pause_w1(c):
    """A person's pause of `w1`, as a write."""
    store.pause_work_item(c, "w1", [])


def events_of(database, wid="w1"):
    """Every event of `wid`, oldest first."""
    return database.read(lambda c: events.read_after(c, 0, wid))
