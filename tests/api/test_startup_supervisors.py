"""What the server does with open agents' supervisors: the closer it installs, the stop's join."""

from __future__ import annotations

import asyncio


def test_the_server_installs_the_supervisors_closer(client):
    from kraft import open_agents, supervisor

    assert isinstance(open_agents.current(), supervisor.SupervisorCloser)


def test_a_stop_joins_every_supervisor_before_the_database_closes(client_factory):
    from types import SimpleNamespace

    from kraft import supervisor

    seen = {}

    async def arrange(client):
        async def body():
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                # The database is still open: a supervisor mid-close would need it.
                seen["db"] = client.app.state.db.read(lambda c: c.execute("SELECT 1").fetchone()[0])
                raise

        supervisor._registry["wx"] = SimpleNamespace(task=asyncio.ensure_future(body()))
        await asyncio.sleep(0)  # the body is running, so the cancel reaches its handler

    try:
        with client_factory() as client:
            client.portal.call(arrange, client)
        assert seen == {"db": 1}
    finally:
        supervisor._registry.clear()
