"""A gate's page waits while an agent has the gate, and goes out when the
agent hands it back (`Notifier.hold`, `role_asks.holds_page`)."""

from __future__ import annotations

import itertools
from types import SimpleNamespace

import pytest
from support.notify import _drain, _notifier, _seed_item

from kraft import config, events, notify

DEFAULT = None


def _gate_requested(c):
    return events.append(c, "w1", "gate_requested", {"gate": "plan_approval"})


@pytest.mark.parametrize(
    ("events_cfg", "hold", "sent"),
    [
        pytest.param(DEFAULT, True, [], id="held-while-an-agent-has-it"),
        pytest.param(DEFAULT, False, ["gate_requested"], id="no-agent-sends"),
        pytest.param(
            ["gate_requested"], True, ["gate_requested"], id="custom-list-without-hand-back-sends"
        ),
        pytest.param(DEFAULT, None, ["gate_requested"], id="no-hook-as-today"),
    ],
)
async def test_a_gate_request_is_held_only_while_an_agent_has_it(
    tmp_path, database, events_cfg, hold, sent
):
    await _seed_item(database)
    sends: list = []
    n = _notifier(tmp_path, database, sends, events=events_cfg)
    if hold is not None:
        # As `holds_page`, which never holds once the hand-back isn't subscribed.
        n.hold = lambda ev: (
            hold
            and ev["type"] == "gate_requested"
            and "agent_role_ask_handed_to_person" in n.config["events"]
        )
    await n.start()
    seq = await database.write(_gate_requested)
    await _drain(database, n)
    assert [b["type"] for _, b in sends] == sent
    if not sent:
        assert list(n.held) == [seq]
        await database.write(
            lambda c: events.append(
                c,
                "w1",
                "agent_role_ask_handed_to_person",
                {"ask_id": "ask_1", "reason": "declined", "gate": "plan_approval"},
            )
        )
        await _drain(database, n)
        assert [(b["type"], b["gate"]) for _, b in sends] == [
            ("agent_role_ask_handed_to_person", "plan_approval")
        ]
    await n.stop()


@pytest.mark.parametrize(
    "then",
    ["work_item_needs_human", "agent_role_ask_handed_to_person"],
    ids=["needs-human-after-held", "hand-back-after-held"],
)
async def test_a_held_page_takes_no_coalescing_window(tmp_path, database, monkeypatch, then):
    await _seed_item(database)
    clock = itertools.count(1000.0, 1.0)
    monkeypatch.setattr(notify, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    sends: list = []
    n = _notifier(tmp_path, database, sends)
    n.hold = lambda ev: ev["type"] == "gate_requested"
    await n.start()
    await database.write(_gate_requested)
    await database.write(
        lambda c: events.append(c, "w1", then, {"ask_id": "ask_1", "gate": "plan_approval"})
    )
    await _drain(database, n)
    await n.stop()
    assert [(b["type"], b["gate"]) for _, b in sends] == [(then, "plan_approval")]


@pytest.mark.parametrize("still_on", [True, False], ids=["sent", "turned-off-meanwhile"])
async def test_a_released_page_is_sent(tmp_path, database, still_on):
    await _seed_item(database)
    sends: list = []
    n = _notifier(tmp_path, database, sends)
    n.hold = lambda ev: True
    await n.start()
    seq = await database.write(_gate_requested)
    await _drain(database, n)
    n._config["enabled"] = still_on
    n.release(seq)
    await _drain(database, n)
    await n.stop()
    assert ([b["type"] for _, b in sends], n.held) == (["gate_requested"] * still_on, {})


def test_the_default_subscriptions_include_the_hand_back():
    assert "agent_role_ask_handed_to_person" in config.Notify().events
