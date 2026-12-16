"""`Reader.turn_end`: where a turn ended, read off its log."""

from __future__ import annotations

import json

import pytest

from kraft import usage


def _acp_line(event: str) -> str:
    return json.dumps({"kraft_acp": 1, "dir": "client", "t": 0, "event": event}) + "\n"


_RESULT = json.dumps({"type": "result", "usage": {}}) + "\n"
_TEXT = json.dumps({"type": "assistant"}) + "\n"


@pytest.mark.parametrize(
    ("reader", "text", "offset", "ended"),
    [
        pytest.param("claude-stream-json", _TEXT, 0, False, id="claude-no-result-yet"),
        pytest.param("claude-stream-json", _TEXT + _RESULT, 0, True, id="claude-result"),
        pytest.param(
            "claude-stream-json",
            _RESULT + _TEXT,
            len(_RESULT),
            False,
            id="claude-an-earlier-turns-result-is-not-this-ones",
        ),
        pytest.param(
            "claude-stream-json", _TEXT + _RESULT[:-1], 0, False, id="claude-half-written-line"
        ),
        pytest.param("acp", _acp_line("prompting"), 0, False, id="acp-no-stop-yet"),
        pytest.param("acp", _acp_line("prompting") + _acp_line("stop"), 0, True, id="acp-stop"),
        pytest.param(
            "acp",
            _acp_line("stop") + _acp_line("continuing"),
            0,
            False,
            id="acp-stop-then-continuing-goes-on",
        ),
    ],
)
def test_a_turns_end_is_read_off_its_log(tmp_path, reader, text, offset, ended):
    log = tmp_path / "s.log"
    log.write_text(text)

    end = usage.READERS[reader].turn_end(log, offset)

    assert end == (len(text) if ended else None)
