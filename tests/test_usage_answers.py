"""A finished turn's answer, read off its log by the log's own schema."""

from __future__ import annotations

import json

import pytest

from kraft import usage


def _acp_turn(text: str, *, replay: bool = False) -> list[str]:
    from kraft.acp import log as acp_log

    update = {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": text}}
    return [
        acp_log.message("to_agent", {"id": 1, "method": "session/prompt", "params": {}}),
        acp_log.message(
            "from_agent",
            {"method": "session/update", "params": {"update": update}},
            replay=replay,
        ),
    ]


@pytest.mark.parametrize(
    ("reader", "lines", "answer"),
    [
        pytest.param(
            "claude-stream-json",
            [
                json.dumps({"type": "assistant", "message": {"content": []}}),
                json.dumps({"type": "result", "result": "  Fixed: the import.  "}),
            ],
            "Fixed: the import.",
            id="claude-result",
        ),
        pytest.param(
            "codex-json",
            [
                json.dumps(
                    {"type": "item.completed", "item": {"type": "agent_message", "text": "a"}}
                ),
                json.dumps(
                    {"type": "item.completed", "item": {"type": "agent_message", "text": "b"}}
                ),
            ],
            "b",
            id="codex-last-message",
        ),
        pytest.param(
            "acp", [*_acp_turn("earlier"), *_acp_turn("now")], "now", id="acp-last-prompt"
        ),
        pytest.param("acp", _acp_turn("old", replay=True), None, id="acp-replay-is-not-its"),
        pytest.param("opencode-json", [json.dumps({"type": "text"})], None, id="no-answer-reader"),
    ],
)
def test_a_finished_turns_answer_is_read_off_its_log(tmp_path, reader, lines, answer):
    """The chat shows each turn's final answer: what the log's own schema says
    the agent concluded, or nothing, when the summary stands in."""
    log = tmp_path / "s.log"
    log.write_text("\n".join(lines) + "\n")
    assert usage.READERS[reader].answer(log) == answer
