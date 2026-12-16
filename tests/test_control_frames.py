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
