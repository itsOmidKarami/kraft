"""The page an agent's role request sends: subscribed like an event, one a minute."""

from __future__ import annotations

import pytest
from support.notify import _notifier, _settle


@pytest.mark.parametrize(
    ("events", "enabled", "kraft_default", "sent"),
    [
        (["agent_role_requested"], True, True, 1),
        (["gate_requested"], True, True, 0),
        (["agent_role_requested"], False, True, 0),
        (["agent_role_requested"], True, False, 1),
    ],
    ids=["subscribed", "not-subscribed", "disabled", "kraft-default-off-still-sends"],
)
async def test_a_role_request_notice_follows_the_events_list(
    tmp_path, database, events, enabled, kraft_default, sent
):
    sends: list = []
    n = _notifier(tmp_path, database, sends, events=events)
    n._config["enabled"] = enabled
    n._config["kraft_default"] = kraft_default
    n.send_notice("agent_role_requested", "t", path="/settings/agents")
    await _settle(n)
    assert len(sends) == sent
    if sent:
        assert sends[0][1] == {
            "work_item_id": None,
            "title": "Kraft",
            "type": "agent_role_requested",
            "gate": None,
            "url": "http://127.0.0.1:8765/settings/agents",
            "text": "t",
        }


async def test_role_request_notices_within_a_minute_share_one_page(tmp_path, database):
    sends: list = []
    n = _notifier(tmp_path, database, sends)
    clock = iter([0.0, 59.0, 61.0])
    n._clock = lambda: next(clock)
    scheduled = [n.send_notice("agent_role_requested", "t") for _ in range(3)]
    await _settle(n)
    assert scheduled == [True, False, True]
    assert len(sends) == 2


async def test_an_unsubscribed_notice_starts_no_window(tmp_path, database):
    sends: list = []
    n = _notifier(tmp_path, database, sends, events=["gate_requested"])
    n._clock = lambda: 0.0
    assert n.send_notice("agent_role_requested", "t") is False
    n._config["events"] = ["agent_role_requested"]
    assert n.send_notice("agent_role_requested", "t") is True
    await _settle(n)
    assert len(sends) == 1
