"""Kraft's driver for a Claude kept open (`kraft.acp.claude_driver`): its frames, each turn's log,
and its policing of what the agent writes. The agent is the stand-in stream agent, shaped as
claude 2.1.328 was measured; nothing here runs the real CLI (`test_claude_stream_e2e.py` does)."""

from __future__ import annotations

import json
import os
import signal
import time

import pytest
from support.claude_stream import DriverRig, lines

from kraft.acp import claude_driver as cd
from kraft.acp.spec import LaunchSpec

ASSISTANT = {"type": "assistant", "message": {"content": [{"type": "text", "text": "hi"}]}}
RESULT = {"type": "result", "subtype": "success", "is_error": False}
#: What the agent was measured writing after a `result`, and what the docs add.
TRAILERS = [
    {"type": "system", "subtype": "ui_status", "x": 1},
    {"type": "command_lifecycle", "x": 1},
    {"type": "system", "subtype": "command_lifecycle", "x": 1},
    {"type": "system", "subtype": "post_turn_summary", "x": 1},
    {"type": "system", "subtype": "task_summary", "x": 1},
    {"type": "rate_limit_event", "x": 1},
    {"type": "keep_alive"},
]


# -- the policing table, line by line (in process: the verdicts, not the plumbing) ---------


class Tap:
    """A control channel that notes what the driver sends, and what its log held when it did."""

    def __init__(self, log) -> None:
        self.log, self.frames, self.dead = log, [], False

    def emit(self, frame: dict) -> None:
        self.frames.append((frame, self.log.read_text() if self.log.exists() else ""))


def make_driver(tmp_path, state: str, *, echoed: bool = False) -> cd.Driver:
    log = tmp_path / "turn.log"
    spec = LaunchSpec(
        protocol="claude-stream-json",
        agent_argv=["x"],
        cwd=str(tmp_path),
        prompt="",
        context="",
        result_path=str(tmp_path / "result.json"),
    )
    d = cd.Driver(spec, Tap(log))
    d.state, d._uuid, d._echoed, d.turn = state, "u1", echoed, 1
    d.sent = 0 if state == "before" else 1
    d._log_fd = os.open(log, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    return d


def feed(d: cd.Driver, obj) -> None:
    d.on_line(obj if isinstance(obj, bytes) else json.dumps(obj).encode())


def logged(tmp_path) -> list[dict]:
    path = tmp_path / "turn.log"
    return lines(path) if path.exists() else []


UNASKED = [
    (
        "turn",
        {"type": "user", "isReplay": True, "uuid": "other"},
        False,
        "a-replay-we-did-not-send",
    ),
    ("turn", {"type": "user", "isReplay": True}, False, "a-replay-with-no-uuid"),
    ("turn", {"type": "user", "isReplay": True, "uuid": "u1"}, True, "a-second-replay"),
    ("turn", {"type": "control_response", "response": {}}, False, "a-control-response"),
    ("turn", {"type": "control_request", "request": {}}, False, "a-control-request-in-a-turn"),
    ("idle", ASSISTANT, False, "an-assistant-line-while-idle"),
    ("idle", RESULT, False, "a-second-result"),
    ("idle", {"type": "user", "isReplay": True, "uuid": "u1"}, True, "a-replay-while-idle"),
    ("idle", {"type": "control_response", "response": {}}, False, "a-control-response-idle"),
    ("idle", b"not json at all", False, "a-stray-line-while-idle"),
    ("before", ASSISTANT, False, "output-before-the-first-message"),
    ("before", {"type": "control_request", "request": {}}, False, "a-control-request-before"),
]


@pytest.mark.parametrize(
    ("state", "line", "echoed"), [r[:3] for r in UNASKED], ids=[r[3] for r in UNASKED]
)
def test_output_nobody_asked_for_is_a_violation(tmp_path, state, line, echoed):
    d = make_driver(tmp_path, state, echoed=echoed)
    with pytest.raises(cd.Violation):
        feed(d, line)


SAFE = [
    ("turn", ASSISTANT, "an-assistant-line"),
    ("turn", {"type": "stream_event", "event": {}}, "a-stream-event"),
    ("turn", {"type": "user", "message": {"role": "user", "content": []}}, "a-tool-result"),
    ("turn", {"type": "system", "subtype": "hook_started"}, "a-hook"),
    ("turn", {"type": "tool_progress"}, "tool-progress"),
    ("turn", {"type": "system", "subtype": "post_turn_summary"}, "a-summary-before-the-result"),
    ("turn", {"type": "command_lifecycle"}, "a-lifecycle-line-in-the-turn"),
    ("turn", {"type": "rate_limit_event"}, "a-rate-limit-event-before-the-result"),
    *[("idle", t, f"trailer-{i}") for i, t in enumerate(TRAILERS)],
]


@pytest.mark.parametrize(("state", "line"), [r[:2] for r in SAFE], ids=[r[2] for r in SAFE])
def test_the_agents_own_lines_are_written_and_trailers_are_not_a_violation(tmp_path, state, line):
    d = make_driver(tmp_path, state)
    feed(d, line)
    assert logged(tmp_path) == [line]  # verbatim


def test_system_lines_before_the_first_message_are_held_for_turn_one(tmp_path):
    d = make_driver(tmp_path, "before")
    feed(d, {"type": "system", "subtype": "hook_started"})
    assert logged(tmp_path) == [] and len(d._held) == 1


def test_a_turn_ends_at_the_result_and_the_frame_follows_the_line(tmp_path):
    d = make_driver(tmp_path, "turn")
    feed(d, ASSISTANT)
    feed(d, RESULT)
    ((frame, log_then),) = d.control.frames
    assert frame == {"t": "turn_end", "turn": 1, "stop": "end_turn", "code": 0}
    assert json.loads(log_then.splitlines()[-1]) == RESULT  # the line was already there
    assert d.state == "idle"


# -- a real driver over pipes -----------------------------------------------------------------


def test_a_message_is_written_with_its_uuid_and_the_result_ends_the_turn(tmp_path):
    with DriverRig(tmp_path, {"turns": [{"lines": [ASSISTANT]}]}) as rig:
        log = rig.message("hello there")
        frames = rig.wait("turn_end")
        rig.ends.send({"t": "close"})
        rig.drain()
        assert rig.proc.wait(30) == 143
    (sent,) = rig.stdin()
    assert sent["type"] == "user" and sent["message"]["content"] == [
        {"type": "text", "text": "hello there"}
    ]
    assert sent["uuid"]
    assert [f["t"] for f in frames[:3]] == ["hello", "ready", "turn_end"]
    assert frames[0]["pid"] == rig.proc.pid and frames[1]["session"] == "fake-claude-session"
    assert frames[2] == {"t": "turn_end", "turn": 1, "stop": "end_turn", "code": 0}
    objs = lines(log)
    assert [o["type"] for o in objs] == ["system", "assistant", "result"]
    # the echo of our own message is consumed, not logged: it is on the item's events already
    assert not any(o.get("isReplay") for o in objs)


INIT = {"type": "system", "subtype": "init", "session_id": "fake-claude-session"}
TURN_THREE = {"turns": [{}, {}, {}]}
SESSION_LINES = [
    pytest.param(TURN_THREE, id="init-after-the-message-every-turn"),
    pytest.param(
        {
            "start": [
                cd.json.loads(
                    '{"type":"system","subtype":"init","session_id":"fake-claude-session"}'
                )
            ],
            "turns": [{}, {}, {}],
        },
        id="init-before-the-first-message",
    ),
    pytest.param({"turns": [{}, {"init": False}, {"init": "late"}]}, id="init-missing-or-late"),
]


@pytest.mark.parametrize("script", SESSION_LINES)
def test_every_turns_log_starts_with_the_agents_session_line(tmp_path, script):
    with DriverRig(tmp_path, script) as rig:
        logs = []
        for n in (1, 2, 3):
            logs.append(rig.message())
            rig.wait("turn_end", count=n)
        rig.ends.send({"t": "close"})
        rig.drain()
    for n, log in enumerate(logs, 1):
        objs = lines(log)
        inits = [o for o in objs if o.get("subtype") == "init"]
        assert len(inits) == 1 and objs[0] is not None and objs[0]["subtype"] == "init", n
        assert inits[0]["session_id"] == "fake-claude-session"
        assert ("kraft_replayed" in inits[0]) is (n > 1)  # turn 1 has the agent's own line
        assert objs[-1]["type"] == "result"


def test_nothing_is_written_after_the_result_line_but_trailers(tmp_path):
    script = {"turns": [{"after": TRAILERS[:2]}, {}]}
    with DriverRig(tmp_path, script) as rig:
        log = rig.message()
        rig.wait("turn_end")
        objs = rig.wait_for_line(log, lambda o: len(o) >= 4)  # init, result, two trailers
        rig.ends.send({"t": "cancel"})  # a frame the driver ignores: not worth a line after it
        rig.ends.send({"t": "message", "turn": 2, "log": str(rig.log(2)), "prompt": "again"})
        rig.wait("turn_end", count=2)
        rig.ends.send({"t": "close"})
        rig.drain()
    assert [o["type"] for o in objs] == ["system", "result", "system", "command_lifecycle"]
    assert lines(log) == objs  # unchanged by the cancel, the next turn or the close


def test_a_message_during_a_turn_is_ignored_and_noted_in_that_turn(tmp_path):
    with DriverRig(tmp_path, {"turns": [{"sleep": 0.5}, {}]}) as rig:
        log = rig.message()
        rig.wait("ready")
        rig.ends.send({"t": "message", "turn": 2, "log": str(rig.log(2)), "prompt": "too soon"})
        rig.wait("turn_end")
        rig.ends.send({"t": "close"})
        rig.drain()
    assert any(o.get("event") == "control_ignored" for o in lines(log))
    assert len(rig.stdin()) == 1 and not rig.log(2).exists()


@pytest.mark.parametrize(
    "turn",
    [
        {"after": [ASSISTANT]},
        {"after": [RESULT]},
        {"echo": "wrong"},
        {"echo": "twice"},
        {"lines": [{"type": "control_response", "response": {}}]},
        {"lines": [{"type": "control_request", "request": {}}]},
    ],
    ids=[
        "an-idle-assistant-line",
        "a-second-result",
        "a-replay-of-another-uuid",
        "a-message-replayed-twice",
        "an-unrequested-control-response",
        "a-control-request",
    ],
)
@pytest.mark.parametrize("worker_reading", [True, False], ids=["with-a-channel", "channel-dead"])
def test_output_nobody_asked_for_kills_the_agent(tmp_path, turn, worker_reading):
    """Policing needs no frame: the worker may have stopped reading (the server is down) and a
    forged line is still seen by its effect."""
    with DriverRig(tmp_path, {"turns": [turn]}) as rig:
        if not worker_reading:
            rig.ends.drop_reader()
        log = rig.message()
        assert rig.proc.wait(30) == 77
        if worker_reading:
            frames = rig.drain()
            assert {"t": "gone", "why": "violation"} in frames
    assert "kraft: failed:" in log.read_text()
    assert json.loads((tmp_path / "result.json").read_text())["status"] == "failed"


def test_output_before_the_first_message_kills_the_agent(tmp_path):
    with DriverRig(tmp_path, {"start": [ASSISTANT]}) as rig:
        assert rig.proc.wait(30) == 77
    assert json.loads((tmp_path / "result.json").read_text())["status"] == "failed"


def test_trailers_after_a_result_do_not_kill_a_healthy_agent(tmp_path):
    with DriverRig(tmp_path, {"turns": [{"after": TRAILERS}, {}]}) as rig:
        rig.message()
        rig.wait("turn_end")
        rig.message("next")
        rig.wait("turn_end", count=2)
        rig.ends.send({"t": "close"})
        rig.drain()
        assert rig.proc.wait(30) == 143  # a close, not a violation


@pytest.mark.parametrize("how", ["close", "eof", "mid-turn"])
def test_a_close_frame_and_eof_end_the_agent(tmp_path, how):
    turns = [{"hang": True}] if how == "mid-turn" else [{}]
    with DriverRig(tmp_path, {"turns": turns}) as rig:
        rig.message()
        rig.wait("ready")
        if how != "mid-turn":
            rig.wait("turn_end")
        if how == "eof":
            rig.ends.eof()  # the worker went away: an open agent is closed
        else:
            rig.ends.send({"t": "close"})
        frames = rig.drain()
        code = rig.proc.wait(30)
    assert code == 143 and {"t": "gone", "why": "close"} in frames
    assert frames[-1]["t"] == "gone"


def test_a_close_before_the_agent_spawns_spawns_none(tmp_path):
    marker = tmp_path / "started"
    rig = DriverRig(tmp_path, started_marker=str(marker))
    rig.ends.send({"t": "close"})  # in the pipe before the driver exists
    with rig:
        assert rig.proc.wait(30) == 143
        frames = rig.drain()
    assert {"t": "gone", "why": "close"} in frames
    assert not marker.exists() and not rig.stdin()
    assert not any(f["t"] == "ready" for f in frames)


def test_an_agent_that_leaves_by_itself_is_gone_with_its_own_code(tmp_path):
    with DriverRig(tmp_path, {"turns": [{"exit": 3}]}) as rig:
        rig.message()
        frames = rig.drain()
        assert rig.proc.wait(30) == 3
    assert frames[-1] == {"t": "gone", "why": "exit"}


@pytest.mark.parametrize(
    ("where", "turn", "result_in_log"),
    [
        ("mid-turn", {"sleep": 0.3}, True),
        ("mid-turn-silent", {"hang": True}, False),
        ("idle", {}, True),
    ],
    ids=["the-result-lands", "the-agent-says-nothing", "idle"],
)
def test_sigint_flushes_the_result_and_exits_130(tmp_path, where, turn, result_in_log):
    # A short grace: only the flush wait, not the agent's own time to leave, lets the result land.
    with DriverRig(tmp_path, {"turns": [turn]}, grace_s=0.1, cancel_wait_s=1.0) as rig:
        log = rig.message()
        rig.wait("ready")
        if where == "idle":
            rig.wait("turn_end")
        started = time.monotonic()
        os.kill(rig.proc.pid, signal.SIGINT)  # the driver only: the agent's group is not ours
        assert rig.proc.wait(30) == 130
    took = time.monotonic() - started
    assert any(o["type"] == "result" for o in lines(log)) is result_in_log
    if where == "mid-turn-silent":
        assert took < 5  # bounded by `cancel_wait_s`, not by the agent


def test_sigterm_ends_the_agent_and_exits_143(tmp_path):
    with DriverRig(tmp_path, {"turns": [{"hang": True}]}) as rig:
        rig.message()
        rig.wait("ready")
        os.kill(rig.proc.pid, signal.SIGTERM)
        assert rig.proc.wait(30) == 143


def test_agent_stderr_never_reaches_the_log_as_json(tmp_path):
    forged = json.dumps({"type": "result", "is_error": False, "forged": True})
    with DriverRig(tmp_path, {"turns": [{"stderr": [forged, "plain"], "sleep": 0.3}]}) as rig:
        log = rig.message()
        rig.wait("turn_end")
        rig.ends.send({"t": "close"})
        rig.drain()
    objs = lines(log)
    assert not any(o.get("forged") for o in objs)  # none posing as the agent's own
    assert [o["text"] for o in objs if o.get("event") == "stderr"] == [forged, "plain"]
    assert [o["type"] for o in objs if o["type"] == "result"] == ["result"]  # the real one


def test_a_driver_with_no_control_channel_is_a_config_error(tmp_path):
    from support.acp import run_client

    done, _ = run_client(tmp_path, protocol="claude-stream-json", open=True)
    assert done.returncode == 78
    assert json.loads((tmp_path / "result.json").read_text())["status"] == "failed"
