"""Kraft's driver for a Claude Code kept open between messages (agent chat spec §2).

Run as `kraft admin acp-client --spec <file>` with a spec whose `protocol` is
`claude-stream-json` (`client._launch` dispatches here). It starts `claude -p
--input-format stream-json --output-format stream-json --replay-user-messages` as its child on
pipes, the only writer to the agent's stdin, and turns the worker's control frames into stdin
messages and the agent's stdout into per-turn session logs. It runs outside the sandbox: only the
agent's argv, inside the spec, is wrapped.

Frames in: `message{turn, log, prompt}` and `close`; anything else is ignored, and noted in the
log of a turn in flight (`cancel` is part 4's, and nothing here ends a turn but the agent's own
`result`). Idle, nothing is written to a log: a note there would follow the `result`. Frames
out: `hello`, `ready{session}` once the agent's session line is seen, `turn_end{turn, stop, code}`
after a turn's `result` line is in its log, and `gone{why}`.

Measured on claude 2.1.328 (`tests/acp/test_claude_stream_e2e.py`):

* the stdin envelope in `user_message` is accepted, and `--replay-user-messages` echoes each
  message once as a `user` line with `isReplay: true` and the uuid sent;
* `system/init` does NOT come before the first message: it arrives after the message, before the
  echo, and again on every turn with the same `session_id`. So nothing waits for it;
* around a `result`: `system/post_turn_summary`, `rate_limit_event` and `command_lifecycle` can
  come before it, `system/ui_status` and `command_lifecycle` after it;
* closing stdin after the turns makes the agent exit 0.

Not measured, so not built on: a `control_request` interrupt and SIGINT mid-turn (no interrupt
ships: Stop and Pause end the agent), and whether `total_cost_usd` is cumulative (see
`Driver.session_line`; a total that does not rise is noted and its turn's cost is unknown, see
`Driver.check_totals`).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import signal
import sys
import uuid
from pathlib import Path

from kraft.acp.client import (
    CLIENT_ENV,
    CONFIG_ERROR_EXIT,
    INTERRUPTED_EXIT,
    POLICY_VIOLATION_EXIT,
    PUMP_DRAIN_S,
    TERMINATED_EXIT,
    _code,
)
from kraft.acp.control import DriverChannel, open_from_env
from kraft.acp.spec import LaunchSpec
from kraft.usage import TOTALS_REGRESSED

#: What the agent may say between its `result` and the next message, or before the first message
#: (with every `system` line, which turn 1 then holds). Measured: `ui_status` and
#: `command_lifecycle` after a `result`; `task_summary` and `keep_alive` the docs name.
#: `command_lifecycle` and `keep_alive` are matched as a line's `type` and as a `system` subtype,
#: since which it is was not measured.
TRAILER_TYPES = frozenset({"rate_limit_event", "keep_alive", "command_lifecycle"})
TRAILER_SUBTYPES = frozenset(
    {"post_turn_summary", "ui_status", "command_lifecycle", "task_summary", "keep_alive"}
)
#: After a `result`, before the turn's end is reported: the agent's late trailers (`ui_status`
#: comes after the `result`, measured) still belong to that turn's log, so the driver reads on
#: until the agent has been quiet this long, or this long in all. Read at call time.
TRAILER_QUIET_S = 0.2
TRAILER_CAP_S = 1.0
#: How many lines the driver holds for turn 1 before the first message (hooks, plugin events).
HELD_LIMIT = 1000


def is_trailer(obj: dict) -> bool:
    """A line the agent may write outside a turn, which the driver passes to the last log."""
    if obj.get("type") in TRAILER_TYPES:
        return True
    return obj.get("type") == "system" and obj.get("subtype") in TRAILER_SUBTYPES


def user_message(prompt: str, message_uuid: str) -> bytes:
    """One stdin line: a `user` stream-json message carrying the uuid its replay will echo."""
    obj = {
        "type": "user",
        "message": {"role": "user", "content": [{"type": "text", "text": prompt}]},
        "uuid": message_uuid,
    }
    return json.dumps(obj, separators=(",", ":")).encode() + b"\n"


def note(event: str, **fields) -> bytes:
    """A line of the driver's own in a turn's log. Its `type` is `kraft`, which no Claude line
    has, so a reader that knows only Claude's lines skips it."""
    return json.dumps({"type": "kraft", "event": event, **fields}, separators=(",", ":")).encode()


def _write_all(fd: int, data: bytes) -> None:
    while data:
        data = data[os.write(fd, data) :]


def _parse(raw: bytes) -> dict | None:
    try:
        obj = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    return obj if isinstance(obj, dict) else None


class Violation(Exception):
    """The agent wrote something no message of ours asked for."""


class Driver:
    """One agent kept open, and the turns it is asked.

    OPEN QUESTION FOR PART 3B (a reopen): `--resume` may replay the old session's messages as
    `user` lines with `isReplay`. The policing below treats a replay whose uuid is not the one
    just sent as a violation, which would end every reopened agent. Nothing here changes for it.
    Part 3b's reopen must settle it from what `test_claude_stream_e2e.py` records (its
    `resume_replays`), and not enable a reopen before it has.
    """

    def __init__(self, spec: LaunchSpec, control: DriverChannel | None) -> None:
        self.spec, self.control = spec, control
        self.proc: asyncio.subprocess.Process | None = None
        self.closed = False  # a `close`, or the worker's EOF: the agent is ended
        self.terminated = False  # SIGTERM arrived (or a close, which ends the agent the same way)
        self.interrupted = False  # SIGINT arrived
        self.violation: str | None = None
        self.failure: str | None = None  # the driver's own failure, not the agent's
        self.stopping = asyncio.Event()  # something is ending the agent
        self.turn_ended = asyncio.Event()
        #: A turn's end is reported (and its late trailers drained): the next message waits.
        self.settled = asyncio.Event()
        self.settled.set()
        self._ended: str | None = None  # `stop` of a `result` seen, its `turn_end` not yet sent
        self._totals: dict[str, float] | None = None  # the last `result`'s running totals
        self.spawned = asyncio.Event()  # the agent was started, or could not be
        #: How the agent's stdout is read: `before` the first message, `turn` (a message went
        #: out and no `result` yet) or `idle`.
        self.state = "before"
        self.turn = 0  # the supervisor's number for the turn in flight
        self.sent = 0  # messages written to the agent
        self._uuid = ""  # the uuid the turn's message carried
        self._echoed = False
        self._init: dict | None = None  # the agent's first `system/init`, as it sent it
        self._init_written = False  # this turn's log has a session line
        self._held: list[bytes] = []  # lines before the first message: turn 1's
        self._log_fd: int | None = None  # the newest turn's log, until the next message

    # -- the logs ------------------------------------------------------------------------
    def _emit(self, frame: dict) -> None:
        if self.control is not None:
            self.control.emit(frame)

    def _write(self, line: bytes) -> None:
        """One line to the newest turn's log, in one `write`: a reader never sees half."""
        if self._log_fd is None:
            return
        with contextlib.suppress(OSError):
            _write_all(self._log_fd, line.rstrip(b"\n") + b"\n")

    def _aim_at(self, log: str) -> None:
        """Append to this turn's log. Fds 1 and 2 follow it, so what the driver itself prints
        lands in the turn it belongs to."""
        fd = os.open(log, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        os.dup2(fd, 1)
        os.dup2(fd, 2)
        if self._log_fd is not None:
            os.close(self._log_fd)
        self._log_fd = fd

    # -- turns ---------------------------------------------------------------------------
    def session_line(self) -> bytes | None:
        """The agent's `system/init` as a turn from the second on begins its log with (the
        agent's own repeat of it is dropped). The session line in every turn's log is what makes
        spend net per turn: `store.sessions._own_share` nets a log whose session id matches an
        earlier row's, through `usage.net_of_earlier`.

        ASSUMPTION, UNMEASURED: that `result.total_cost_usd` and `modelUsage` are running totals
        across the turns of one process (the docs say so; `usage` is per turn). A turn's spend
        is then its own `result` minus the last turn's. If they are per turn, netting would give
        zero and every dollar cap would leak: `check_totals` is the tripwire, and a turn it trips
        on has an unknown cost. Part 3b, which turns this driver on, must not ship until
        `tests/acp/test_claude_stream_e2e.py` has run against the real CLI and confirmed it.
        Nothing user-visible depends on it before that.
        """
        if self._init is None:
            return None
        return json.dumps({**self._init, "kraft_replayed": True}, separators=(",", ":")).encode()

    async def begin_turn(self, frame: dict) -> None:
        turn, log, prompt = frame.get("turn"), frame.get("log"), frame.get("prompt")
        if not (isinstance(turn, int) and isinstance(log, str) and isinstance(prompt, str)):
            self._write(note("control_ignored", frame="message", why="malformed"))
            return
        assert self.proc is not None and self.proc.stdin is not None
        try:
            self._aim_at(log)
        except OSError as exc:
            self.failure = f"the turn's log cannot be opened: {exc}"
            self.stopping.set()
            return
        self.turn, self._echoed, self._init_written = turn, False, False
        self._uuid, self.state = str(uuid.uuid4()), "turn"
        self.turn_ended.clear()
        self.sent += 1
        try:
            self.proc.stdin.write(user_message(prompt, self._uuid))
        except (BrokenPipeError, ConnectionResetError, RuntimeError):
            return  # the agent is gone: the pump sees it, and the turn ends with it
        # Nothing awaits between the write to the agent and the lines below, so the agent's own
        # output (read at an await) cannot come before them in the log.
        if self.sent == 1:
            for line in self._held:
                self._write(line)
            self._held = []
            self._init_written = self._init is not None
        elif (line := self.session_line()) is not None:
            self._write(line)
            self._init_written = True
        with contextlib.suppress(BrokenPipeError, ConnectionResetError):
            await self.proc.stdin.drain()

    # -- the agent's lines ---------------------------------------------------------------
    def on_line(self, raw: bytes) -> None:
        """Judge one line of the agent's stdout (the policing table, spec §2). The driver is the
        only writer to the agent's stdin and decides by what comes back, so a message forged
        from inside the sandbox is seen by its effect."""
        obj = _parse(raw)
        if obj is None:
            # Not a stream-json line. In a turn it is kept, wrapped and never raw: raw it could
            # pose as one of Claude's lines.
            if self.state == "turn":
                self._write(note("stray", text=raw.decode("utf-8", "replace")))
                return
            raise Violation("the agent wrote output that is not a stream-json line, unprompted")
        kind, sub = obj.get("type"), obj.get("subtype")
        # No control request is ever sent, so no answer to one is expected; and a request from
        # the agent has nobody to answer it.
        if kind in ("control_response", "control_request", "control_cancel_request"):
            raise Violation(f"the agent sent a {kind}, which nothing asked for or can answer")
        # Only the driver writes `kraft` lines (`note`), and `usage` trusts them: one from the
        # agent, in any state, is a forgery.
        if kind == "kraft":
            raise Violation("the agent wrote a line of type 'kraft', which only the driver writes")
        if kind == "system" and sub == "init":
            return self._on_init(obj, raw)
        if self.state == "before":
            if kind == "system" or is_trailer(obj):
                if len(self._held) < HELD_LIMIT:
                    self._held.append(raw)
                return
            raise Violation(f"the agent wrote a {kind!r} line before any message was sent")
        if self.state == "idle":
            if is_trailer(obj):
                self._write(raw)  # the last turn's log, verbatim, and nothing else
                return
            raise Violation(f"the agent wrote a {kind!r} line that no message started")
        # In a turn: a denylist. Anything else is the agent's work.
        if kind == "user" and obj.get("isReplay"):
            if obj.get("uuid") != self._uuid or self._echoed:
                raise Violation("the agent replayed a message the driver did not send")
            self._echoed = True  # consumed: the message is already on the item's events
            return
        if kind == "result":
            self.check_totals(obj)
        self._write(raw)
        if kind == "result":
            self._end_turn(obj)

    def check_totals(self, result: dict) -> None:
        """The tripwire for `session_line`'s assumption. A `result`'s `total_cost_usd` and the
        cost in `modelUsage` are running totals, so none may fall below the last turn's, and the
        cost may not stand still across a turn that spent tokens. Otherwise they are per turn,
        netting would give this turn zero, and a `totals_regressed` note goes in the turn's log
        (before the `result`): `usage.net_of_earlier` then takes the turn's cost as unknown."""
        totals: dict[str, float] = {}
        cost = result.get("total_cost_usd")
        if isinstance(cost, int | float) and not isinstance(cost, bool):
            totals["total_cost_usd"] = float(cost)
        models = result.get("modelUsage")
        for name, usage in (models if isinstance(models, dict) else {}).items():
            figure = usage.get("costUSD") if isinstance(usage, dict) else None
            if isinstance(figure, int | float) and not isinstance(figure, bool):
                totals[f"modelUsage.{name}.costUSD"] = float(figure)
        # A `result` that lacks a figure leaves the last one standing, so a fall across it shows.
        before, self._totals = self._totals, {**(self._totals or {}), **totals}
        if before is None:
            return
        spent = result.get("usage")
        worked = isinstance(spent, dict) and any(
            isinstance(v, int | float) and v > 0 for v in spent.values()
        )
        fell = [k for k, v in totals.items() if k in before and v < before[k]]
        stood = (
            "total_cost_usd" in totals
            and "total_cost_usd" in before
            and totals["total_cost_usd"] == before["total_cost_usd"]
            and before["total_cost_usd"] > 0
            and worked
        )
        if fell or stood:
            self._write(note(TOTALS_REGRESSED, before=before, now=totals, fell=fell))

    def _on_init(self, obj: dict, raw: bytes) -> None:
        if self._init is not None and obj.get("session_id") != self._init.get("session_id"):
            raise Violation("the agent's session changed under us: a second, different session id")
        first = self._init is None
        if first:
            self._init = obj
            self._emit({"t": "ready", "session": obj.get("session_id")})
        if self.state == "before":
            if first:
                self._held.append(raw)
        elif self.state == "turn" and self.sent == 1 and not self._init_written:
            # Turn 1 logs the agent's own first `system/init`, wherever it came. Every later one
            # is dropped: turn 2 and after begin with the copy (`session_line`).
            self._write(raw)
            self._init_written = True

    def _end_turn(self, obj: dict) -> None:
        self.state = "idle"
        self.turn_ended.set()
        self.settled.clear()
        self._ended = "error" if obj.get("is_error") else "end_turn"

    async def _drain_trailers(self) -> None:
        """Read on after a `result` until the agent has been quiet for `TRAILER_QUIET_S` (or
        `TRAILER_CAP_S` has passed): what it writes late is still this turn's, and is in its log
        before the worker can send the next message. Policed as idle lines are."""
        assert self.proc is not None and self.proc.stdout is not None
        loop = asyncio.get_running_loop()
        deadline = loop.time() + TRAILER_CAP_S
        while (wait := min(TRAILER_QUIET_S, deadline - loop.time())) > 0:
            try:
                raw = await asyncio.wait_for(self.proc.stdout.readline(), wait)
            except TimeoutError:
                return
            except ValueError:  # a line past the limit: it is policed as the pump would
                return
            if not raw:
                return  # the agent left: the pump reads the end of the stream itself
            self.on_line(raw.rstrip(b"\r\n"))

    def _report_end(self) -> None:
        """After the `result` line is in the log (and its late trailers), so the supervisor never
        reads a frame the log does not bear out."""
        stop, self._ended = self._ended, None
        if stop is not None:
            self._emit({"t": "turn_end", "turn": self.turn, "stop": stop, "code": 0})
        self.settled.set()

    async def settle(self) -> None:
        """A turn that has just ended: drain its trailers, then report it ended."""
        try:
            await self._drain_trailers()
        finally:
            self._report_end()

    # -- the agent -----------------------------------------------------------------------
    async def _stdout(self) -> None:
        assert self.proc is not None and self.proc.stdout is not None
        while True:
            try:
                raw = await self.proc.stdout.readline()
            except ValueError:  # a line past the limit; its tail arrives as the next "line"
                if self.state == "turn":
                    self._write(note("line_too_long", limit=self.spec.line_limit))
                continue
            if not raw:
                return
            try:
                self.on_line(raw.rstrip(b"\r\n"))
                if self._ended is not None:
                    await self.settle()
            except Violation as exc:
                self.violation = str(exc)
            except Exception as exc:  # noqa: BLE001 -- a bug here must end the agent, not hang it
                self.failure = f"the driver failed: {exc!r}"
            if self.violation or self.failure:
                self.stopping.set()
                return

    async def _stderr(self) -> None:
        """The agent's stderr, wrapped as a line of ours: a forged JSON line on it cannot pose as
        one of Claude's. Kept while a turn runs (or before the first, for turn 1); nothing is
        written to a log after its `result`."""
        assert self.proc is not None and self.proc.stderr is not None
        while True:
            try:
                raw = await self.proc.stderr.readline()
            except ValueError:
                continue
            if not raw:
                return
            line = note("stderr", text=raw.decode("utf-8", "replace").rstrip("\r\n"))
            if self.state == "turn":
                self._write(line)
            elif self.state == "before" and len(self._held) < HELD_LIMIT:
                self._held.append(line)

    async def _watch_control(self) -> None:
        try:
            await self._frames()
        except Exception as exc:  # noqa: BLE001 -- a bug here must end the agent, not strand it
            self.failure = f"the driver failed: {exc!r}"
            self.stopping.set()

    async def _frames(self) -> None:
        assert self.control is not None
        async for frame in self.control.frames():
            kind = frame.get("t")
            if kind == "close":
                return self._close()
            if kind == "message" and self.state != "turn":
                await self.spawned.wait()  # a message the worker sent while the agent starts
                await self.settled.wait()  # and one sent before the last turn's end is reported
                if self.proc is not None and not self.stopping.is_set():
                    await self.begin_turn(frame)
            elif self.state == "turn":  # never after a `result`
                self._write(note("control_ignored", frame=str(kind)))
        self._close()  # the worker went away: an open agent is closed

    def _close(self) -> None:
        if self.closed:
            return
        self.closed = self.terminated = True
        self._emit({"t": "gone", "why": "close"})
        self.stopping.set()

    async def end(self, *, at_once: bool = False) -> None:
        """Close the agent's stdin, give it `grace_s` to leave, then TERM, then KILL. `at_once`
        (a violation: the agent is not to be trusted with a grace) goes to TERM straight away."""
        proc = self.proc
        if proc is None or proc.returncode is not None:
            return
        with contextlib.suppress(Exception):
            assert proc.stdin
            proc.stdin.close()
        try:
            await asyncio.wait_for(proc.wait(), 0 if at_once else self.spec.grace_s)
            return
        except TimeoutError:
            pass
        with contextlib.suppress(ProcessLookupError):
            proc.terminate()
        try:
            await asyncio.wait_for(proc.wait(), 2)
        except TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            await proc.wait()

    def _on_term(self) -> None:
        self.terminated = True
        self.stopping.set()
        if self.proc is not None and self.proc.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                self.proc.terminate()

    def _on_int(self) -> None:
        self.interrupted = True
        self.stopping.set()

    # -- failing -------------------------------------------------------------------------
    def _write_failed(self, message: str) -> None:
        """The result file, only if nothing wrote one: Kraft pre-creates it empty."""
        path = Path(self.spec.result_path)
        with contextlib.suppress(OSError):
            if path.exists() and path.stat().st_size > 0:
                return
            tmp = path.with_name(f".{path.name}.acp")
            tmp.unlink(missing_ok=True)
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            with os.fdopen(fd, "w") as out:
                out.write(json.dumps({"status": "failed", "error": message}))
            os.replace(tmp, path)

    def fail(self, message: str, *, config: bool = False) -> int:
        print(f"kraft: {message}", file=sys.stderr, flush=True)
        self._write_failed(message)
        return CONFIG_ERROR_EXIT if config else 1

    # -- the run -------------------------------------------------------------------------
    async def run(self) -> int:
        loop = asyncio.get_running_loop()
        # Before `hello`: a SIGINT the worker sends once it has seen the driver is a stop.
        loop.add_signal_handler(signal.SIGINT, self._on_int)
        loop.add_signal_handler(signal.SIGTERM, self._on_term)
        if self.control is None:
            return self.fail("the driver has no control channel to take messages from", config=True)
        self._emit({"t": "hello", "v": 1, "pid": os.getpid()})
        watcher = asyncio.ensure_future(self._watch_control())
        try:
            code = await self._run()
        finally:
            watcher.cancel()
        await self.control.aclose()
        return code

    async def _run(self) -> int:
        if os.environ.get(CLIENT_ENV):
            return self.fail("the agent argv is itself a Kraft ACP client", config=True)
        if not self.spec.agent_argv:
            return self.fail("the launch names no agent command", config=True)
        # A `close` the worker wrote before this driver started is in the pipe: let the watcher
        # read it, so no agent is spawned only to be ended.
        await asyncio.sleep(0)
        if self.closed:
            return TERMINATED_EXIT
        try:
            if self.spec.started_marker:
                with contextlib.suppress(OSError):
                    Path(self.spec.started_marker).write_text("1")
            env = {**os.environ, **self.spec.agent_env, CLIENT_ENV: "1"}
            self.proc = await asyncio.create_subprocess_exec(
                *self.spec.agent_argv,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=self.spec.cwd,
                env=env,
                limit=self.spec.line_limit,
            )
        except OSError as exc:
            self.spawned.set()
            return self.fail(
                f"cannot start the agent {self.spec.agent_argv[0]!r}: {exc}", config=True
            )
        self.spawned.set()
        if self.closed:
            await self.end()  # a `close` read while the agent was spawning found nothing to end
            return TERMINATED_EXIT
        pumps = [asyncio.ensure_future(self._stdout()), asyncio.ensure_future(self._stderr())]
        exited = asyncio.ensure_future(self.proc.wait())
        stopping = asyncio.ensure_future(self.stopping.wait())
        try:
            await asyncio.wait({exited, stopping}, return_when=asyncio.FIRST_COMPLETED)
            if self.interrupted and self.state == "turn" and not (self.violation or self.failure):
                # Stop and Pause signal the group: the agent flushes the turn's `result`, which
                # must reach the log (its usage) before the agent is ended.
                waiting = {asyncio.ensure_future(self.turn_ended.wait()), exited}
                await asyncio.wait(
                    waiting, timeout=self.spec.cancel_wait_s, return_when=asyncio.FIRST_COMPLETED
                )
                waiting.discard(exited)
                for fut in waiting:
                    fut.cancel()
        finally:
            stopping.cancel()
            if self.proc.returncode is None:
                await self.end(at_once=self.violation is not None)
            exited.cancel()
            _, rest = await asyncio.wait(pumps, timeout=PUMP_DRAIN_S)
            for pump in rest:
                pump.cancel()
        if self.violation is not None:
            self._write(f"\nkraft: failed: {self.violation}\n".encode())
            self._write_failed(self.violation)
            self._emit({"t": "gone", "why": "violation"})
            return POLICY_VIOLATION_EXIT
        if self.failure is not None:
            return self.fail(self.failure)
        if self.terminated:
            return TERMINATED_EXIT
        if self.interrupted:
            return INTERRUPTED_EXIT
        # The agent left by itself: its exit code, and the supervisor settles the turn from the
        # log (a turn with no `result` is failed).
        self._emit({"t": "gone", "why": "exit"})
        return _code(self.proc.returncode)


async def launch(spec: LaunchSpec) -> int:
    control = await open_from_env()  # first: it removes the control variable from `os.environ`
    return await Driver(spec, control).run()
