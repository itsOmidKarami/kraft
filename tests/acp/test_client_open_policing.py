"""An open driver ends an agent that writes what no prompt asked for: its stdin is a pipe that
anything in its sandbox can write to, and its stdout is read by a driver that has no turn to
attribute it to (spec §2)."""

from __future__ import annotations

import asyncio
import json
import signal
import time

import pytest
from support.acp import (
    ControlEnds,
    client_process,
    events,
    fake_gate,
    log_records,
    message,
    open_inprocess,
    recorded,
    run_client,
)

from kraft.acp import client, log


def _one_turn(tmp_path, flags, wait_for="turn_end", **fields):
    """A driver sent one message; its frames after `wait_for` up to its exit, and its code."""
    ends = ControlEnds()
    with client_process(tmp_path, flags, control=ends, open=True, **fields) as proc:
        ends.read(until="ready")
        ends.send(message(1, "one", tmp_path / "turn-1.log"))
        frames = ends.read(until=wait_for)
        if wait_for == "turn_end":
            frames += ends.read(timeout=10)  # until the driver ends
        return frames, proc.wait(30)


@pytest.mark.parametrize(
    "kind",
    [
        "chunk",
        "stray",
        "response",
        "info_other",
        "info_request",
        "info_method",
        "params_list",
        "update_string",
        "kind_list",
    ],
    ids=[
        "a-notification",
        "a-stray-line",
        "an-answer",
        "an-allowed-kind-for-another-session",
        "an-allowed-kind-sent-as-a-request",
        "an-allowed-kind-under-another-method",
        "params-that-are-a-list",
        "an-update-that-is-a-string",
        "a-kind-that-is-a-list",
    ],
)
def test_an_agent_that_speaks_between_turns_is_ended_with_the_violation_last(tmp_path, kind):
    frames, code = _one_turn(tmp_path, f"unprompted=500:{kind}")

    assert code == 77
    assert frames[-1] == {"t": "gone", "why": "violation"}
    recs = log_records(tmp_path / "turn-1.log")
    assert [r["event"] for r in recs if r["dir"] == "client"][-2:] == [
        "turn_end",
        "policy_violation",
    ]
    assert recs[-1]["event"] == "policy_violation"  # what it wrote is in the message, not the log
    assert "no prompt started" in recs[-1]["message"]


def test_the_updates_codex_acp_sends_unasked_between_turns_are_let_through_and_logged_nowhere(
    tmp_path,
):
    """`idle_updates`: an `available_commands_update` 20 ms after the session opens and a
    `session_info_update` 500 ms after each reply (`client.IDLE_OK`). Each lands while the driver
    is idle: each message waits until the agent says it sent the update before it. Neither ends
    the agent, and neither is written to a log, so each turn's log still ends with its
    `turn_end`. One the driver read only once a turn was open would be in that turn's log."""
    sent = tmp_path / "sent"

    def until_sent(*kinds: str) -> None:
        deadline = time.monotonic() + 20
        while (sent.read_text().split() if sent.exists() else []) != list(kinds):
            assert time.monotonic() < deadline, "the agent never sent its update"
            time.sleep(0.02)
        time.sleep(0.1)  # for the driver to read the line the agent wrote

    ends = ControlEnds()
    env = {"KRAFT_FAKE_ACP_SENT": str(sent)}
    with client_process(tmp_path, "idle_updates", control=ends, open=True, env=env) as proc:
        frames = ends.read(until="ready")
        before = ["available_commands_update"]
        for n in (1, 2):
            until_sent(*before)
            ends.send(message(n, f"turn {n}", tmp_path / f"turn-{n}.log"))
            frames += ends.read(until="turn_end")
            before.append("session_info_update")
        until_sent(*before)
        ends.send({"t": "close"})
        frames += ends.read(timeout=10)
        code = proc.wait(30)

    assert code == 143 and frames[-1] == {"t": "gone", "why": "close"}
    for n in (1, 2):
        recs = log_records(tmp_path / f"turn-{n}.log")
        assert recs[-1].get("event") == "turn_end" and not events(recs, "policy_violation")
        kinds = {
            r["msg"].get("params", {}).get("update", {}).get("sessionUpdate")
            for r in recs
            if r["dir"] == "from_agent"
        }
        assert not kinds & client.IDLE_OK


def test_an_idle_kill_writes_no_result_of_its_own(tmp_path):
    """No turn is running, so the previous turn's result stands: the kill does not write a
    `failed` one over a turn that wrote none."""
    _, code = _one_turn(tmp_path, "unprompted=500:chunk,noresult")

    assert code == 77
    assert not (tmp_path / "result.json").exists()


@pytest.mark.parametrize("kind", ["unknown", "reuse"])
def test_an_answer_nobody_asked_for_is_ignored_when_the_launch_is_not_open(tmp_path, kind):
    done, recs = run_client(tmp_path, f"stray_response={kind}")

    assert done.returncode == 0
    assert not events(recs, "policy_violation")


@pytest.mark.parametrize(
    ("kind", "said"), [("unknown", "never made"), ("reuse", "already answered")]
)
def test_an_answer_to_a_request_not_made_or_already_answered_ends_the_agent_in_a_turn_too(
    tmp_path, kind, said
):
    frames, code = _one_turn(tmp_path, f"stray_response={kind}", wait_for="gone")

    assert code == 77
    recs = log_records(tmp_path / "turn-1.log")
    assert said in events(recs, "policy_violation")[0]["message"]
    assert not events(recs, "turn_end") and not any(f["t"] == "turn_end" for f in frames)


def test_a_late_answer_to_a_cancel_that_timed_out_is_not_a_violation(tmp_path):
    # `late` answers the cancel a second after the driver stopped waiting (0.3 s): the waiter gave
    # up, so the answer is not one no request asked for
    ends = ControlEnds()
    with client_process(tmp_path, "slow,late", control=ends, open=True, cancel_wait_s=0.3) as proc:
        ends.read(until="ready")
        ends.send(message(1, "one", tmp_path / "turn-1.log"))
        deadline = time.monotonic() + 30
        while not [m for m in recorded(tmp_path) if m.get("method") == "session/prompt"]:
            assert time.monotonic() < deadline, "the turn never started"
            time.sleep(0.05)
        proc.send_signal(signal.SIGINT)
        assert proc.wait(30) == 130
    recs = log_records(tmp_path / "turn-1.log")
    assert events(recs, "cancel_timeout") and not events(recs, "policy_violation")
    assert any(r.get("msg", {}).get("result", {}).get("stopReason") for r in recs)  # it did land


def test_a_late_answer_to_a_request_that_timed_out_is_not_a_violation(tmp_path):
    ends = ControlEnds()
    with client_process(
        tmp_path, "slow_init", control=ends, open=True, handshake_timeout_s=0.3
    ) as proc:
        out = proc.stdout.read()
        assert proc.wait(30) == 1
    recs = list(log.records(out.splitlines()))
    assert events(recs, "error") and not events(recs, "policy_violation")
    assert any(r.get("msg", {}).get("result") is not None for r in recs)  # the late answer landed


async def test_output_while_a_check_is_in_flight_is_the_turns_and_the_check_ends_before_turn_end(
    tmp_path, monkeypatch
):
    """A check still in flight when the agent answers holds the turn open; what the agent writes
    meanwhile belongs to the turn, and the check's event comes before `turn_end`."""
    call = {"id": "c1", "name": "shell", "kind": "execute", "ask": False}
    client, control, out, task = open_inprocess(
        tmp_path,
        monkeypatch,
        "unprompted=100",  # a notification 0.1 s after the answer, while the check waits
        ask=fake_gate({"Bash": "allow"}, delay=0.5),
        env={"KRAFT_FAKE_ACP_CALLS": json.dumps([call])},
        policy=True,
        tool_names={"execute": ["Bash"]},
    )
    await control.until("ready")
    control.send(message(1))
    await control.until("turn_end")
    control.send({"t": "close"})
    assert await task == 143
    recs = list(log.records(out.getvalue().splitlines()))
    seen = [
        r.get("event")
        or r["msg"].get("params", {}).get("update", {}).get("content", {}).get("text")
        for r in recs
        if r["dir"] != "to_agent"
    ]
    assert not events(recs, "policy_violation")
    assert seen.index("hi") < seen.index("turn_end")  # the trailing notification is in the turn
    assert seen.index("unasked_call") < seen.index("turn_end")  # and so is the check's event


async def test_a_check_that_denies_after_the_prompt_answered_ends_the_driver_with_no_turn_end(
    tmp_path, monkeypatch
):
    call = {"id": "c1", "name": "shell", "kind": "execute", "ask": False}
    client, control, out, task = open_inprocess(
        tmp_path,
        monkeypatch,
        ask=fake_gate({"Bash": "deny"}, delay=0.3),  # the verdict lands while the turn settles
        env={"KRAFT_FAKE_ACP_CALLS": json.dumps([call])},
        policy=True,
        tool_names={"execute": ["Bash"]},
    )
    await control.until("ready")
    control.send(message(1))

    assert await asyncio.wait_for(task, 20) == 77
    recs = list(log.records(out.getvalue().splitlines()))
    assert events(recs, "policy_violation") and not events(recs, "turn_end")
    assert not any(f["t"] == "turn_end" for f in control.sent)
    assert control.sent[-1] == {"t": "gone", "why": "violation"}


async def test_a_second_copy_of_a_late_answer_is_a_violation(tmp_path, monkeypatch):
    client, control, _out, task = open_inprocess(tmp_path, monkeypatch)
    await control.until("ready")
    late = {"jsonrpc": "2.0", "id": 4242, "result": {}}
    client._gave_up.add(4242)  # a request whose waiter timed out

    await client._dispatch(late)
    assert client.violation is None  # its one late answer is fine
    await client._dispatch(late)

    assert client.violation is not None and "already answered" in client.violation
    assert await asyncio.wait_for(task, 20) == 77
