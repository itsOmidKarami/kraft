"""Shared set-up for the tests of asking the person: an `ask` frame as a driver sends it, the
rows and decisions it leaves, and the desk's policy check."""

from __future__ import annotations

import pytest

from kraft import asks as asks_mod
from kraft import escalate, events
from kraft.acp import asks as driver


def ask_frame(call="c1", raw=None, **over) -> dict:
    """The `ask` frame of a driver for `raw` (default `{"command": "ls"}`), as it frames it."""
    text = driver.canonical(raw or {"command": "ls"})
    return {
        "t": "ask",
        "id": "ask-1",
        "call": call,
        "tool": "Bash",
        "names": ["Bash"],
        "title": "ls",
        "input": text,
        "sha": driver.digest(text),
        "why": "Bash is not in verify's allowed_tools",
        "ask_s": 300.0,
        **over,
    }


@pytest.fixture
def asks_desk(monkeypatch):
    """Asking switched on, and the desk's policy check installed so that it leaves every call to
    a person."""

    async def classify(*_):
        return True

    monkeypatch.setattr(driver, "ENABLED", True)
    asks_mod.install(classify)
    yield
    asks_mod.install(None)
    asks_mod.drop_all()


def asked(database) -> list[dict]:
    """Every row of `agent_asks`, oldest first."""
    return [dict(r) for r in database.read(lambda c: c.execute("SELECT * FROM agent_asks"))]


def decisions(database, wid="w1") -> list[dict]:
    """The payloads of the item's `permission_decision` events."""
    return [
        e["payload"]
        for e in database.read(lambda c: events.read_after(c, 0, wid))
        if e["type"] == "permission_decision"
    ]


def person_turn(database, sid="s1", wid="w1", *, auto=False):
    """The `escalation_message` that says turn `sid` began, from a person (`auto=False`) or from
    Kraft's own automatic escalation. A desk asks for the first kind only."""
    payload = escalate.message_payload(sid, "go", auto, 1, 1, None)
    return database.write(
        lambda c: events.append(c, wid, "escalation_message", payload, node_id="verify")
    )
