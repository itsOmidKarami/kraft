"""The driver's control channel: what it reports to the local worker, and what it obeys."""

from __future__ import annotations

import json
import time

import pytest
from support.acp import ControlEnds, client_process, recorded


def _result(tmp_path) -> dict:
    return json.loads((tmp_path / "result.json").read_text())


def test_the_driver_strips_the_control_env_and_never_leaks_the_fds(tmp_path):
    ends = ControlEnds()
    dump = tmp_path / "agent-env.json"
    with client_process(tmp_path, control=ends, env={"KRAFT_FAKE_ACP_ENVDUMP": str(dump)}) as proc:
        ends.read()
        assert proc.wait(30) == 0
    seen = json.loads(dump.read_text())
    assert "KRAFT_CONTROL_FDS" not in seen["env"]
    # The descriptor numbers the worker handed the driver are not open in the agent.
    assert not {ends.child_in, ends.child_out} & set(seen["fds"])


@pytest.mark.parametrize(
    ("flags", "reader_gone", "code", "stop"),
    [
        ("", False, 0, "end_turn"),
        ("", True, 0, "end_turn"),
        ("die", False, 3, None),
    ],
    ids=["finished", "worker-stopped-reading", "agent-died"],
)
def test_the_driver_says_hello_first_and_turn_end_last(tmp_path, flags, reader_gone, code, stop):
    ends = ControlEnds()
    if reader_gone:
        ends.drop_reader()  # every write the driver makes now meets a closed pipe
    with client_process(tmp_path, flags, control=ends) as proc:
        frames = [] if reader_gone else ends.read()
        assert proc.wait(30) == code
    if reader_gone:
        assert _result(tmp_path)["status"] == "done"  # the launch went on as if nothing were wrong
        return
    assert [f["t"] for f in frames] == ["hello", "turn_end"]
    assert frames[0] == {"t": "hello", "v": 1, "pid": proc.pid}
    assert frames[-1] == {"t": "turn_end", "turn": 1, "stop": stop, "code": code}
    assert (tmp_path / "result.json").exists() is (code == 0)  # turn_end comes after the result


@pytest.mark.parametrize("how", ["close", "close-exits-0", "eof", "eof-open"])
def test_close_frame_ends_the_agent_and_eof_does_not(tmp_path, how):
    """`close-exits-0`: an agent that exits 0 once its stdin closes, answering nothing, would
    fail the launch were `terminated` not set by `close`."""
    ends = ControlEnds()
    fields = {"open": True} if how == "eof-open" else {}
    flags = {"eof": "", "close-exits-0": "slow,exit_on_eof"}.get(how, "slow")
    with client_process(tmp_path, flags, control=ends, **fields) as proc:
        if how == "eof":
            ends.eof()  # the worker went away before the prompt: the prompt still finishes
        else:
            ends.read(until="hello")
            deadline = time.monotonic() + 30
            while not any(m.get("method") == "session/prompt" for m in recorded(tmp_path)):
                assert time.monotonic() < deadline, "the turn never started"
                time.sleep(0.05)
            if how.startswith("close"):
                ends.send({"t": "close"})
            else:
                ends.eof()  # an open agent's EOF is `close`
        frames = ends.read()
        code = proc.wait(30)
    if how == "eof":
        assert code == 0 and frames[-1]["code"] == 0
    else:
        assert code == 143
        assert {"t": "gone", "why": "close"} in frames
        assert frames[-1]["t"] == "turn_end" and frames[-1]["code"] == 143
        if (tmp_path / "result.json").exists():
            assert _result(tmp_path)["status"] != "failed"


def test_a_close_before_the_agent_spawns_spawns_none(tmp_path):
    ends = ControlEnds()
    ends.send({"t": "close"})  # in the pipe before the driver exists
    marker = tmp_path / "started"
    with client_process(tmp_path, control=ends, started_marker=str(marker)) as proc:
        frames = ends.read()
        code = proc.wait(30)
    assert code == 143
    assert [f["t"] for f in frames] == ["hello", "gone", "turn_end"]
    assert not marker.exists() and recorded(tmp_path) == []  # no agent was ever started
    assert not (tmp_path / "result.json").exists()
