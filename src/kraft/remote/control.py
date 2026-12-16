"""The worker's end of one driver's control channel: two pipes, driven by the worker's loop.

A leaf module (stdlib and `control_frames`). Nothing here blocks: both descriptors are
non-blocking, reads and writes ride `loop.add_reader` and `loop.add_writer`, and a driver that
stops reading fills a bounded queue and then gets refused, never waited on. Nothing is resent:
a frame the channel cannot take is refused, and the `seq` of the frames that did arrive shows
the gap."""

from __future__ import annotations

import asyncio
import collections
import contextlib
import os
from collections.abc import Callable

from kraft import control_frames
from kraft.control_frames import LineSplitter, LineTooLong

BACKLOG = 4 << 20  # bytes queued toward a driver that is not reading
_READ = 64 << 10  # bytes read per wake-up, so one chatty driver cannot starve the loop

OnOut = Callable[[int, dict], None]


class Control:
    def __init__(self, in_w: int, out_r: int) -> None:
        self._in_w: int | None = in_w
        self._out_r: int | None = out_r
        os.set_blocking(in_w, False)
        os.set_blocking(out_r, False)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._on_out: OnOut | None = None
        self._split = LineSplitter()
        self._seq = 0
        self._queue: collections.deque[memoryview] = collections.deque()
        self._queued = 0
        self._writing = False
        self._reading = False
        self._eof = False
        self._broken = False

    @property
    def alive(self) -> bool:
        return self._in_w is not None and not (self._eof or self._broken)

    @property
    def drops(self) -> int:
        """Lines from the driver that were not JSON objects."""
        return self._split.drops

    def attach(self, loop: asyncio.AbstractEventLoop, on_out: OnOut) -> None:
        """Start reading the driver's frames; each goes to `on_out(seq, body)`, `hello` first."""
        self._loop, self._on_out = loop, on_out
        if self._out_r is not None and not self._eof:
            loop.add_reader(self._out_r, self._readable)
            self._reading = True

    def _deliver(self, frames: list[dict]) -> None:
        for body in frames:
            self._seq += 1
            if self._on_out is not None:
                self._on_out(self._seq, body)

    def _stop_reading(self) -> None:
        if self._reading and self._loop is not None and self._out_r is not None:
            with contextlib.suppress(ValueError, RuntimeError):
                self._loop.remove_reader(self._out_r)
        self._reading = False

    def _read_once(self) -> bool:
        """One read of at most `_READ` bytes. True when there may be more to take."""
        if self._out_r is None or self._eof or self._broken:
            return False
        try:
            data = os.read(self._out_r, _READ)
        except (BlockingIOError, InterruptedError):
            return False
        except OSError:
            data = b""
        if not data:
            self._eof = True
            self._split.finish()
            self._stop_reading()
            return False
        try:
            self._deliver(self._split.feed(data))
        except LineTooLong:
            self._break("line over 1 MiB")
            return False
        return True

    def _readable(self) -> None:
        """One bounded read per wake-up: the selector is level-triggered and calls again while
        the pipe holds more, so other tasks run between reads."""
        self._read_once()

    def _break(self, why: str) -> None:
        """The driver is not speaking the protocol: end it by EOF and report it gone."""
        self._broken = True
        self._stop_reading()
        self._close_in()
        self._deliver([{"t": "gone", "why": why}])

    def send(self, body: dict) -> tuple[bool, str | None]:
        """Queue one frame for the driver and try to write it now. `ok` means accepted into
        the queue; delivery is not promised."""
        if not self.alive:
            return False, "closed"
        try:
            data = control_frames.encode(body)
        except ValueError:
            return False, "too large"
        if self._queued + len(data) > BACKLOG:
            return False, "backlog"
        self._queue.append(memoryview(data))
        self._queued += len(data)
        self._flush()
        return True, None

    def _flush(self) -> None:
        while self._queue and self._in_w is not None:
            head = self._queue[0]
            try:
                n = os.write(self._in_w, head)
            except (BlockingIOError, InterruptedError):
                if self._loop is not None and not self._writing:
                    self._loop.add_writer(self._in_w, self._flush)
                    self._writing = True
                return
            except OSError:  # the driver is gone: EPIPE
                self._broken = True
                self._clear_queue()
                break
            self._queued -= n
            if n < len(head):
                self._queue[0] = head[n:]
            else:
                self._queue.popleft()
        self._stop_writing()

    def _clear_queue(self) -> None:
        self._queue.clear()
        self._queued = 0

    def _stop_writing(self) -> None:
        if self._writing and self._loop is not None and self._in_w is not None:
            with contextlib.suppress(ValueError, RuntimeError):
                self._loop.remove_writer(self._in_w)
        self._writing = False

    def _close_in(self) -> None:
        self._stop_writing()
        self._clear_queue()
        if self._in_w is not None:
            with contextlib.suppress(OSError):
                os.close(self._in_w)
            self._in_w = None

    def close(self, *, deliver: bool = True) -> None:
        """Take the last frames the driver wrote (its `turn_end` may be unread when its job is
        reaped), then release both descriptors. Safe to call twice. With `deliver=False` the
        unread frames are left: for a worker shutting down, where delivering would start tasks
        on a loop that is about to end."""
        if deliver:
            while self._read_once():  # once, at the end: a loop here cannot starve anything
                pass
        self._stop_reading()
        self._close_in()
        if self._out_r is not None:
            with contextlib.suppress(OSError):
                os.close(self._out_r)
            self._out_r = None
