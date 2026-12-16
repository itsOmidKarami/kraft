"""The frames an open driver owes its worker, pinned over both drivers that exist: the real one
(`kraft admin acp-client` on `spec.open`, against the fake agent) and the stand-in the
supervisor's tests run (`support/open_driver.py`). They must say the same on the control pipes."""

from __future__ import annotations

import pytest
from support.acp import ControlEnds, client_process, message
from support.local_worker import open_driver_argv


@pytest.mark.parametrize("driver", ["acp-client", "stand-in"])
def test_an_open_driver_says_hello_then_a_turn_end_per_message_then_gone_on_close(tmp_path, driver):
    ends = ControlEnds()
    argv = open_driver_argv([{}, {}]) if driver == "stand-in" else None
    with client_process(tmp_path, control=ends, open=True, argv=argv) as proc:
        frames = ends.read(until="hello")
        for n in (1, 2):
            ends.send(message(n, f"prompt {n}", tmp_path / f"turn-{n}.log"))
            frames += ends.read(until="turn_end")
        ends.send({"t": "close"})
        frames += ends.read(timeout=10)
        proc.wait(30)

    # `ready` is the real driver's own: it says the session is open before the first message
    frames = [f for f in frames if f["t"] != "ready"]
    assert frames == [
        {"t": "hello", "v": 1, "pid": proc.pid},
        {"t": "turn_end", "turn": 1, "stop": "end_turn", "code": 0},
        {"t": "turn_end", "turn": 2, "stop": "end_turn", "code": 0},
        {"t": "gone", "why": "close"},
    ]
