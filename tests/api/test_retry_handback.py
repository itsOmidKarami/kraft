"""A plain retry after a takeover at a gate starts at the hand-back path
(`POST /work-items/{id}/retry`). The route hands the target to `executor.retry`;
tests/api/test_retry_paths.py has the rest of the route."""

from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from support.retry import _stopped_at, _wait_for

from kraft import answers


def _happened(wid, *evts):
    """Append events as they were written, in order: `(type, payload)` pairs."""
    from kraft import events

    db = Path(os.environ["KRAFT_RUN_DIR"]) / "orchestrator.db"
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.row_factory = sqlite3.Row
        for type_, payload in evts:
            events.append(conn, wid, type_, payload)


_TAKEOVER_MOVED = (
    "takeover_ended",
    {"outcome": "moved", "handback": "verification.review", "handback_node": "verification"},
)
_GATE_REWIND = (
    "rewind_requested",
    {"review_id": "r1", "target": "implementation", "note": "from the review"},
)
_WALK_ENTERS_VERIFICATION = ("node_started", {"node_id": "verification"})
HANDBACK = answers.TAKEOVER_HANDBACK_STEER


@pytest.mark.parametrize(
    ("evts", "body", "path", "steer"),
    [
        pytest.param([_TAKEOVER_MOVED], {}, "verification.review", HANDBACK, id="handback-only"),
        pytest.param(
            [_TAKEOVER_MOVED],
            {"steer": "mine"},
            "verification.review",
            "mine",
            id="explicit-steer-kept",
        ),
        pytest.param(
            [_GATE_REWIND, _TAKEOVER_MOVED],
            {},
            "verification.review",
            HANDBACK,
            id="newer-than-a-rewind",
        ),
        pytest.param(
            [_TAKEOVER_MOVED, _GATE_REWIND],
            {},
            "implementation",
            "from the review",
            id="rewind-newer",
        ),
        pytest.param(
            [_TAKEOVER_MOVED, _WALK_ENTERS_VERIFICATION], {}, "verification", None, id="spent"
        ),
        pytest.param(
            [_TAKEOVER_MOVED, ("node_started", {"node_id": "implementation"})],
            {},
            "verification",
            None,
            id="another-node-started-and-stopped-spends-it",
        ),
        pytest.param(
            [_TAKEOVER_MOVED],
            {"path": "verification"},
            "verification",
            None,
            id="an-explicit-path-wins",
        ),
    ],
)
def test_a_plain_retry_after_a_takeover_takes_the_handback_path(
    client, repo, retried, evts, body, path, steer
):
    wid = _stopped_at(client, repo, "verification")
    _happened(wid, *evts)

    r = client.post(f"/api/work-items/{wid}/retry", json=body)

    assert r.status_code == 200, r.text
    _wait_for(lambda: "target" in retried)
    assert retried["target"].path == path
    assert retried["steer"] == steer


@pytest.mark.parametrize(
    ("steer", "status"),
    [
        pytest.param(HANDBACK, 200, id="the-hand-back-steer"),
        pytest.param("anything else", 409, id="another-steer-is-still-refused"),
    ],
)
def test_the_clis_hand_back_retry_needs_no_agent_downstream_to_take_its_steer(
    client, repo, retried, steer, status
):
    """The hand-back may start where nothing after it is an agent (a gate that ends the chain):
    Kraft's own steer there is dropped quietly, as the plain retry's default is, not a 409."""
    wid = _stopped_at(client, repo, "post_merge_ci")
    _happened(
        wid,
        (
            "takeover_ended",
            {"outcome": "moved", "handback": "post_merge_ci", "handback_node": "post_merge_ci"},
        ),
    )

    r = client.post(f"/api/work-items/{wid}/retry", json={"path": "post_merge_ci", "steer": steer})

    assert r.status_code == status, r.text
    if status == 200:
        _wait_for(lambda: "target" in retried)
        assert retried["steer"] == HANDBACK


def test_a_plain_retry_after_a_takeover_does_not_go_back_to_a_spent_rewind(client, repo, retried):
    """The gate's own rewind to the node the hand-back re-enters is spent by that node
    starting, so the retry after the hand-back's doesn't redo the person's work there."""
    wid = _stopped_at(client, repo, "verification")
    _happened(
        wid,
        ("rewind_requested", {"review_id": "r1", "target": "verification", "note": "n"}),
        _TAKEOVER_MOVED,
        _WALK_ENTERS_VERIFICATION,
    )

    assert client.post(f"/api/work-items/{wid}/retry", json={}).status_code == 200

    _wait_for(lambda: "target" in retried)
    assert retried["target"].path == "verification"
    assert retried["steer"] is None
