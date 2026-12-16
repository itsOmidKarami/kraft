"""`/ws/events` knows who is connected: an agent session's stream carries
only its own asks and role decisions, and keeps the session listening."""

from __future__ import annotations

import time

import pytest
from starlette.websockets import WebSocketDisconnect
from support.api import _orchestrator_db
from support.role_asks import AGENT, HOLDER, WORKER, at_gate, seat_agent

from kraft import role_asks
from kraft.identity import AgentIdentity

S2 = AgentIdentity("claude-code", "reviewer", "s2")
NAMELESS = {"X-Kraft-Agent": "harness=claude-code; session=s1"}


def _take(ask_id):
    with _orchestrator_db() as c, c:
        import sqlite3

        c.row_factory = sqlite3.Row
        role_asks.take_ask(c, ask_id)


def _frames_until(ws, ask_id):
    """Every frame up to and including the `agent_role_ask_taken` of `ask_id`."""
    frames = []
    while True:
        frame = ws.receive_json()
        frames.append(frame)
        if frame.get("type") == "agent_role_ask_taken" and frame["payload"]["ask_id"] == ask_id:
            return frames


@pytest.mark.parametrize(
    ("headers", "gets"),
    [
        pytest.param({}, "everything", id="no-identity-as-today"),
        pytest.param(AGENT, "only-its-asks", id="agent-sees-only-its-asks"),
        pytest.param({**AGENT, **WORKER}, "closed-1008", id="worker-with-identity-refused"),
    ],
)
def test_the_event_stream_by_caller(client, repo, headers, gets):
    ask_id = seat_agent(client, at_gate(client, repo))
    if gets == "closed-1008":
        with pytest.raises(WebSocketDisconnect) as closed:
            with client.websocket_connect("/api/ws/events?after_seq=0", headers=headers) as ws:
                ws.receive_json()
        assert closed.value.code == 1008
        return
    with client.websocket_connect("/api/ws/events?after_seq=0", headers=headers) as ws:
        _take(ask_id)
        types = [f["type"] for f in _frames_until(ws, ask_id)]
    if gets == "everything":
        assert "work_item_created" in types and "gate_requested" in types
    else:
        assert types == ["agent_role_ask_started", "agent_role_ask_taken"]


def test_replay_is_filtered(client, repo):
    """A watcher reconnecting from a seq gets no other item's events, nor
    another session's ask, only its own."""
    other = seat_agent(client, at_gate(client, repo), holder=S2, id="gr_2")
    mine = seat_agent(client, at_gate(client, repo, title="Mine"))
    _take(other)
    _take(mine)
    with client.websocket_connect("/api/ws/events?after_seq=0", headers=AGENT) as ws:
        frames = _frames_until(ws, mine)
    assert [(f["type"], f["payload"]["ask_id"]) for f in frames] == [
        ("agent_role_ask_started", mine),
        ("agent_role_ask_taken", mine),
    ]


def test_a_nameless_stream_gets_its_sessions_asks_and_listens(client, repo):
    other = seat_agent(client, at_gate(client, repo), holder=S2, id="gr_2")
    mine = seat_agent(client, at_gate(client, repo, title="Mine"))
    with _orchestrator_db() as c, c:
        c.execute(
            "INSERT INTO agent_role_requests (id, name, harness, session, kind, reason, status,"
            " created_at) VALUES ('rr_1', 'reviewer', 'claude-code', 's1', 'gate_review', 'r',"
            " 'approved', 'x')"
        )
    st = client.app.state
    st.listening = role_asks.Listening()
    with client.websocket_connect("/api/ws/events?after_seq=0", headers=NAMELESS) as ws:
        _take(other)
        _take(mine)
        frames = _frames_until(ws, mine)
        assert st.listening.last_heard(HOLDER) is not None
        assert st.listening.last_heard(AgentIdentity("claude-code", "reviewer")) is not None
    assert {f["payload"]["ask_id"] for f in frames} == {mine}


def test_a_role_decision_reaches_only_that_sessions_connections(client):
    ask = client.post(
        "/api/agents/role-requests",
        json={"name": "reviewer", "kind": "gate_review", "reason": "r", "gates": ["*"]},
        headers=AGENT,
    ).json()
    s2 = {"X-Kraft-Agent": "harness=claude-code; name=reviewer; session=s2"}
    with (
        client.websocket_connect("/api/ws/events", headers=AGENT) as mine,
        client.websocket_connect("/api/ws/events", headers=s2) as theirs,
    ):
        client.post(f"/api/agents/role-requests/{ask['request_id']}/reject", json={"note": "no"})
        frame = mine.receive_json()
        assert frame | {"created_at": None} == {
            "frame": "live",
            "type": "role_decided",
            "payload": {
                "request_id": ask["request_id"],
                "kind": "gate_review",
                "status": "rejected",
                "note": "no",
            },
            "created_at": None,
        }
        client.app.state.broadcaster.send_to(S2, {"frame": "live", "type": "marker"})
        assert theirs.receive_json()["type"] == "marker"


def test_an_open_watcher_is_listening_and_closing_ends_it(client):
    st = client.app.state
    clock = [1000.0]
    st.listening = role_asks.Listening(clock=lambda: clock[0])
    with client.websocket_connect("/api/ws/events", headers=AGENT):
        clock[0] += 10_000
        assert st.listening.last_heard(HOLDER) == clock[0]
    clock[0] += role_asks.LISTEN_S
    # The server's handler closes the stream after the client has gone.
    for _ in range(200):
        if st.listening.last_heard(HOLDER) is None:
            break
        time.sleep(0.01)
    assert st.listening.last_heard(HOLDER) is None


def test_a_stream_whose_accept_fails_never_listens(client, monkeypatch):
    from starlette.websockets import WebSocket

    st = client.app.state
    st.listening = role_asks.Listening()

    async def refuse(self, *a, **kw):
        raise RuntimeError("the client went away during the handshake")

    monkeypatch.setattr(WebSocket, "accept", refuse)
    with pytest.raises(RuntimeError, match="during the handshake"):
        with client.websocket_connect("/api/ws/events", headers=AGENT) as ws:
            ws.receive_json()
    assert st.listening.last_heard(HOLDER) is None
    assert all(c.who is None for c in st.broadcaster._clients)
