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
        pytest.param(
            "acp",
            _acp_line("prompting") + _acp_line("stop"),
            0,
            False,
            id="acp-a-stop-alone-is-not-the-end",  # however long the log then stays as it is
        ),
        pytest.param(
            "acp",
            _acp_line("stop") + _acp_line("continuing"),
            0,
            False,
            id="acp-stop-then-continuing-goes-on",
        ),
        pytest.param(
            "acp",
            _acp_line("stop") + _acp_line("turn_end"),
            0,
            True,
            id="acp-turn-end",
        ),
        pytest.param(
            "acp",
            _acp_line("stop")
            + _acp_line("continuing")
            + _acp_line("stop")
            + _acp_line("turn_end")
            + _acp_line("prompting"),
            0,
            "after-turn-end",
            id="acp-ends-after-the-turn-end-whatever-follows",
        ),
        pytest.param(
            "acp",
            _acp_line("turn_end"),
            len(_acp_line("turn_end")),
            False,
            id="acp-an-earlier-turns-end-is-not-this-ones",
        ),
        pytest.param(
            "acp",
            json.dumps({"kraft_acp": 1, "dir": "to_agent", "event": "turn_end"}) + "\n",
            0,
            False,
            id="acp-only-a-client-event-ends-it",
        ),
    ],
)
def test_a_turns_end_is_read_off_its_log(tmp_path, reader, text, offset, ended):
    log = tmp_path / "s.log"
    log.write_text(text)

    end = usage.READERS[reader].turn_end(log, offset)

    if ended == "after-turn-end":
        assert end == len(text) - len(_acp_line("prompting"))
    else:
        assert end == (len(text) if ended else None)


@pytest.mark.parametrize(
    ("reader", "line"),
    [("claude-stream-json", _TEXT), ("acp", _acp_line("prompting"))],
    ids=["claude", "acp"],
)
def test_a_look_from_the_cursor_reads_only_the_lines_written_since(
    tmp_path, monkeypatch, reader, line
):
    """`turn_scan` returns where it read to, so a caller that looks every tick parses each line
    once: the second look, from the cursor, decodes only the one new line."""
    log = tmp_path / "s.log"
    log.write_text(line * 3 + line[:-1])  # the last line is half written
    scan = usage.READERS[reader].turn_scan

    end, cursor = scan(log, 0)
    assert end is None and cursor == len(line) * 3  # not past the half line
    with log.open("a") as fh:
        fh.write("\n")
    calls = []
    real = json.loads
    monkeypatch.setattr(json, "loads", lambda *a, **k: calls.append(1) or real(*a, **k))

    assert scan(log, cursor) == (None, len(line) * 4)
    assert len(calls) == 1
