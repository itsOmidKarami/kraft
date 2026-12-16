"""The control channel's line format."""

from __future__ import annotations

import pytest

from kraft import control_frames
from kraft.control_frames import LINE_LIMIT, LineSplitter, LineTooLong


def test_line_splitter_cuts_frames_skips_junk_and_caps_a_line():
    s = LineSplitter()
    assert s.feed(b'{"a":1}\n{"b"') == [{"a": 1}]
    assert s.feed(b':2}\nnot json\n[1]\n\n{"c":3}\n') == [{"b": 2}, {"c": 3}]
    assert s.drops == 2
    with pytest.raises(LineTooLong):
        LineSplitter().feed(b"x" * (LINE_LIMIT + 1))

    assert control_frames.encode({"t": "hello", "v": 1}) == b'{"t":"hello","v":1}\n'
    with pytest.raises(ValueError, match="limit"):
        control_frames.encode({"t": "x", "pad": "y" * LINE_LIMIT})


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(b"x" * LINE_LIMIT, id="unterminated-line-whose-newline-would-pass-the-limit"),
        pytest.param(b"x" * LINE_LIMIT + b"\n", id="terminated-line-over-the-limit"),
        pytest.param(b'{"t":"ok"}\n' + b"x" * LINE_LIMIT + b"\n", id="terminated-after-a-frame"),
    ],
)
def test_line_splitter_refuses_what_encode_refuses(data):
    with pytest.raises(LineTooLong):
        LineSplitter().feed(data)


def test_line_splitter_takes_the_longest_line_encode_makes():
    frame = {"t": "x", "pad": ""}
    frame["pad"] = "y" * (LINE_LIMIT - len(control_frames.encode(frame)))
    line = control_frames.encode(frame)
    assert len(line) == LINE_LIMIT
    assert LineSplitter().feed(line) == [frame]


def test_line_splitter_counts_a_partial_line_left_at_eof():
    s = LineSplitter()
    assert s.feed(b'{"a":1}\n{"b":') == [{"a": 1}]
    s.finish()
    assert s.drops == 1
    s.finish()
    assert s.drops == 1  # nothing left the second time
    clean = LineSplitter()
    clean.feed(b'{"a":1}\n  ')
    clean.finish()
    assert clean.drops == 0  # trailing whitespace is not a frame
