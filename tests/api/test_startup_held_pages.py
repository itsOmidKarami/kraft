"""A server that starts while an agent reviews a gate (`role_asks.pages_under_review`)."""

from __future__ import annotations

import asyncio

import pytest
from support.gate_review import _chain2, _seed_at_gate

from kraft import db
from kraft.paths import RunDirs


@pytest.fixture
def under_review(tmp_path):
    """An item left at a gate its reviewer decides. Placed before the server
    starts, so it comes before `client` in a test's arguments."""

    async def seed():
        run_dirs = RunDirs(tmp_path / "run").ensure()
        database = await db.Database.open(run_dirs.db)
        try:
            await _seed_at_gate(database, run_dirs, "w1", _chain2(run_dirs), auto_gate=True)
            return database.read(
                lambda c: c.execute(
                    "SELECT seq FROM events WHERE type = 'gate_requested'"
                ).fetchone()[0]
            )
        finally:
            await database.close()

    return asyncio.run(seed())


def test_a_restart_during_a_review_still_owes_the_person_its_page(under_review, client):
    """What was held was in memory: a review that then ended undecided told nobody."""
    assert list(client.app.state.notifier.held) == [under_review]
