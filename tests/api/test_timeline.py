"""`GET /api/work-items/{wid}/timeline`: the shape, the 404, the cache and the size."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta

import pytest
from support.api import _orchestrator_db
from support.api_board_stop import _paused_item, _run
from support.harness import v1_chain, v1_node, v1_task

from kraft import events, store, timeline, timeline_chain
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
    monkeypatch.setattr(timeline, "build", lambda *a, **k: built.append(1) or real(*a, **k))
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

    monkeypatch.setattr(timeline, "build", build)
    for _ in range(2):
        assert client.get(f"/api/work-items/{wid}/timeline").status_code == 200
    assert len(built) == (2 if sensitive else 1)
    assert (wid in client.app.state.timeline_cache) is (not sensitive)


def test_700_events_of_a_busy_item_fit_in_a_megabyte():
    """The size budget. 120 sessions, so a frame that repeated the session list would
    be about three times over it. The chain (30 nodes, changed three times) and nine slice
    children with 70 status-changing events each ride along: measured at about 776 KB, and a
    frame that repeated the chain or every child goes past the megabyte."""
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

    def big_chain(n: int) -> dict:
        """`n` nodes of about a kilobyte each: a real item's `chain_definition` runs 25-38 KB."""
        title = "a task title that is a sentence long " * 2
        tasks = [{"id": f"t{j}", "title": title} for j in range(9)]
        return {"nodes": [{"id": f"node{i}", "kind": "agent", "tasks": tasks} for i in range(n)]}

    big = big_chain(30)
    assert 25_000 < len(json.dumps(big)) < 38_000  # the size the budget is about
    history = timeline_chain.History(  # three changes (seq 100, 300, 500): four spans of 25-38 KB
        [
            timeline_chain.Span(0, big),
            timeline_chain.Span(100, big_chain(31)),
            timeline_chain.Span(300, big_chain(29)),
            timeline_chain.Span(500, big),
        ],
        [],
    )
    add("slices_forked", {"generation": 1, "children": [f"c{c}" for c in range(1, 10)]})
    cycle = [
        ("work_item_resumed", {}),
        ("node_started", {"node_id": "build"}),
        ("work_item_needs_human", {"node_id": "build", "reason": "r", "kind": "failed"}),
        ("work_item_resumed", {}),
    ]  # every event changes the child's status or node

    def child(c: int) -> timeline.Child:
        rows = []
        for n in range(70):
            if n == 0:
                type_, payload = (
                    "work_item_created",
                    {"title": "s", "repo": "r", "status": "paused"},
                )
            else:
                type_, payload = cycle[(n - 1) % 4]
            s = 10_000 * c + n
            stamp = (t0 + timedelta(seconds=s)).isoformat()
            rows.append({"seq": s, "type": type_, "payload": payload, "created_at": stamp})
        return timeline.Child(f"c{c}", c, f"slice {c}", rows)

    body = timeline.build(
        evs,
        chain=big,
        now=t0 + timedelta(days=2),
        history=history,
        children=[child(c) for c in range(1, 10)],
    )
    assert len(json.dumps(body)) < 1_000_000
    assert sum("chain" in f for f in body["frames"]) <= 4  # the chain rides only where it changed


def test_the_cache_is_bounded_by_the_events_it_holds_and_not_only_by_how_many_items(
    client, repo, monkeypatch
):
    """A body grows with its item's events, so 64 big ones would be several hundred megabytes.
    The oldest answers are dropped to stay inside the budget, and one that is over it alone is
    answered and not kept."""
    a, b = _item(client, repo), _paused_item(client, repo, wid="w2")
    sizes = [client.get(f"/api/work-items/{w}/timeline").json()["events_total"] for w in (a, b)]
    cache = client.app.state.timeline_cache
    cache.clear()
    monkeypatch.setattr(route, "_CACHE_EVENTS", sum(sizes) - 1)  # room for one of them, not both
    client.get(f"/api/work-items/{a}/timeline")
    client.get(f"/api/work-items/{b}/timeline")
    assert list(cache) == [b]  # `a` was the oldest
    cache.clear()
    monkeypatch.setattr(route, "_CACHE_EVENTS", sizes[1])  # `b` fits, `a` does not
    client.get(f"/api/work-items/{b}/timeline")
    assert client.get(f"/api/work-items/{a}/timeline").status_code == 200
    assert list(cache) == [b]  # `a` is answered and not kept, and `b` is not dropped for it


def test_the_payloads_are_decoded_and_folded_off_the_event_loop(client, repo, monkeypatch):
    """`events.decode` JSON-decodes every payload of the item: on a big item that is the
    request's longest stretch, and on the loop it would stall every other request. (The
    connection stays on the loop's thread: sqlite refuses another.)"""
    wid = _item(client, repo)
    on_loop = []

    def running_loop() -> bool:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return False
        return True

    real = events.decode
    monkeypatch.setattr(events, "decode", lambda rows: on_loop.append(running_loop()) or real(rows))
    assert client.get(f"/api/work-items/{wid}/timeline").status_code == 200
    assert on_loop == [False]


@pytest.mark.parametrize(
    "chained", [False, True], ids=["legacy-row-with-no-chain", "row-with-a-chain"]
)
def test_an_item_whose_chain_was_spliced_reports_the_chain_it_cannot_show(client, repo, chained):
    """The three writes a splice left in an old log. None recorded the chain it replaced, so the
    span before it is a gap. Every real spliced item is a legacy row with no stored chain."""
    chain = v1_chain([v1_node("implement", tasks=[v1_task("t")])], repo=str(repo)).to_json()
    wid = _paused_item(client, repo, materialized_chain=chain if chained else None)
    for type_ in ("chain_spliced", "loop_counters_reset", "task_recovery_started"):
        # types no vocabulary holds any more: `events.append` refuses them, an old log has them
        _run(
            lambda c, t=type_: c.execute(
                "INSERT INTO events (work_item_id, type, payload, created_at) "
                "VALUES (?, ?, '{}', ?)",
                (wid, t, datetime.now(UTC).isoformat()),
            )
        )
    body = client.get(f"/api/work-items/{wid}/timeline").json()
    Timeline.model_validate(body)
    assert [g["kind"] for g in body["gaps"]] == ["chain_not_recorded"]
    # the splice is a chain change; the other two are not
    assert [c["kind"] for c in body["changes"]] == ["unrecorded"]


def _child_of(client, repo, parent, wid="w3"):
    kid = _paused_item(client, repo, wid=wid)
    with _orchestrator_db() as conn, conn:
        conn.execute(
            "UPDATE work_items SET parent_id = ?, slice_generation = 1, slice_key = 1 WHERE id = ?",
            (parent, kid),
        )
    return kid


def test_a_parent_is_answered_from_the_cache_until_a_child_writes(client, repo, monkeypatch):
    """The key is the newest `seq` of the parent and its children, and the body's `last_seq` is
    the same quantity: cut the key to the parent's own events and the second assertion fails;
    leave `last_seq` the parent's own and the first one does."""
    parent = _item(client, repo)
    kid = _child_of(client, repo, parent)
    built = []
    real = timeline.build
    monkeypatch.setattr(timeline, "build", lambda *a, **k: built.append(1) or real(*a, **k))
    first = client.get(f"/api/work-items/{parent}/timeline").json()
    assert client.get(f"/api/work-items/{parent}/timeline").json() == first
    assert len(built) == 1
    progress = {"node_id": "implement", "task": 1, "total": 1, "title": "t"}
    _run(lambda c: events.append(c, kid, "plan_progress", progress))
    after = client.get(f"/api/work-items/{parent}/timeline").json()
    assert len(built) == 2
    assert after["last_seq"] > first["last_seq"]
    assert after["children_events_total"] == first["children_events_total"] + 1
    Timeline.model_validate(after)


def test_a_cached_answer_counts_the_childrens_events_against_the_budget(client, repo, monkeypatch):
    """Both guards count the children: the check before the answer is kept (an answer too big for
    the whole budget is not kept, and drops no other answer for it) and the sum that drops the
    oldest answers (one that fits alone drops the others that leave no room for it)."""
    parent = _item(client, repo)
    _child_of(client, repo, parent)
    other = _paused_item(client, repo, wid="w2")
    body = client.get(f"/api/work-items/{parent}/timeline").json()
    held = client.get(f"/api/work-items/{other}/timeline").json()["events_total"]
    whole = body["events_total"] + body["children_events_total"]
    cache = client.app.state.timeline_cache

    cache.clear()
    monkeypatch.setattr(route, "_CACHE_EVENTS", body["events_total"])  # the parent alone would fit
    client.get(f"/api/work-items/{parent}/timeline")
    assert list(cache) == []  # with its child's events it does not

    cache.clear()
    monkeypatch.setattr(route, "_CACHE_EVENTS", whole - 1)  # holds `other`, not the whole family
    client.get(f"/api/work-items/{other}/timeline")
    client.get(f"/api/work-items/{parent}/timeline")
    assert list(cache) == [other]  # too big to keep, and `other` is not dropped for it

    cache.clear()
    monkeypatch.setattr(route, "_CACHE_EVENTS", body["events_total"] + held)  # the family fits
    client.get(f"/api/work-items/{other}/timeline")  # alone: it leaves the family no room
    client.get(f"/api/work-items/{parent}/timeline")
    assert list(cache) == [parent]
