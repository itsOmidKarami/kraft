"""Helpers from `tests/test_analytics.py`, shared with the
test files that import them."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from kraft import db
from kraft.usage import Usage

NOW = datetime(2026, 9, 4, 12, 0, tzinfo=UTC)


def _at(days: float) -> str:
    return (NOW - timedelta(days=days)).isoformat()


CHAIN = {
    "template_id": "default",
    "nodes": [
        {
            "id": "verify",
            "tasks": ["on.test.run"],
            "gate_after": None,
            "fix_loop": "verify_fix_loop",
        },
        {
            "id": "human_review",
            "tasks": ["on.human_review.requested"],
            "gate_after": "human_review_approval",
        },
        {"id": "merge", "tasks": ["on.merge"], "gate_after": None},
    ],
}


def _item(conn, wid, *, repo="/a", template="default", status="active", created):
    conn.execute(
        "INSERT INTO work_items (id, title, repo, chain_template, chain_definition, "
        "status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (wid, wid, repo, template, json.dumps(CHAIN), status, created, created),
    )


def _session(conn, sid, wid, node, *, round=0, status="done", u: Usage | None = None, wall_ms=1000):
    conn.execute(
        "INSERT INTO worker_sessions (id, work_item_id, node_id, hook_point, log_path, "
        "result_path, status, attempt, created_at, round, tokens_in, tokens_out, cost_usd, "
        "wall_ms, tokens_cache_write, tokens_cache_read) "
        "VALUES (?, ?, ?, ?, 'l', 'r', ?, 1, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            sid,
            wid,
            node,
            f"on.{node}",
            status,
            _at(1),
            round,
            u.tokens_in if u else None,
            u.tokens_out if u else None,
            u.cost_usd if u else None,
            wall_ms,
            u.tokens_cache_write if u else None,
            u.tokens_cache_read if u else None,
        ),
    )


def _event(conn, wid, type_, payload, at):
    conn.execute(
        "INSERT INTO events (work_item_id, type, payload, created_at) VALUES (?, ?, ?, ?)",
        (wid, type_, json.dumps(payload), at),
    )


def _fixture(path):
    conn = db._connect(path)
    db.migrate(conn)
    # in range
    _item(conn, "w1", repo="/a", status="completed", created=_at(2))
    conn.execute("UPDATE work_items SET updated_at = ? WHERE id = 'w1'", (_at(1),))
    _session(conn, "s1", "w1", "verify", u=Usage(1000, 100, 0.5), wall_ms=60_000)
    _session(
        conn,
        "s2",
        "w1",
        "verify",
        round=1,
        status="capped_out",
        u=Usage(500, 50, 0.25),
        wall_ms=30_000,
    )
    _session(conn, "s3", "w1", "merge", u=Usage(10, 1, 0.01), wall_ms=1_000)
    _event(conn, "w1", "gate_requested", {"gate": "human_review_approval"}, _at(2))
    _event(conn, "w1", "gate_approved", {"gate": "human_review_approval"}, _at(1.5))
    _event(conn, "w1", "node_completed", {"node_id": "merge"}, _at(1.4))
    _event(conn, "w1", "work_item_completed", {}, _at(1.4))
    _event(conn, "w1", "gate_rejected", {"gate": "plan_approval"}, _at(1.9))
    _event(
        conn,
        "w1",
        "work_item_needs_human",
        {"node_id": "verify", "reason": "needs_context: which repo?"},
        _at(1.8),
    )
    _event(
        conn,
        "w1",
        "work_item_needs_human",
        {
            "node_id": "verify",
            "reason": "verify_fix_loop exhausted after 2 fix cycle(s)",
            "capped": {"cycles": 2, "attempts": 3},
        },
        _at(1.7),
    )

    _item(conn, "w2", repo="/b", template="quick-task", status="needs_human", created=_at(3))
    _session(conn, "s4", "w2", "verify", u=Usage(200, 20, 0.1), wall_ms=10_000)

    # out of the 7d range
    _item(conn, "w3", repo="/a", status="completed", created=_at(40))
    _session(conn, "s5", "w3", "merge", u=Usage(9999, 9999, 99.0), wall_ms=999_000)
    _event(conn, "w3", "node_completed", {"node_id": "merge"}, _at(40))

    # in the previous 8-week window (for completed_prev), out of every other range
    _item(conn, "w4", repo="/a", status="completed", created=_at(70))
    conn.commit()
    return conn


@pytest.fixture(name="conn")
def fixture_conn(tmp_path):
    c = _fixture(tmp_path / "orchestrator.db")
    yield c
    c.close()
