"""`deps.refuse_while_a_stopped_session_exits`: what a door does about a
session a restart adopted and something then stopped, still exiting."""

from __future__ import annotations

import asyncio

import pytest
from fastapi import HTTPException
from support.api import _cancel_task, _paused
from support.sessions import _adopted


@pytest.mark.parametrize(
    ("status", "exits_in", "refused"),
    [("paused", 0.05, False), ("paused", None, True), ("running", None, False)],
    ids=["exits-within-the-wait", "still-exiting", "not-stopped"],
)
def test_a_door_waits_for_a_stopped_sessions_exit_and_refuses_only_one_still_at_it(
    client, repo, monkeypatch, status, exits_in, refused
):
    """Its adopted task still closes, syncs and sweeps once the process ends:
    a door waits for it, and refuses (starting nothing) only while it is
    still at it after the wait. A session nothing stopped is not its to wait
    for."""
    from kraft import ids
    from kraft.api import deps

    monkeypatch.setattr(deps, "STOPPED_EXIT_S", 0.5)
    wid = _paused(client, repo, chain_template="default")
    st = client.app.state

    async def check() -> bool:
        exit_path = asyncio.sleep(exits_in) if exits_in else None
        task = await _adopted(client.app, wid, status=status, exit_path=exit_path)
        try:
            await deps.refuse_while_a_stopped_session_exits(st, wid)
        except HTTPException as exc:
            assert exc.status_code == 409 and "still finishing" in exc.detail
            return True
        finally:
            done = task.done()
            await _cancel_task(client.app, ids.qualified(wid, "x1"))
        assert done or status == "running"
        return False

    assert client.portal.call(check) is refused
