"""The control channel's wire format: one JSON object per line, in both directions.

A leaf module (stdlib only): the local worker and the driver both import it, and neither may
load the server's code. The worker names the channel's two descriptors to the driver in
`KRAFT_CONTROL_FDS` as `<in_r>,<out_w>`."""

from __future__ import annotations

import json

ENV = "KRAFT_CONTROL_FDS"
LINE_LIMIT = 1 << 20


class LineTooLong(ValueError):
    """A line grew past `LINE_LIMIT` with no newline: the peer is not speaking the protocol."""


def encode(frame: dict) -> bytes:
    """One frame as a compact JSON line. Raises `ValueError` over `LINE_LIMIT`."""
    line = json.dumps(frame, separators=(",", ":")).encode() + b"\n"
    if len(line) > LINE_LIMIT:
        raise ValueError(f"frame of {len(line)} bytes is over the {LINE_LIMIT} byte limit")
    return line


class LineSplitter:
    """Cuts a byte stream into frames. A line that is not a JSON object is skipped and counted
    in `drops`; a line `encode` would refuse (its newline counted) raises `LineTooLong`, whether
    or not its newline has arrived. `finish` counts what is left at EOF."""

    def __init__(self) -> None:
        self._buf = b""
        self.drops = 0

    def feed(self, data: bytes) -> list[dict]:
        self._buf += data
        *lines, self._buf = self._buf.split(b"\n")
        frames: list[dict] = []
        for line in lines:
            if len(line) + 1 > LINE_LIMIT:
                raise LineTooLong(f"a line over {LINE_LIMIT} bytes")
            if not line.strip():
                continue
            try:
                frame = json.loads(line)
            except ValueError:
                frame = None
            if isinstance(frame, dict):
                frames.append(frame)
            else:
                self.drops += 1
        if len(self._buf) + 1 > LINE_LIMIT:
            raise LineTooLong(f"a line over {LINE_LIMIT} bytes with no newline")
        return frames

    def finish(self) -> None:
        """The stream ended: a partial line that is left was never a frame, and is a drop."""
        if self._buf.strip():
            self.drops += 1
        self._buf = b""
