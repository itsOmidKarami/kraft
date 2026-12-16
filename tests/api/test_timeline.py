"""`GET /api/work-items/{wid}/timeline`: the shape, the 404, the cache and the size."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from support.api_board_stop import _paused_item, _run

from kraft import events, store, timeline
from kraft.api import app
from kraft.api.routes import timeline as route
from kraft.api.schemas import Timeline


def _item(client, repo):
    wid = _paused_item(client, repo)
    _run(lambda c: store.load_chain(c, wid, "implement"))
    return wid


def test_the_timeline_answers_frames_visits_quiet_and_ticks_in_the_documented_shape(client, repo):
    wid = _item(client, repo)
    body = client.get(f"/api/work-items/{wid}/timeline").json()
    Timeline.model_validate(body)
    assert set(body) >= {"last_seq", "events_total", "visits", "quiet", "ticks", "frames"}
    assert "clock_sensitive" not in body  # the server's own flag, not part of the answer
    assert body["frames"][0]["status"] == "paused"
    assert {"seq", "type"} <= set(body["frames"][0])
    assert body["events_total"] >= len(body["frames"])
    operation = app.openapi()["paths"]["/api/work-items/{wid}/timeline"]["get"]
    assert operation["responses"]["200"]["content"]["application/json"]["schema"]["$ref"].endswith(
        "/Timeline"
    )


def test_the_timeline_of_an_unknown_item_is_a_404(client):
    assert client.get("/api/work-items/nope/timeline").status_code == 404


def test_an_unchanged_item_is_answered_from_the_cache_and_an_event_ends_it(
    client, repo, monkeypatch
):
    """Keyed by the item's last `seq`, on this app: with the key cut to a constant the
    second assertion fails."""
    wid = _item(client, repo)
    built = []
    real = timeline.build
    monkeypatch.setattr(route.timeline, "build", lambda *a, **k: built.append(1) or real(*a, **k))
    first = client.get(f"/api/work-items/{wid}/timeline").json()
    assert client.get(f"/api/work-items/{wid}/timeline").json() == first
    assert len(built) == 1
    _run(lambda c: events.append(c, wid, "node_started", {"node_id": "implement"}))
    changed = client.get(f"/api/work-items/{wid}/timeline").json()
    assert len(built) == 2
    assert changed["last_seq"] > first["last_seq"]


@pytest.mark.parametrize("sensitive", [True, False], ids=["launch-window-open", "settled"])
def test_only_an_answer_that_cannot_change_with_the_clock_is_cached(
    client, repo, monkeypatch, sensitive
):
    """`build` says an answer still inside the 60 s launch window is clock sensitive: the
    route builds it again each time and stores nothing. Once the window has passed it is
    settled and cached (Task 4 pins when `build` says which)."""
    wid = _item(client, repo)
    built = []
    real = timeline.build

    def build(*a, **k):
        built.append(1)
        return {**real(*a, **k), "clock_sensitive": sensitive}

    monkeypatch.setattr(route.timeline, "build", build)
    for _ in range(2):
        assert client.get(f"/api/work-items/{wid}/timeline").status_code == 200
    assert len(built) == (2 if sensitive else 1)
    assert (wid in client.app.state.timeline_cache) is (not sensitive)


def test_700_events_of_a_busy_item_fit_in_a_megabyte():
    """The size budget. 120 sessions, so a frame that repeated the session list would
    be about three times over it."""
    t0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
    evs, seq = [], 0

    def add(type_, payload):
        nonlocal seq
        seq += 1
        evs.append(
            {
                "seq": seq,
                "type": type_,
                "payload": payload,
                "created_at": (t0 + timedelta(seconds=seq)).isoformat(),
            }
        )

    add("work_item_created", {"title": "t", "repo": "r", "status": "paused"})
    add("work_item_resumed", {})
    for n in range(120):
        node = ("plan", "build", "review")[n % 3]
        add("node_started", {"node_id": node})
        add(
            "worker_session_created",
            {
                "session_id": f"s{n}",
                "node_id": node,
                "hook_point": f"{node}.main.t",
                "round": n,
                "attempt": 1,
                "thread": 1,
            },
        )
        add("worker_session_started", {"session_id": f"s{n}", "pid": 1})
        add("worker_session_exited", {"session_id": f"s{n}", "status": "done", "wall_ms": 1})
        add("plan_progress", {"node_id": node, "task": 1, "total": 9, "title": "t"})
    while seq < 700:
        add("steer_context_set", {})
    chain = {"nodes": [{"id": "plan"}, {"id": "build"}, {"id": "review"}]}
    body = timeline.build(evs, chain=chain, now=t0 + timedelta(days=1))
    assert len(json.dumps(body)) < 1_000_000
