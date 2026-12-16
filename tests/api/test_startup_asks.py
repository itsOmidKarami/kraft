"""What the server does about asks at start and stop: nothing that was waiting survives a
restart, and the desk's policy check is installed only while the server runs."""

from __future__ import annotations

import sqlite3

from support.api import _client, _orchestrator_db
from support.permissions import events_of, seed_session

from kraft import asks as asks_mod
from kraft import store


def test_a_restart_expires_every_ask_that_was_waiting(tmp_path, monkeypatch):
    with _client(tmp_path, monkeypatch) as client:
        seed_session(hook_point="escalation")
        with _orchestrator_db() as c, c:
            c.row_factory = sqlite3.Row
            ask_id = store.asks.create(
                c,
                "w1",
                session_id="s1",
                node_id="implementation",
                frame_id="ask-1",
                call_id="c1",
                tools=["Bash"],
                title="ls",
                text="{}",
                sha="s",
                why="w",
                ask_s=300.0,
            )
            # The turn is over, so only the start's own sweep can still end its ask.
            c.execute("UPDATE worker_sessions SET status = 'done' WHERE id = 's1'")
        assert client.get("/api/work-items/w1").status_code == 200

    with _client(tmp_path, monkeypatch, bd_workspace=False) as client:
        with _orchestrator_db() as c:
            row = c.execute(
                "SELECT state, decided_by FROM agent_asks WHERE id = ?", (ask_id,)
            ).fetchone()
        assert tuple(row) == ("expired", "restart")
        [decision] = events_of(client, "permission_decision")
        assert (decision["decision"], decision["decided_by"]) == ("deny", "restart")


def test_the_desks_policy_check_is_installed_while_the_server_runs_and_gone_after(client_factory):
    with client_factory():
        assert asks_mod._classify is not None
    assert asks_mod._classify is None and asks_mod._desks == {}
