"""The driver's end of its control channel: two pipes to the local worker, named by
`KRAFT_CONTROL_FDS` (`control_frames`). Stdlib only: the driver is on every ACP session's
critical path and never loads the server's code.

The channel is optional (`kraft admin acp-probe` and a remote run have none), and it is never
the driver's failure: a worker that went away makes `emit` a no-op."""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator

from kraft.control_frames import ENV, LineSplitter, LineTooLong, encode

_DRAIN_S = 1.0  # how long `aclose` lets the worker take what is still buffered


class _Quiet(asyncio.Protocol):
    pass


class DriverChannel:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.WriteTransport) -> None:
        self._reader, self._writer = reader, writer
        self._split = LineSplitter()
        self.dead = False  # the worker stopped reading: nothing more is written

    def emit(self, frame: dict) -> None:
        if self.dead or self._writer.is_closing():
            return
        try:
            self._writer.write(encode(frame))
        except (OSError, ValueError):  # a worker that went away; a frame over the limit
            self.dead = True

    async def frames(self) -> AsyncIterator[dict]:
        """The worker's frames, until it closes its end (or sends a line that is not a frame)."""
        while True:
            data = await self._reader.read(65536)
            if not data:
                return
            try:
                for frame in self._split.feed(data):
                    yield frame
            except LineTooLong:
                return

    async def aclose(self) -> None:
        """Let the worker take what is buffered (the last `turn_end`), then release the pipe."""
        for _ in range(int(_DRAIN_S / 0.02)):
            if self.dead or self._writer.get_write_buffer_size() == 0:
                break
            await asyncio.sleep(0.02)
        self._writer.close()


async def open_from_env() -> DriverChannel | None:
    """The channel the worker named in the environment, or None. The variable is removed first
    thing, so nothing built from `os.environ` afterwards (the agent's environment) names it; the
    descriptors are marked non-inheritable, so the agent cannot be handed them either."""
    value = os.environ.pop(ENV, None)
    if not value:
        return None
    try:
        in_fd, out_fd = (int(x) for x in value.split(","))
        os.set_inheritable(in_fd, False)
        os.set_inheritable(out_fd, False)
    except (ValueError, OSError):
        return None
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader()
    try:
        await loop.connect_read_pipe(
            lambda: asyncio.StreamReaderProtocol(reader), os.fdopen(in_fd, "rb", buffering=0)
        )
        transport, _ = await loop.connect_write_pipe(_Quiet, os.fdopen(out_fd, "wb", buffering=0))
    except OSError:
        return None
    return DriverChannel(reader, transport)
