"""The migration that added `agent_asks`: what an ACP agent asked a person about."""

import sqlite3

import pytest
from support.db_migrations import _build_old_db

from kraft import db


def _ask(conn, *, call="c1", session="s1", state="pending"):
    conn.execute(
        "INSERT INTO agent_asks (id, work_item_id, session_id, frame_id, call_id, tools, title, "
        "input, input_sha, why, state, created_at, expires_at) "
        "VALUES (?, 'w1', ?, 'ask-1', ?, '[]', 't', '{}', 'sha', 'why', ?, 'now', 'later')",
        (f"{session}-{call}-{state}", session, call, state),
    )


def test_migrate_v67_to_v68_adds_agent_asks_with_one_row_per_call_and_a_closed_state_set(tmp_path):
    conn = db._connect(tmp_path / "orchestrator.db")
    _build_old_db(conn, 67)
    conn.execute(
        "INSERT INTO work_items (id, title, repo, chain_template, chain_definition, "
        "status, created_at, updated_at) VALUES ('w1','t','/r','default','{}',"
        "'active','now','now')"
    )
    conn.commit()
    assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'agent_asks'").fetchone()

    db.migrate(conn)

    assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
    _ask(conn)
    with pytest.raises(sqlite3.IntegrityError):  # the same call of the same turn, asked twice
        conn.execute(
            "INSERT INTO agent_asks (id, work_item_id, session_id, frame_id, call_id, tools, "
            "title, input, input_sha, why, state, created_at, expires_at) "
            "VALUES ('other', 'w1', 's1', 'ask-2', 'c1', '[]', 't', '{}', 'sha', 'w', 'pending', "
            "'now', 'later')"
        )
    with pytest.raises(sqlite3.IntegrityError):  # not one of the four states
        _ask(conn, call="c2", state="maybe")
    _ask(conn, call="c1", session="s2")  # a later turn reuses the agent's call id
