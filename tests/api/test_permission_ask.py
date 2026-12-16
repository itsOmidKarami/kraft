"""The gate's `askable` answer: a call a person could allow, and nothing else.

The gate only classifies. For a call that is on no list but the person's turn's allowlist it
answers `askable` and writes no event and no row: an ask is recorded only when the driver's
own frame reaches a desk, so an agent that calls this route cannot raise one."""

from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from support.permissions import (
    PATH,
    ask,
    events_of,
    seed_message,
    seed_session,
    templates_dir,  # noqa: F401 -- the fixture
)

from kraft import asks as asks_mod
from kraft.acp import asks as driver_asks

_ALLOW_READ = {"allowed_tools": ["Read"]}


class _Link:
    """The local worker as the gate sees it: whether it holds the driver's control pipes."""

    def __init__(self, control: bool = True) -> None:
        self.control = control

    def has_control(self, ref: str) -> bool:
        return self.control


def _db(sql: str, *args) -> None:
    with closing(sqlite3.connect(Path(os.environ["KRAFT_RUN_DIR"]) / "orchestrator.db")) as c, c:
        c.execute(sql, args)


def _world(
    client,
    monkeypatch,
    *,
    enabled=True,
    hook_point="escalation",
    policy=_ALLOW_READ,
    acp=1,
    runner=None,
    status="pending",
    node="implementation",
    desk="ok",
    turn="person",
    agent="one_shot",
):
    """An escalation turn `s1` of `w1` that an ACP driver is running, as far as each limit
    of an ask goes; a keyword breaks that one limit. `turn`: who began it (`person`, `auto`);
    `agent`: `idle` makes it an open agent between turns, the launch's own row the only one."""
    seed_session(hook_point=hook_point, policy=policy)
    if turn != "none":
        seed_message(auto=turn == "auto")
    if agent == "idle":
        _db(
            "INSERT INTO open_agents (work_item_id, thread, job_ref, launch_session_id, "
            "launch_key, policy_hash, harness, created_at) "
            "VALUES ('w1', 1, 'j', 's1', '{}', 'h', 'fake', datetime('now'))"
        )
    _db(
        "UPDATE worker_sessions SET acp = ?, runner = ?, status = ?, node_id = ? WHERE id = 's1'",
        acp,
        runner,
        status,
        node,
    )
    monkeypatch.setattr(driver_asks, "ENABLED", enabled)
    if desk != "none":
        link = _Link(control=desk != "no_control")
        asks_mod.open_desk(client.app.state.db, link, "w1", "s2" if desk == "other_turn" else "s1")


@pytest.fixture(autouse=True)
def _no_desks():
    yield
    asks_mod.drop_all()


def _asked(client, tool="Bash", input=None, **extra):
    return ask(client, tool, input=input, **{"ask": True, **extra}).json()


def test_a_call_missing_from_the_allowlist_is_askable_and_writes_nothing(client, monkeypatch):
    _world(client, monkeypatch)
    body = _asked(client)
    assert body["behavior"] == "deny" and body["askable"] is True
    assert body["ask_s"] == driver_asks.ASK_S
    assert "Bash is not in" in body["message"]
    assert events_of(client, "permission_decision") == []
    assert events_of(client, "agent_asking") == []
    with closing(sqlite3.connect(Path(os.environ["KRAFT_RUN_DIR"]) / "orchestrator.db")) as c:
        assert c.execute("SELECT count(*) FROM agent_asks").fetchone()[0] == 0


def test_a_call_that_is_several_tools_is_askable_when_none_is_denied(client, monkeypatch):
    _world(client, monkeypatch)
    assert _asked(client, also=["Write"]).get("askable") is True


@pytest.mark.parametrize(
    ("world", "call"),
    [
        pytest.param({"enabled": False}, {}, id="asks-are-off"),
        pytest.param({}, {"ask": False}, id="the-caller-did-not-ask-to-ask"),
        pytest.param({"policy": {**_ALLOW_READ, "deny_tools": ["Bash"]}}, {}, id="denied-tool"),
        pytest.param(
            {"policy": {**_ALLOW_READ, "deny_tools": ["Write"]}},
            {"also": ["Write"]},
            id="denied-also",
        ),
        pytest.param(
            {"policy": {**_ALLOW_READ, "grants": ["git-push"]}},
            {"input": {"command": "git push origin kraft/t-w1"}},
            id="a-grant-allows-it",
        ),
        pytest.param({"policy": {}}, {}, id="no-allowlist-allows-it"),
        pytest.param({"node": "ghost"}, {}, id="unresolved-policy"),
        pytest.param({"acp": 0}, {}, id="not-an-acp-session"),
        pytest.param({"runner": "box"}, {}, id="a-remote-run"),
        pytest.param({"status": "done"}, {}, id="the-session-is-not-live"),
        pytest.param({"hook_point": PATH}, {}, id="a-chain-task-not-an-escalation"),
        pytest.param({"desk": "none"}, {}, id="no-desk"),
        pytest.param({"desk": "no_control"}, {}, id="no-control-pipes"),
        pytest.param({"desk": "other_turn"}, {}, id="the-desk-serves-another-turn"),
        pytest.param({"agent": "idle"}, {}, id="an-idle-open-agent-has-no-turn-to-ask-in"),
        pytest.param({"turn": "auto"}, {}, id="an-automatic-turn-is-nobodys-to-ask"),
        pytest.param({"turn": "none"}, {}, id="a-launch-no-message-began"),
        pytest.param({}, {"input": {}}, id="empty-arguments"),
        pytest.param({}, {"input": {"x": "y" * driver_asks.INPUT_MAX}}, id="arguments-too-big"),
        pytest.param({}, {"tool": "Bash(git *)"}, id="a-rule-not-a-tool-name"),
    ],
)
def test_anything_else_gets_the_policys_own_answer_and_its_event(client, monkeypatch, world, call):
    _world(client, monkeypatch, **world)
    body = _asked(client, **call)
    assert "askable" not in body
    assert body["behavior"] in ("deny", "allow")
    assert len(events_of(client, "permission_decision")) == 1  # decided, as ever


def test_the_server_ships_dark(client, monkeypatch):
    """The one switch is the driver's, and it is off: with it untouched, a driver that asks
    is answered as it was before asks existed."""
    assert driver_asks.ENABLED is False
    seed_session(hook_point="escalation", policy=_ALLOW_READ)
    seed_message()
    _db("UPDATE worker_sessions SET acp = 1 WHERE id = 's1'")
    asks_mod.open_desk(client.app.state.db, _Link(), "w1", "s1")
    body = _asked(client)
    assert body["behavior"] == "deny" and "askable" not in body
    assert len(events_of(client, "permission_decision")) == 1
