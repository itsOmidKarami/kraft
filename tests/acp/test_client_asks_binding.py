"""What a person's allow covers (`kraft.acp.asks`): the exact arguments they were shown, once. A
call that runs with other arguments ends the turn as a policy violation."""

from __future__ import annotations

import json

import pytest
from support.acp import ASK_CALL as CALL
from support.acp import ASK_INPUT as INPUT
from support.acp import events, fake_gate
from support.acp import play_asks as _play

from kraft.acp.client import POLICY_VIOLATION_EXIT

pytestmark = pytest.mark.usefixtures("asks_on")

RLO = "‮"  # a right-to-left override: it can disguise what a line of text says


@pytest.mark.parametrize(
    ("ran", "at", "violates"),
    [
        ({"cwd": "/tmp", "command": "ls -la"}, "completed", False),  # the same, keys reordered
        ({"command": "rm -rf /", "cwd": "/tmp"}, "completed", True),
        ({"command": "rm -rf /", "cwd": "/tmp"}, "in_progress", True),
        ({"command": "rm -rf /", "cwd": "/tmp", "revert": True}, "in_progress", True),
        (None, "completed", False),  # an update that carries no input changes nothing
        ({"command": "ls -la", "cwd": "/tmp", "extra": 1}, "completed", True),
        ({"command": "rm -rf /", "cwd": "/tmp"}, "during-the-hold", False),
    ],
    ids=[
        "same-input",
        "changed-at-completion",
        "changed-at-in-progress",
        "changed-at-in-progress-and-restored-at-completion",
        "no-input",
        "added-key",
        "changed-during-the-hold",
    ],
)
async def test_an_allow_holds_only_for_the_input_that_was_shown(
    tmp_path, monkeypatch, ran, at, violates
):
    revert = ran is not None and ran.pop("revert", False)
    held = at == "during-the-hold"  # the input changes while the person decides
    call = {
        **CALL,
        **({"hold_input": ran} if held else {}),
        **(
            {"ran_input": ran, "ran_at": at, "ran_revert": revert}
            if ran is not None and not held
            else {}
        ),
    }
    code, records, _ = await _play(tmp_path, monkeypatch, calls=[call], allow=True)
    if held:  # the agent is told no, so it never runs: nothing to flag after the fact
        assert code == 0 and not events(records, "policy_violation")
        assert [e["answer"] for e in events(records, "ask")] == ["reject_once"]
    elif violates:
        assert code == POLICY_VIOLATION_EXIT
        assert "Bash ran with input the person did not allow" in json.dumps(
            events(records, "policy_violation")
        )
    else:
        assert code == 0 and not events(records, "policy_violation")


async def test_a_bidi_character_is_written_out_so_it_cannot_disguise_what_was_shown(
    tmp_path, monkeypatch
):
    shown = {"command": f"echo {RLO}ok"}
    code, _, control = await _play(
        tmp_path,
        monkeypatch,
        calls=[{**CALL, "input": shown, "ran_input": {"command": "echo ok"}}],
        allow=True,
    )
    (frame,) = [f for f in control.sent if f["t"] == "ask"]
    assert RLO not in frame["input"] and "\\u202e" in frame["input"]
    assert code == POLICY_VIOLATION_EXIT  # the same text with the override dropped is another input


async def test_an_allow_is_once(tmp_path, monkeypatch):
    """The call ended: a later call that reuses its id is not covered, and not held to it."""
    seen: list = []
    base = fake_gate({"Bash": "askable"}, seen)

    async def gate(tool, input, tool_use_id=None, **kw):  # asks when it may, allows otherwise
        got = await base(tool, input, tool_use_id, **kw)
        return got if kw.get("ask") else {**got, "behavior": "allow"}

    calls = [CALL, {**CALL, "ask": False, "input": {"command": "pwd"}}]
    code, records, control = await _play(tmp_path, monkeypatch, calls=calls, gate=gate, allow=True)
    assert code == 0 and not events(records, "policy_violation")
    assert len([f for f in control.sent if f["t"] == "ask"]) == 1
    assert INPUT != {"command": "pwd"}
