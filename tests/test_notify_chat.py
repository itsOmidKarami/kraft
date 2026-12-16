"""The chat's two events on the webhook: opt-in, linked to the chat, and a window of their own."""

from __future__ import annotations

import itertools
from types import SimpleNamespace

import pytest
from support.notify import _notifier
from test_notify import _drain, _seed_item

from kraft import events, notify

ASK = ("agent_asking", {"ask_id": "a1", "session_id": "s1", "node_id": "build"})
REPLY = ("agent_replied", {"session_id": "s1", "status": "done", "thread": 1, "turn": 2})
STOP = ("work_item_needs_human", {"reason": "capped"})
GATE = ("gate_requested", {"gate": "spec_approval"})


async def _run(tmp_path, database, monkeypatch, stream, *, subscribed, gap=0.0):
    """Commit `stream` (item, (type, payload)) in order and return what the webhook got."""
    for wid in ("w1", "w2"):
        await _seed_item(database, wid)
    clock = itertools.count(1000.0, gap)
    monkeypatch.setattr(notify, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    sends: list = []
    n = _notifier(tmp_path, database, sends, events=subscribed)
    await n.start()
    for wid, (event_type, payload) in stream:
        await database.write(
            lambda c, wid=wid, t=event_type, p=payload: events.append(c, wid, t, p)
        )
    await _drain(database, n)
    await n.stop()
    return [body for _, body in sends]


async def test_the_default_subscription_sends_neither_chat_event(tmp_path, database, monkeypatch):
    """Asks and replies are opt-in for a webhook: a `notify.yaml` that names no `events` stays
    the two stops, and a browser's default is not the webhook's."""
    sends = await _run(
        tmp_path, database, monkeypatch, [("w1", ASK), ("w1", REPLY)], subscribed=None, gap=20.0
    )

    assert sends == []


@pytest.mark.parametrize("event", [ASK, REPLY], ids=["asking", "replied"])
async def test_a_subscribed_chat_event_links_to_the_chat_and_says_nothing_of_the_call(
    tmp_path, database, monkeypatch, event
):
    """The body keeps its shape: only `url` gains `?chat=1`. The tool and its arguments never ride
    in it, because the URL is a secret and the arguments may hold one."""
    sends = await _run(tmp_path, database, monkeypatch, [("w1", event)], subscribed=[event[0]])

    assert sends == [
        {
            "work_item_id": "w1",
            "title": "Ship the thing",
            "type": event[0],
            "gate": None,
            "url": "http://127.0.0.1:8765/work-items/w1?chat=1",
        }
    ]


async def test_a_stop_still_links_to_the_item(tmp_path, database, monkeypatch):
    sends = await _run(tmp_path, database, monkeypatch, [("w1", STOP)], subscribed=[STOP[0]])

    assert [b["url"] for b in sends] == ["http://127.0.0.1:8765/work-items/w1"]


@pytest.mark.parametrize(
    ("stream", "sent"),
    [
        ([("w1", STOP), ("w1", ASK)], ["work_item_needs_human", "agent_asking"]),
        ([("w1", ASK), ("w1", GATE)], ["agent_asking", "gate_requested"]),
        ([("w1", STOP), ("w1", GATE)], ["work_item_needs_human"]),
        ([("w1", ASK), ("w1", REPLY)], ["agent_asking"]),
        ([("w1", ASK), ("w2", ASK)], ["agent_asking", "agent_asking"]),
    ],
    ids=[
        "an-ask-after-a-stop-is-not-dropped",
        "a-stop-after-an-ask-is-not-dropped",
        "two-stops-still-share-one-window",
        "an-ask-and-its-reply-share-one-window",
        "another-item-has-its-own-window",
    ],
)
async def test_the_window_is_per_item_family_and_kind(
    tmp_path, database, monkeypatch, stream, sent
):
    sends = await _run(
        tmp_path,
        database,
        monkeypatch,
        stream,
        subscribed=["work_item_needs_human", "gate_requested", "agent_asking", "agent_replied"],
    )

    assert [b["type"] for b in sends] == sent
