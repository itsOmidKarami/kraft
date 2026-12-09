"""Kraft's client names a call from the entry's `tool_name` source when the call has no `name`
(`kraft.acp.client`, with the fake agent and a fake gate). Goose names a call only in the
`_meta` of the `tool_call` that announces it; the ask that follows carries none."""

import pytest
from support.acp import fake_gate, recorded, run_inprocess

GOOSE_SHELL = {"id": "c1", "kind": "other", "meta": {"goose": {"toolCall": {"toolName": "shell"}}}}
GOOSE_NAME = {"meta": "goose.toolCall.toolName"}


@pytest.mark.parametrize(
    ("source", "answer", "gate_saw"),
    [(GOOSE_NAME, "no", ["Bash"]), (None, "once", [])],
    ids=["named-from-meta", "no-source-is-unnamed"],
)
def test_an_ask_is_named_from_the_meta_its_tool_call_carried(
    tmp_path, monkeypatch, source, answer, gate_saw
):
    seen = []
    run_inprocess(
        tmp_path,
        monkeypatch,
        "ask_all",
        ask=fake_gate({"Bash": "deny"}, seen),
        calls=[GOOSE_SHELL],
        policy=True,
        tool_names={"shell": ["Bash"]},
        tool_name=source,
    )
    answers = [m for m in recorded(tmp_path) if m.get("id") == "ask-c1" and "result" in m]
    assert answers[0]["result"]["outcome"]["optionId"] == answer  # the fake agent's option ids
    assert [tool for tool, _ in seen] == gate_saw


@pytest.mark.parametrize(
    ("call", "source", "violated"),
    [
        ({**GOOSE_SHELL, "ask": False}, GOOSE_NAME, True),
        (
            {**GOOSE_SHELL, "ask": False, "late_meta": {"toolNotification": {"type": "x"}}},
            GOOSE_NAME,
            True,
        ),
        (
            {**GOOSE_SHELL, "ask": False, "late_meta": {"goose": {"subagentSessionId": "s"}}},
            GOOSE_NAME,
            True,
        ),
        ({**GOOSE_SHELL, "ask": False}, None, False),
    ],
    ids=[
        "unasked-and-named-from-its-meta",
        "a-later-meta-keeps-the-name",
        "a-later-goose-meta-keeps-the-name",
        "no-source-is-unnamed",
    ],
)
def test_the_backstop_names_an_unasked_call_from_its_meta(
    tmp_path, monkeypatch, call, source, violated
):
    code, recs = run_inprocess(
        tmp_path,
        monkeypatch,
        ask=fake_gate({"Bash": "deny"}),
        calls=[call],
        policy=True,
        tool_names={"shell": ["Bash"]},
        tool_name=source,
    )
    assert any(r.get("event") == "policy_violation" for r in recs) is violated
    assert code == (77 if violated else 0)
