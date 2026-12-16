"""Kraft's driver for a Claude kept open (`kraft.acp.claude_driver`): its frames, each turn's log,
and its policing of what the agent writes. The agent is the stand-in stream agent, shaped as
claude 2.1.328 was measured; nothing here runs the real CLI (`test_claude_stream_e2e.py` does)."""

from __future__ import annotations

import asyncio
import json
import os
import signal
import time
from types import SimpleNamespace

import pytest
from support.claude_stream import DriverRig, lines

from kraft.acp import claude_driver as cd
from kraft.acp.spec import LaunchSpec
from kraft.usage import from_envelope, net_of_earlier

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
    ("turn", {"type": "control_cancel_request", "request_id": "r"}, False, "a-control-cancel"),
    ("idle", {"type": "control_cancel_request"}, False, "a-control-cancel-idle"),
    ("idle", ASSISTANT, False, "an-assistant-line-while-idle"),
    ("idle", RESULT, False, "a-second-result"),
    ("idle", {"type": "user", "isReplay": True, "uuid": "u1"}, True, "a-replay-while-idle"),
    ("idle", {"type": "control_response", "response": {}}, False, "a-control-response-idle"),
    ("idle", b"not json at all", False, "a-stray-line-while-idle"),
    ("before", ASSISTANT, False, "output-before-the-first-message"),
    ("before", {"type": "control_request", "request": {}}, False, "a-control-request-before"),
    # Only the driver writes `kraft` lines, and `usage` trusts them: the agent's is a forgery.
    ("turn", {"type": "kraft", "event": "totals_regressed"}, False, "a-forged-kraft-line"),
    ("idle", {"type": "kraft", "event": "totals_regressed"}, False, "a-forged-kraft-line-idle"),
    ("before", {"type": "kraft", "event": "stray"}, False, "a-forged-kraft-line-before"),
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


def test_a_stray_line_in_a_turn_is_kept_wrapped_never_raw(tmp_path):
    d = make_driver(tmp_path, "turn")
    feed(d, b'["type", "result"]')  # JSON, but no object: it must not pose as a line of Claude's
    (kept,) = logged(tmp_path)
    assert kept == {"type": "kraft", "event": "stray", "text": '["type", "result"]'}


@pytest.mark.parametrize("state", ["before", "turn", "idle"])
def test_a_session_id_other_than_the_first_one_is_a_violation(tmp_path, state):
    d = make_driver(tmp_path, state)
    feed(d, {"type": "system", "subtype": "init", "session_id": "s1"})
    feed(d, {"type": "system", "subtype": "init", "session_id": "s1"})  # the repeat is fine
    with pytest.raises(cd.Violation):
        feed(d, {"type": "system", "subtype": "init", "session_id": "s2"})


def stdout_of(d: cd.Driver, *chunks: bytes, eof: bool = True) -> asyncio.StreamReader:
    """The agent's stdout as the driver reads it after a `result`: what is already there."""
    reader = asyncio.StreamReader()
    for chunk in chunks:
        reader.feed_data(chunk)
    if eof:
        reader.feed_eof()
    d.proc = SimpleNamespace(stdout=reader)
    return reader


async def test_a_turn_ends_at_the_result_and_the_frame_follows_the_line(tmp_path):
    d = make_driver(tmp_path, "turn")
    stdout_of(d)
    feed(d, ASSISTANT)
    feed(d, RESULT)
    assert d.control.frames == [] and d.state == "idle"  # not yet: the late trailers come first
    await d.settle()
    ((frame, log_then),) = d.control.frames
    assert frame == {"t": "turn_end", "turn": 1, "stop": "end_turn", "code": 0}
    assert json.loads(log_then.splitlines()[-1]) == RESULT  # the line was already there


async def test_trailers_that_follow_the_result_are_drained_into_its_log_first(tmp_path):
    d = make_driver(tmp_path, "turn")
    stdout_of(d, json.dumps(TRAILERS[0]).encode() + b"\n", json.dumps(TRAILERS[1]).encode() + b"\n")
    feed(d, RESULT)
    await d.settle()
    ((_, log_then),) = d.control.frames
    assert [json.loads(x) for x in log_then.splitlines()] == [RESULT, *TRAILERS[:2]]


async def test_the_drain_stops_when_the_agent_goes_quiet_or_at_its_cap(tmp_path, monkeypatch):
    monkeypatch.setattr(cd, "TRAILER_QUIET_S", 0.05)
    monkeypatch.setattr(cd, "TRAILER_CAP_S", 0.3)

    async def drain(chatty: bool) -> float:
        d = make_driver(tmp_path, "turn")
        reader = stdout_of(d, eof=False)
        feed(d, RESULT)

        async def talk():  # a trailer every 30 ms, for as long as it is read
            while chatty:
                reader.feed_data(json.dumps(TRAILERS[0]).encode() + b"\n")
                await asyncio.sleep(0.03)

        task = asyncio.ensure_future(talk())
        began = time.monotonic()
        try:
            await asyncio.wait_for(d.settle(), 5)
        finally:
            chatty = False
            task.cancel()
        return time.monotonic() - began

    quiet, chatty = await drain(False), await drain(True)
    assert 0.04 <= quiet < 0.25  # the quiet period, not the cap
    assert 0.25 <= chatty < 1.0  # the cap, though it never went quiet


@pytest.mark.parametrize(
    ("before", "now", "regressed"),
    [
        ({"total_cost_usd": 0.01}, {"total_cost_usd": 0.02}, False),
        ({"total_cost_usd": 0.02}, {"total_cost_usd": 0.01}, True),
        ({"total_cost_usd": 0.01}, {"total_cost_usd": 0.01}, True),  # a turn that spent tokens
        ({"total_cost_usd": 0.0}, {"total_cost_usd": 0.0}, False),  # nothing was ever spent
        (
            {"total_cost_usd": 0.01, "modelUsage": {"m": {"costUSD": 0.01}}},
            {"total_cost_usd": 0.02, "modelUsage": {"m": {"costUSD": 0.005}}},
            True,
        ),
        (
            {"total_cost_usd": 0.01, "modelUsage": {"m": {"costUSD": 0.01}}},
            {"total_cost_usd": 0.02, "modelUsage": {"n": {"costUSD": 0.005}}},
            False,  # another model, nothing to compare
        ),
    ],
    ids=[
        "rising",
        "falling",
        "standing-still-after-work",
        "zero-throughout",
        "a-models-cost-falls",
        "a-different-model",
    ],
)
def test_totals_that_do_not_rise_are_noted_in_the_turns_log(tmp_path, before, now, regressed):
    d = make_driver(tmp_path, "turn")
    spent = {"usage": {"input_tokens": 10, "output_tokens": 5}}
    feed(d, {**RESULT, **before, **spent})
    d.state = "turn"
    feed(d, {**RESULT, **now, **spent})
    notes = [o for o in logged(tmp_path) if o.get("event") == "totals_regressed"]
    assert bool(notes) is regressed
    assert logged(tmp_path)[-1]["type"] == "result"  # the note is before it


def test_a_result_with_no_cost_keeps_the_last_figure_to_compare_against(tmp_path):
    d = make_driver(tmp_path, "turn")
    spent = {"usage": {"input_tokens": 10}}
    for extra in ({"total_cost_usd": 0.03}, {}, {"total_cost_usd": 0.01}):
        d.state = "turn"
        feed(d, {**RESULT, **spent, **extra})
    notes = [o for o in logged(tmp_path) if o.get("event") == "totals_regressed"]
    assert len(notes) == 1 and notes[0]["fell"] == ["total_cost_usd"]  # turn 3, not turn 2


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
        assert len(inits) == 1 and objs[0]["type"] == "system" and objs[0]["subtype"] == "init", n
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


def test_a_trailer_written_just_after_the_result_is_in_that_turns_log(tmp_path):
    late = {"type": "system", "subtype": "ui_status", "late": True}
    with DriverRig(tmp_path, {"turns": [{"idle": [0.1, late]}, {}]}) as rig:
        first = rig.message()
        rig.wait("turn_end")
        second = rig.message("next")  # the moment the worker is told the turn ended
        rig.wait("turn_end", count=2)
        rig.ends.send({"t": "close"})
        rig.drain()
    assert [o.get("late") for o in lines(first)][-1] is True
    assert not any(o.get("late") for o in lines(second))


def test_a_message_sent_during_the_trailer_drain_waits_for_the_turns_end_frame(tmp_path):
    late = {"type": "system", "subtype": "ui_status", "late": True}
    with DriverRig(tmp_path, {"turns": [{"idle": [0.1, late]}, {}]}) as rig:
        first = rig.message()
        rig.wait_for_line(first, lambda o: any(x["type"] == "result" for x in o))
        second = rig.message("next")  # the `result` is written, its `turn_end` not yet reported
        frames = rig.wait("turn_end", count=2)
        rig.ends.send({"t": "close"})
        rig.drain()
    assert [o.get("late") for o in lines(first)][-1] is True  # drained into turn 1's log
    assert not any(o.get("late") for o in lines(second))
    ends = [f for f in frames if f["t"] == "turn_end"]
    assert [f["turn"] for f in ends] == [1, 2] and lines(second)[-1]["type"] == "result"


@pytest.mark.parametrize(
    ("script", "unknown"),
    [
        ({"turns": [{}, {}]}, False),
        ({"turns": [{}, {}], "costs": "per_turn"}, True),
    ],
    ids=["running-totals", "per-turn-totals"],
)
def test_a_turns_cost_is_unknown_when_the_totals_are_not_running_totals(tmp_path, script, unknown):
    with DriverRig(tmp_path, script) as rig:
        logs = []
        for n in (1, 2):
            logs.append(rig.message())
            rig.wait("turn_end", count=n)
        rig.ends.send({"t": "close"})
        rig.drain()
    envelope = next(o for o in lines(logs[1]) if o["type"] == "result")
    own, failed = net_of_earlier(from_envelope(envelope), logs[1], logs[0], "fake-claude-session")
    assert failed is unknown
    if unknown:
        assert own.cost_usd is None  # an unknown cost, never zero
    else:
        assert own.cost_usd == pytest.approx(0.01)  # 0.02 less the first turn's 0.01


def test_a_violation_ends_the_agent_without_waiting_out_its_grace(tmp_path):
    script = {"turns": [{"after": [ASSISTANT]}], "ignore_eof": True}
    with DriverRig(tmp_path, script, grace_s=60.0) as rig:
        rig.message()
        began = time.monotonic()
        assert rig.proc.wait(20) == 77  # the agent never reads its EOF: TERM, not the grace
    assert time.monotonic() - began < 10


def test_a_session_that_changes_mid_conversation_kills_the_agent(tmp_path):
    with DriverRig(tmp_path, {"turns": [{}, {"init_session": "another-session"}]}) as rig:
        rig.message()
        rig.wait("turn_end")
        log = rig.message()
        assert rig.proc.wait(30) == 77
    assert "kraft: failed:" in log.read_text()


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
