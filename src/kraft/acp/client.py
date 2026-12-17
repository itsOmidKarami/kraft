"""Kraft's half of an ACP session: the session's command, outside any sandbox (spec §4).

Run as `kraft admin acp-client --spec <file>` by Kraft, never by hand. It starts the agent as its
child on pipes, speaks ACP, writes every message as one JSON line to stdout (the session log), and
exits with the agent's exit code (0 after a completed turn)."""

from __future__ import annotations

import asyncio
import json
import os
import signal
import sys
from collections import deque
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import TextIO

from kraft.acp import asks, log, tools, wire
from kraft.acp.asks import Asks
from kraft.acp.control import DriverChannel, open_from_env
from kraft.acp.spec import LaunchSpec

CONFIG_ERROR_EXIT = 78  # EX_CONFIG; `agent._resolve_status` reads the logged event, not this
#: Set in the agent's environment: a client that finds it in its own was spawned as an agent (its
#: agent argv is a Kraft ACP client), and would spawn itself without end.
CLIENT_ENV = "KRAFT_ACP_CLIENT"
POLICY_VIOLATION_EXIT = 77  # EX_NOPERM; `agent._resolve_status` reads the logged event, not this
SETTLE_S = 6.0  # a backstop check in flight may wait the gate's 5 s timeout
GATE_S = 5.5  # the gate's answer, whole: its client bounds each read, not the total
INTERRUPTED_EXIT = 130  # what a shell reports for SIGINT: a pause
TERMINATED_EXIT = 143  # ... and for SIGTERM
PUMP_DRAIN_S = 1.0  # how long the readers get, after the agent is gone, to finish what is buffered


#: What an open agent may write between turns: `session/update` notifications of these kinds, for
#: its own session. codex-acp sends `available_commands_update` just after `session/new` and
#: `session_info_update` about half a second after a turn ends (`7.acp-measured.md`); anything
#: else between turns is output no prompt started (`Client.unprompted`).
IDLE_OK = frozenset({"available_commands_update", "session_info_update"})

#: How many calls `TurnState` carries from a turn into the next: a call's late end can come turns
#: after it (`TurnState.reset`).
CARRY_CAP = 512


@dataclass
class TurnState:
    """What one turn knows of its tool calls, keyed by the agent's tool-call id. An agent reuses
    ids from one prompt to the next, so everything here is forgotten at a turn's end (`reset`)
    except what lets a call's late end be judged: `ran` and `waved`, and the `calls` entry of a
    call in `waved` (a bare late `completed` names no tool, and an unnamed tool is allowed when
    the policy holds no allowlist). Part 5's held asks live here too."""

    calls: dict[str, dict] = field(default_factory=dict)  # what the agent said of each call
    verdicts: dict[str, str] = field(default_factory=dict)  # "allow" | "deny": the answer given
    #: toolCallId -> the Kraft names an allow was decided on: a `name` that arrives later may
    #: make the call another tool (`Client.settled`).
    decided_on: dict[str, tuple[str, ...]] = field(default_factory=dict)
    asked: set[str] = field(default_factory=set)  # tool calls the agent has asked about
    #: This turn's rejected asks: (Kraft tool, its Kraft names, the gate's reason).
    turn_rejects: list[tuple[str, tuple[str, ...], str]] = field(default_factory=list)
    continuations: int = 0  # prompts sent after a rejection ended a turn (`Client.run_turn`)
    checked: set[str] = field(default_factory=set)  # tool calls the backstop has looked at
    #: Unasked calls that failed after a rejection this turn: cancelled with the turn only if
    #: the rejection ends it (`Client.resolve_turn`).
    deferred: set[str] = field(default_factory=set)
    last_stop: str | None = None  # the last turn's stop reason, for `turn_end`
    #: Calls the agent ever reported `in_progress`: they ran. An insertion-ordered set (a dict),
    #: so the oldest go first at the cap.
    ran: dict[str, None] = field(default_factory=dict)
    #: Calls a cancelled or cut-off turn took with it, never reported running: a later
    #: `completed` says they ran after all, and is checked.
    waved: dict[str, None] = field(default_factory=dict)
    #: What the turn has put to the person, and what they allowed (`kraft.acp.asks`).
    asks: Asks = field(default_factory=Asks)

    def reset(self) -> None:
        """A turn ended: forget it. `waved` stays, capped at `CARRY_CAP`, and so does `ran` for
        the calls in it: a call that ran in this turn and was not set aside is judged by its own
        turn, and a reused id must not inherit its `in_progress`."""
        for cid in list(self.waved)[: max(0, len(self.waved) - CARRY_CAP)]:
            del self.waved[cid]
        self.ran = {cid: None for cid in self.ran if cid in self.waved}
        keep = {
            cid: self.calls[cid] for cid in self.waved if cid in self.calls and cid not in self.ran
        }
        self.calls.clear()
        self.calls.update(keep)
        self.verdicts.clear()
        self.decided_on.clear()
        self.asked.clear()
        self.continuations = 0
        self.checked.clear()
        self.last_stop = None
        self.asks.reset()


@dataclass(frozen=True)
class Ended:
    """A turn that ended with the agent's answer: its `stopReason`, as sent. (A turn that ends
    the driver is the exit code, an int.)"""

    stop: object


@dataclass(frozen=True)
class Session:
    """What the handshake settled: the session, and what to say of it in the log."""

    sid: str
    caps: dict
    fields: dict  # the `session` event's fields


class LogSink:
    """Where the log lines go: the driver's stdout, which is the launch's log. An open driver
    repoints it at each turn's own file (`switch`), and holds what the agent writes between
    turns (`hold`) for the next turn's log. When the driver ends between turns, what it
    held goes into the last turn's log after its `turn_end`: notes only, never an event that
    judges a turn."""

    HELD_MAX = 200  # the lines kept between turns; the oldest go first

    def __init__(self, out: TextIO) -> None:
        self.out = out
        self._held: deque[str] = deque(maxlen=self.HELD_MAX)

    def write(self, line: str) -> None:
        self.out.write(line + "\n")
        self.out.flush()

    def hold(self, line: str) -> None:
        self._held.append(line)

    def release(self) -> None:
        """Write what was held, in order: the next turn's log has its `session` line first."""
        while self._held:
            self.write(self._held.popleft())

    def switch(self, path: str) -> bool:
        """Point the log at `path`: fds 1 and 2, so the driver's own prints and a traceback go
        there too. False when `path` is the file already being written (the first turn's log is
        the launch's own). A stream that is not the process's stdout stays as it is."""
        if self.out is not sys.stdout:
            return False
        self.out.flush()
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            now, new = os.fstat(1), os.fstat(fd)
            if (now.st_dev, now.st_ino) == (new.st_dev, new.st_ino):
                return False
            os.dup2(fd, 1)
            os.dup2(fd, 2)
        finally:
            os.close(fd)
        return True


class RpcError(Exception):
    def __init__(self, error: dict):
        super().__init__(error.get("message", "agent error"))
        self.code, self.data = error.get("code"), error.get("data")


class AgentGone(Exception):
    """The agent closed its stdout before answering."""


class Fail(Exception):
    def __init__(self, message: str, *, config: bool = False):
        super().__init__(message)
        self.config = config


def _values(offered: list, cid: str) -> list[str]:
    """The values the agent offers for config option `cid` (flat, or grouped)."""
    for option in offered:
        if option.get("id") == cid:
            flat = []
            for o in option.get("options") or []:
                flat += (
                    [x.get("value") for x in o["options"]] if "options" in o else [o.get("value")]
                )
            return [v for v in flat if isinstance(v, str)]
    return []


def _code(rc: int) -> int:
    return 128 - rc if rc < 0 else rc  # -9 -> 137, -15 -> 143: what a shell reports


class Client:
    def __init__(
        self, spec: LaunchSpec, out: TextIO, ask=None, control: DriverChannel | None = None
    ):
        self.spec, self.sink = spec, LogSink(out)
        #: The worker's control channel, when this launch has one (`kraft.acp.control`).
        self.control = control
        self.closed = False  # the worker sent `close`: the agent is ended, whatever it answers
        #: What the current turn knows of its tool calls (`TurnState`).
        self.ts = TurnState()
        #: The permission gate: `reads.permission_request`'s signature; None means that function,
        #: imported on first use so a launch with no tool policy never imports it.
        self.ask = ask
        self._asks: dict = {}  # request id -> the task answering that ask
        self._backstops: set[asyncio.Future] = set()
        self.violation: str | None = None
        self.violated = asyncio.Event()
        self._withdrawn: dict = {}  # request id -> Future set when the agent withdraws it
        self.proc: asyncio.subprocess.Process | None = None
        self._ids = 0
        self._pending: dict[int, asyncio.Future] = {}
        self.replay = False
        self.gone = False  # the agent's stdout closed or its pump failed: nothing will answer
        self.interrupted = asyncio.Event()
        self.terminated = False  # SIGTERM arrived: whatever the agent exits with, this was a stop
        #: An open agent (`spec.open` on a launch with a control channel): its driver serves a
        #: prompt per `message` frame, and polices what the agent writes (`serve_open`).
        self._open = bool(spec.open and control is not None)
        self._messages: asyncio.Queue = asyncio.Queue()  # accepted `message` frames
        self._turn_open = False  # a message was accepted and its `turn_end` is not yet written
        self._handshaken = False
        self._sid: str | None = None  # the session an open driver serves, once it is open
        self._halt = asyncio.Event()  # the agent is gone, or the worker closed it
        self._gone_sent = False  # a `gone` frame went out
        self._violation_logged = False  # the idle kill wrote its own `policy_violation`
        self._answered: set = set()  # ids of our requests the agent has answered
        self._gave_up: set = set()  # ids of requests whose waiter timed out: a late answer is fine
        #: The last USD cost the agent reported per session (cumulative: `usage._stream_acp`),
        #: and what it was when the previous turn's `turn_end` was written: the next turn's
        #: `cost_before`. None until a cost has been seen at a `turn_end`.
        self._costs: dict[str, float] = {}
        # One float, not a map: an open process serves exactly one session (`serve_open(session)`),
        # so a process with two sessions would need a per-session baseline.
        self._cost_base: float | None = None
        #: Cancelling a turn from the worker (`cancel{turn}`), and what it must outlast. A prompt
        #: is in flight (`_prompting`) from its request to its answer; `_cancel_req` is a cancel
        #: accepted for it; `_cancel_out` is set whenever no cancel is in flight, so a `close` or
        #: SIGTERM that arrives mid-cancel waits for the agent's answer (and its usage).
        self._turn_n = 0
        self._prompting = False
        self._cancel_req = asyncio.Event()
        self._cancel_out = asyncio.Event()
        self._cancel_out.set()
        self._frame_cancelled = False  # the turn ends `cancelled` by the worker's word
        self._turning = False  # `run_turn` is running: a cancel between its prompts is latched
        self._term_after_cancel: asyncio.Future | None = None

    # -- output ------------------------------------------------------------------------
    def emit(self, line: str) -> None:
        self.sink.write(line)

    @property
    def idle(self) -> bool:
        """An open agent between turns: nothing it writes now answers a prompt. The window closes
        when a message is accepted and opens again once the turn's `turn_end` is written."""
        return self._open and self._handshaken and not self._turn_open

    def note(self, line: str) -> None:
        """A line about nothing in a turn (the agent's stderr, an ignored frame): between turns
        it is held for the next turn's log, so the last line of a turn's log is its end."""
        if self.idle:
            self.sink.hold(line)
        else:
            self.emit(line)

    # -- plumbing ----------------------------------------------------------------------
    async def send(self, msg: dict) -> None:
        self.emit(log.message("to_agent", msg))
        assert self.proc and self.proc.stdin
        try:
            self.proc.stdin.write(wire.encode(msg))
            await self.proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            self._eof()  # nothing reads what we write any more, so nothing will answer

    async def request(self, method: str, params: dict, *, timeout: float | None = None) -> dict:
        """The `result` of a request; `timeout` (None: wait for the turn) bounds the wait, and
        a late answer is then dropped (`_dispatch`)."""
        if self.gone:  # never register a future nobody can resolve
            raise AgentGone()
        self._ids += 1
        id_ = self._ids
        fut = asyncio.get_running_loop().create_future()
        self._pending[id_] = fut
        await self.send({"jsonrpc": "2.0", "id": id_, "method": method, "params": params})
        try:
            return await asyncio.wait_for(fut, timeout)
        except TimeoutError:
            self._pending.pop(id_, None)
            self._gave_up.add(id_)
            raise Fail(f"the agent did not answer {method} within {timeout:g}s") from None

    async def notify(self, method: str, params: dict) -> None:
        await self.send({"jsonrpc": "2.0", "method": method, "params": params})

    def _eof(self) -> None:
        self.gone = True
        self._halt.set()
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(AgentGone())

    async def pump(self) -> None:
        """`_stdout`, wrapped: an exception in it (a bad message `_dispatch` cannot handle) is
        logged and counts as EOF, so a waiting request fails with `AgentGone` instead of
        hanging behind a task that died silently."""
        try:
            await self._stdout()
        except Exception as exc:  # noqa: BLE001 -- whatever broke, the pump must end the waits
            self.emit(log.event("error", message=f"the client's reader failed: {exc!r}"))
        finally:
            self._eof()

    async def _stdout(self) -> None:
        assert self.proc and self.proc.stdout
        while True:
            kind, value = await wire.read_line(self.proc.stdout)
            if kind == "eof":
                return
            if self.idle:  # nothing was asked of the agent: not even a line is logged
                if not self.idle_ok(kind, value):
                    self.unprompted(kind, value)
                continue  # an allowed one is dropped: it is no turn's, and judges nothing
            if kind == "stray":
                self.emit(log.stray(str(value)))
            elif kind == "long":
                self.emit(log.event("line_too_long", limit=self.spec.line_limit))
            else:
                assert isinstance(value, dict)
                # only the replayed history is marked, not the answer that ends the replay
                replayed = self.replay and "method" in value
                self.emit(log.message("from_agent", value, replay=replayed))
                await self._dispatch(value)

    async def _stderr(self) -> None:
        """Drain the agent's stderr to the log for as long as it writes: a reader that stops
        lets the pipe fill (64 KB), and the agent then blocks on its next write."""
        assert self.proc and self.proc.stderr
        while True:
            try:
                raw = await self.proc.stderr.readline()
            except ValueError:  # a line past the limit; its tail arrives as the next "line"
                self.note(log.event("line_too_long", stream="stderr", limit=self.spec.line_limit))
                continue
            if not raw:
                return
            self.note(log.event("stderr", text=raw.decode("utf-8", "replace").rstrip("\r\n")))

    async def _dispatch(self, msg: dict) -> None:
        method, id_ = msg.get("method"), msg.get("id")
        hashable = id_ is None or isinstance(id_, (str, int, float))
        if method is None:
            fut = self._pending.pop(id_, None) if hashable else None
            if fut is None:
                if hashable and id_ in self._gave_up:  # its one late answer; a second is a copy
                    self._gave_up.discard(id_)
                    self._answered.add(id_)
                elif self._open:
                    again = hashable and id_ in self._answered
                    self.violate(
                        "the agent answered a request the client "
                        f"{'already answered' if again else 'never made'} (id {id_!r})"
                    )
                return
            if hashable:
                self._answered.add(id_)
            if fut.done():  # its waiter gave up (a cancel timeout)
                return
            if "error" in msg:
                fut.set_exception(RpcError(msg["error"] if isinstance(msg["error"], dict) else {}))
            else:
                result = msg.get("result")
                fut.set_result(result if isinstance(result, dict) else {})
        elif id_ is not None:
            if not hashable or not isinstance(method, str):
                await self.send(wire.error(None, wire.INVALID_REQUEST, "invalid request"))
            else:
                await self._answer(msg)
        elif method == "$/cancel_request":
            params = msg.get("params")  # {requestId}: ACP's CancelRequestNotification
            self._withdraw(params.get("requestId") if isinstance(params, dict) else None)
        elif method == "session/update":
            params = msg.get("params")
            update = params.get("update") if isinstance(params, dict) else None
            self.track_cost(params, update)
            self.watch(update)
        # any other notification is only logged

    def track_cost(self, params, update) -> None:
        """The session's running cost, off a `usage_update` (as `usage._stream_acp` reads it)."""
        cost = update.get("cost") if isinstance(update, dict) else None
        if (
            not self.replay
            and isinstance(cost, dict)
            and update.get("sessionUpdate") == "usage_update"
            and cost.get("currency") == "USD"
            and isinstance(cost.get("amount"), int | float)
            and not isinstance(cost.get("amount"), bool)
            and isinstance(params.get("sessionId"), str)
        ):
            self._costs[params["sessionId"]] = float(cost["amount"])

    def watch(self, update) -> None:
        """The runtime backstop's eyes (spec §6.5): every tool_call notification."""
        kind = update.get("sessionUpdate") if isinstance(update, dict) else None
        if kind not in ("tool_call", "tool_call_update") or self.replay:
            return  # replayed history ran in an earlier launch, under that launch's check
        cid, status = update.get("toolCallId"), update.get("status")
        if kind == "tool_call" and isinstance(cid, str) and cid in self.ts.waved:
            # a new call under an id an earlier turn took with it: not that call's late word
            for carried in (self.ts.waved, self.ts.ran, self.ts.calls):
                carried.pop(cid, None)
        self.remember(update)
        if isinstance(cid, str) and self.ts.asks.changed(cid, self.ts.calls[cid].get("rawInput")):
            self.ts.asks.release(cid)
            what = self.names(cid) or (self.tool(self.ts.calls[cid]).key or "an unnamed tool",)
            self.violate(f"{what[0]} ran with input the person did not allow")
        elif status in ("completed", "failed") and isinstance(cid, str):
            self.ts.asks.release(cid)  # an allow is once
        if (
            not self.spec.policy
            or status not in ("completed", "failed")  # a call that ran can still end failed
            or not isinstance(cid, str)
            or cid in self.ts.checked
            or (cid in self.ts.waved and status == "failed" and cid not in self.ts.ran)
            or self.settled(cid, status)
        ):
            return
        self.check(cid)

    def check(self, cid: str) -> None:
        self.ts.checked.add(cid)
        task = asyncio.ensure_future(self.backstop(cid))
        self._backstops.add(task)
        task.add_done_callback(self._backstop_done)

    def settled(self, cid: str, status: str) -> bool:
        """Does an ask already cover this call's end, so the backstop has nothing to decide?"""
        verdict = self.ts.verdicts.get(cid)
        if verdict == "allow":  # for the names it was asked on: a late `name` can change them
            return self.ts.decided_on.get(cid) == self.names(cid)
        # asked and rejected, then failed: it did not run (a *completed* one did, `backstop`).
        if status == "failed" and (verdict == "deny" or cid in self.ts.asked):
            return True
        # A call never asked about that fails once Kraft rejected a tool this turn did not run
        # only if the agent ended the turn on the rejection, cancelling what it had queued
        # ("declined"): `resolve_turn` decides once the turn's end is known.
        if status == "failed" and self.ts.turn_rejects:
            self.ts.deferred.add(cid)
            return True
        return False

    def resolve_turn(self, ended: str | None) -> None:
        """The turn is over, with this `stopReason` (None: the session ended without one). The
        calls left undecided -- failed after a rejection, or never seen to end (a lost update, a
        line past the limit) -- are checked, except, when the turn ended other than `end_turn` (cut
        off, cancelled, out of tokens, refused), a call the agent never reported running: it was
        queued, and went with the turn."""
        undecided = {
            cid
            for cid, info in self.ts.calls.items()
            if info.get("status") not in ("completed", "failed") and cid not in self.ts.asked
        }
        # a set-aside call that has since run is undecided again
        waved = self.ts.waved.keys() - self.ts.ran.keys()
        undecided = (self.ts.deferred | undecided) - self.ts.checked - waved - set(self.ts.verdicts)
        self.ts.deferred = set()
        if not self.spec.policy:
            self.ts.checked |= undecided
            return
        if ended != "end_turn":  # cut off or cancelled: a call left queued never ran
            self.ts.waved.update(dict.fromkeys(undecided - self.ts.ran.keys()))
            undecided &= self.ts.ran.keys()
        for cid in sorted(undecided):
            self.check(cid)

    def names(self, cid: str) -> tuple[str, ...]:
        return self.tool(self.ts.calls.get(cid, {"toolCallId": cid})).names

    def tool(self, call: Mapping) -> tools.Tool:
        """Which of Kraft's tools `call` is, by the entry's map and its name source."""
        return tools.resolve(call, self.spec.tool_names, self.spec.tool_name)

    def _backstop_done(self, task: asyncio.Future) -> None:
        self._backstops.discard(task)
        if not task.cancelled() and (exc := task.exception()) is not None:
            self.violate(f"backstop failed: {exc!r}")  # fail closed: a check that broke is a stop

    async def backstop(self, cid: str) -> None:
        """A call completed with no allowing ask on record: is it one the policy allows?"""
        info = self.ts.calls.get(cid, {"toolCallId": cid})
        tool = self.tool(info)
        what = tool.names[0] if tool.names else (tool.key or "an unnamed tool")
        if self.ts.verdicts.get(cid) == "deny":
            self.violate(f"{what} ran although Kraft's permission gate rejected it")
            return
        if tool.names and all(n in self.spec.settles_itself for n in tool.names):
            return  # the launch refused any policy that denies it (`launch.tool_limit_refusal`)
        allow, why = await self.decide(info)
        self.emit(log.event("unasked_call", tool=what, allowed=allow, reason=why))
        if not allow:
            self.violate(
                f"{what} ran without asking, and the task's tool policy does not allow it ({why})"
            )

    def violate(self, message: str) -> None:
        if self.violation is None:
            self.violation = message
            self.violated.set()

    async def settle(self) -> None:
        """Let the checks in flight finish: a violation must not be missed because the turn
        ended first."""
        live = [t for t in self._backstops if not t.done()]
        if live:
            await asyncio.wait(live, timeout=SETTLE_S)
        if any(not t.done() for t in live):  # fail closed: an unfinished check is not an allow
            self.violate("a backstop check did not finish before the session ended")

    def fail_policy(self, message: str, *, result: bool = True) -> int:
        self.emit(log.event("policy_violation", message=message))
        print(f"kraft: tool policy violated: {message}", flush=True)
        if result:
            self._write_failed(message)
        return POLICY_VIOLATION_EXIT

    def idle_ok(self, kind: str, value) -> bool:
        """Whether a line the agent wrote between turns is one it may write then: a
        `session/update` notification of a kind in `IDLE_OK`, for the session this driver
        serves. A request, a response, another kind or another session is not."""
        if kind != "json" or not isinstance(value, dict) or "id" in value:
            return False
        params = value.get("params")
        if value.get("method") != "session/update" or not isinstance(params, dict):
            return False
        update = params.get("update")
        kind = update.get("sessionUpdate") if isinstance(update, dict) else None
        return params.get("sessionId") == self._sid and isinstance(kind, str) and kind in IDLE_OK

    def unprompted(self, kind: str, value) -> None:
        """The agent wrote something between turns, which nothing it was sent called for: the
        agent's stdin is a pipe anything in its sandbox can write to, so it is ended (spec §2)."""
        what = {"stray": f"a line that is not JSON: {value!r}", "long": "a line past the limit"}
        self.violate(
            f"the agent wrote output no prompt started: {what.get(kind) or json.dumps(value)}"[:300]
        )

    def _withdraw(self, rid) -> None:
        """The agent withdrew an ask (`$/cancel_request`, seen from OpenCode): an ask already
        answered has no future."""
        fut = self._withdrawn.get(rid) if isinstance(rid, (str, int)) else None
        if fut is not None and not fut.done():
            fut.set_result(True)

    async def _answer(self, req: dict) -> None:
        params = req.get("params")
        if params is not None and not isinstance(params, dict):
            await self.send(wire.error(req["id"], wire.INVALID_REQUEST, "params must be an object"))
        elif req["method"] == "session/request_permission":
            # Not awaited: the gate's round trip can be long, and an agent may have two asks in
            # flight; the reader must keep reading.
            # The withdrawal future is made before the task: the agent's `$/cancel_request` can be
            # read before the task has taken its first step.
            rid = req["id"]
            call = (params or {}).get("toolCall")
            call = call if isinstance(call, dict) else {}
            cid = call.get("toolCallId")
            if isinstance(cid, str):
                self.ts.asked.add(cid)
            # Remembered now, in the order the agent sent it, and copied as it stands: an update
            # read while the gate decides (a rename) lands on the call, not on what was asked, so
            # the verdict covers the names decided on and `settled` sees the rename.
            self.remember(call)
            info = dict(self.ts.calls.get(cid, call) if isinstance(cid, str) else call)
            self._withdrawn[rid] = asyncio.get_running_loop().create_future()
            task = asyncio.ensure_future(self.permission(rid, params or {}, call, info))
            self._asks[rid] = task
            task.add_done_callback(
                lambda _t, rid=rid: (self._asks.pop(rid, None), self._withdrawn.pop(rid, None))
            )
        else:
            await self.send(
                wire.error(req["id"], wire.METHOD_NOT_FOUND, "kraft's client offers no such method")
            )

    # -- permission asks ---------------------------------------------------------------
    async def gate(self, *args, **kw) -> dict:
        if self.ask is None:
            from kraft.client import (
                reads,
            )  # only a launch with a policy asks: keeps the client light

            self.ask = reads.permission_request
        return await self.ask(*args, **kw)

    def remember(self, call: dict) -> None:
        """What the agent has said of a tool call so far: `name` comes with the first message."""
        cid = call.get("toolCallId")
        if isinstance(cid, str):
            known = self.ts.calls.setdefault(cid, {"toolCallId": cid})
            tools.merge(known, call, ("name", "kind", "title", "rawInput", "status", "_meta"))
            if call.get("status") == "in_progress":
                self.ts.ran[cid] = None

    def verdict(self, cid, value: str, names: tuple[str, ...] = ()) -> None:
        if isinstance(cid, str):
            self.ts.verdicts[cid] = value
            self.ts.decided_on[cid] = names

    async def decide(self, call: dict) -> tuple[bool, str]:
        """Allow this tool call? Never raises (a gate failure is a denial: fail-closed). Never
        asks the person: the backstop decides with this."""
        allow, why, _ = await self._decide(call)
        return allow, why

    async def _decide(self, call: dict, *, ask: bool = False) -> tuple[bool, str, dict]:
        """`decide`, and the gate's answer (`{}` when the gate was not asked). With `ask` the
        gate may answer that the person could decide (`askable`)."""
        spec = self.spec
        if not spec.policy:
            return True, "the launch holds no tool policy", {}
        tool = self.tool(call)
        what = tool.key or "this call"
        if not tool.names:
            if spec.allowlist:
                return (
                    False,
                    f"cannot tell which of Kraft's tools {what!r} is, and the task holds "
                    "an allowlist",
                    {},
                )
            return True, f"{what!r} maps to no Kraft tool and the task holds no allowlist", {}
        if hit := next((n for n in tool.names if n in spec.always_deny), None):
            return False, f"{hit} is always denied on this harness", {}
        raw, cid = call.get("rawInput"), call.get("toolCallId")
        try:
            got = await asyncio.wait_for(
                self.gate(
                    tool.names[0],
                    raw if isinstance(raw, dict) else {},
                    cid if isinstance(cid, str) else None,
                    also=tool.names[1:],
                    mode="enforce",
                    harness=spec.harness_id or None,
                    cli_tool=tool.key,
                    fail_closed=True,
                    **({"ask": True} if ask else {}),
                ),
                GATE_S,
            )
            behavior, message = got.get("behavior"), str(got.get("message") or "")
        except TimeoutError:
            got, behavior, message = {}, "unavailable", f"no answer in {GATE_S:g} s"
        except Exception as exc:  # noqa: BLE001 -- whatever broke, the answer is a denial
            got, behavior, message = {}, "unavailable", str(exc)
        if behavior in ("allow", "no_opinion"):
            return True, message or "the gate allows it", got
        if behavior == "deny":
            return False, message, got
        return False, f"Kraft's permission gate is {behavior}: {message}", {}

    def may_ask(self, call: dict, options: list) -> bool:
        """Could a person be asked, and answer? The switch is on, the entry allows it, the control
        channel is there and still read, the call has an id to bind the answer to, and the agent
        offers an `allow_once` to answer with."""
        control = self.control
        return bool(
            asks.ENABLED
            and self.spec.asks
            and control is not None
            and not getattr(control, "dead", False)
            and self.ts.asks.listening
            and not self.closed
            and isinstance(call.get("toolCallId"), str)
            and wire.select_option(options, ("allow_once",)) is not None
        )

    async def decide_ask(self, call: dict, options: list, rid) -> tuple[bool, str]:
        """`decide`, except a call the gate calls askable goes to the person (never the
        backstop's: it has no ask to put)."""
        text = asks.canonical(call.get("rawInput")) if self.may_ask(call, options) else None
        if text is None:
            return await self.decide(call)
        allow, why, got = await self._decide(call, ask=True)
        if allow or got.get("askable") is not True:
            return allow, why
        return await self._ask_person(call, text, why, asks.window(got.get("ask_s")), rid)

    async def _ask_person(
        self, call: dict, text: str, why: str, ask_s: float, rid
    ) -> tuple[bool, str]:
        """Put the call to the person: the `ask` frame, again every `RESEND_S`, and the answer
        or, `GRACE_S` past the time they have, a denial. Frames can be lost, so nothing else
        ends the wait but this deadline, an answer, or the ask being ended."""
        control, state = self.control, self.ts.asks
        assert control is not None
        tool = self.tool(call)
        held = state.hold(
            cid=call["toolCallId"],
            rid=rid,
            tool=tool.names[0] if tool.names else tool.key,
            names=tool.names,
            title=call.get("title"),
            text=text,
            why=why,
            ask_s=ask_s,
        )
        ending = "ended"
        try:
            deadline = asyncio.get_running_loop().time() + ask_s + asks.GRACE_S
            while not held.future.done():
                left = deadline - asyncio.get_running_loop().time()
                if left <= 0:
                    ending = "timeout"
                    return False, "nobody answered in time"
                control.emit(held.frame())
                if getattr(control, "dead", False):
                    return False, "Kraft's worker could not be reached to ask the person"
                self.emit(log.event("asking_person", id=held.id, tool=held.tool, ask_s=ask_s))
                await asyncio.wait({held.future}, timeout=min(asks.RESEND_S, left))
            return held.future.result()
        finally:
            self.end_ask(held.id, ending)

    def end_ask(self, aid: str, why: str) -> None:
        """An ask ended unanswered (`why`: withdrawn, cancelled, timeout or ended): the worker is
        told, once."""
        if (held := self.ts.asks.end(aid)) is not None and self.control is not None:
            self.control.emit({"t": "ask_end", "id": held.id, "why": why})

    async def end_asks(self, why: str) -> None:
        """Every ask still out ends, and its request is answered `cancelled` (as a pause does):
        the answers are sent before this returns."""
        waiting = [self._asks[h.rid] for h in self.ts.asks.held.values() if h.rid in self._asks]
        for held in list(self.ts.asks.held.values()):
            self.end_ask(held.id, why)
            self._withdraw(held.rid)
        if waiting:
            await asyncio.wait(waiting, timeout=GATE_S)

    async def heartbeat(self, call: dict) -> None:
        """While an ask waits, the log must not go quiet: `idle_s` kills a session whose log
        stays unwritten."""
        while True:
            await asyncio.sleep(self.spec.heartbeat_s)
            self.emit(
                log.event(
                    "heartbeat", waiting_on="gate", tool=call.get("title") or call.get("kind")
                )
            )

    async def permission(self, rid, params: dict, call: dict, info: dict) -> None:
        """Answer one ask: `call` is its `toolCall`, `info` the call as known when it was read."""
        cid = call.get("toolCallId")
        # Raced, not awaited, against the agent's withdrawal: cancelling the task instead would
        # skip every handler of a task that has not yet started, and no `cancelled` would be sent.
        beat = asyncio.ensure_future(self.heartbeat(call))
        decision = asyncio.ensure_future(self.decide_ask(info, params.get("options") or [], rid))
        withdrawn = self._withdrawn.get(rid)
        try:
            await asyncio.wait(
                {decision, *([withdrawn] if withdrawn else [])},
                return_when=asyncio.FIRST_COMPLETED,
            )
        finally:
            beat.cancel()
            if not decision.done():
                decision.cancel()  # withdrawn, or the client is ending
        if withdrawn is not None and withdrawn.done():  # withdrawn wins even if the gate answered
            for held in self.ts.asks.of_request(rid):  # (a pause or the turn's end ended it first)
                self.end_ask(held.id, "withdrawn")
            self.emit(log.event("ask_withdrawn", tool=call.get("title") or call.get("kind")))
            if isinstance(cid, str):
                self.ts.asks.discard(cid)
            self.verdict(cid, "deny")  # a call that then runs anyway is a violation
            await self.send(wire.result(rid, {"outcome": {"outcome": "cancelled"}}))
            return
        allow, why = decision.result()
        options = params.get("options") or []
        option = wire.select_option(options, ("allow_once",) if allow else ("reject_once",))
        if allow and option is None:  # only an *_always on offer: never take it
            allow, why = False, "the agent offered no allow_once option"
            option = wire.select_option(options, ("reject_once",))
        if isinstance(cid, str):
            now = (self.ts.calls.get(cid) or {}).get("rawInput")
            if allow and not self.ts.asks.accept(cid, now):  # it changed while the person decided
                allow, why = False, "the call's input changed while the person decided"
                option = wire.select_option(options, ("reject_once",))
            if not allow:
                self.ts.asks.discard(cid)
        tool = self.tool(info)
        self.verdict(cid, "allow" if allow else "deny", tool.names)
        if option and not allow:
            what = tool.names[0] if tool.names else (tool.key or "an unnamed tool")
            self.ts.turn_rejects.append((what, tool.names, why))
        outcome = (
            {"outcome": "selected", "optionId": option} if option else {"outcome": "cancelled"}
        )
        self.emit(
            log.event(
                "ask",
                tool=call.get("title") or call.get("kind"),
                kraft_tool=list(tool.names),
                reason=why,
                answer=("allow_once" if allow else "reject_once") if option else "cancelled",
            )
        )
        await self.send(wire.result(rid, {"outcome": outcome}))

    # -- the conversation --------------------------------------------------------------
    async def conversation(self) -> int:
        session = await self.handshake()
        if self.interrupted.is_set():  # a pause during the handshake: no turn is started
            self.emit(log.event("interrupted", before="prompt"))
            return INTERRUPTED_EXIT
        self._sid = session.sid
        self._handshaken = True
        if self._open:
            return await self.serve_open(session)
        return await self.serve_one(session)

    async def handshake(self) -> Session:
        """`initialize`, the session, its options; the `session` event is written."""
        from importlib.metadata import PackageNotFoundError, version

        try:
            ver = version("kraft")
        except PackageNotFoundError:
            ver = "0"
        spec = self.spec
        try:
            init = await self.request(
                "initialize", wire.initialize_params(ver), timeout=spec.handshake_timeout_s
            )
        except RpcError as exc:
            raise Fail(f"the agent refused initialize: {exc}") from exc
        agent_caps = init.get("agentCapabilities") or {}
        session_caps = agent_caps.get("sessionCapabilities") or {}
        caps = {
            "load_session": bool(agent_caps.get("loadSession")),
            "resume": "resume" in session_caps,
            "system_prompt": "systemPrompt" in session_caps,
        }
        params: dict = {"cwd": spec.cwd, "mcpServers": []}
        if caps["system_prompt"]:
            params["systemPrompt"] = wire.system_prompt(spec.context)
        sid, how, offered = await self.open_session(params, caps)
        model = await self.apply_options(sid, offered)
        await self.apply_asks(sid, offered)
        fields = {
            "session_id": sid,
            "model": model,
            "resumed": how,
            "capabilities": {**caps, "config_options": [o.get("id") for o in offered]},
        }
        self.emit(log.event("session", **fields))
        return Session(sid, caps, fields)

    async def serve_one(self, session: Session) -> int:
        """A launch that is one prompt: its turn, then the end."""
        spec = self.spec
        text = spec.prompt if session.caps["system_prompt"] else f"{spec.context}\n\n{spec.prompt}"
        self.emit(log.event("prompting"))
        got = await self.run_turn(session.sid, text)
        if isinstance(got, int):
            return got
        if got.stop != "end_turn":
            print(f"kraft: the agent's turn ended with stopReason={got.stop}", flush=True)
        return 0

    async def serve_open(self, session: Session) -> int:
        """An open agent: one prompt per `message` frame, on the one session, until the worker
        closes it. A turn that ends the driver (the exit code) writes no `turn_end`: the log
        showing no end is how the supervisor knows the turn failed."""
        assert self.control is not None
        self.control.emit({"t": "ready", "session": session.sid})
        first = True
        while True:
            frame = await self.next_message()
            if isinstance(frame, int):
                return frame
            code = await self.open_turn(session, frame, first)
            if code is not None:
                return code
            first = False

    async def next_message(self) -> dict | int:
        """The next accepted `message`, or the code the driver exits with: the worker closed it,
        a pause, the agent spoke unprompted, or the agent is gone."""
        getter = asyncio.ensure_future(self._messages.get())
        waits = [
            asyncio.ensure_future(event.wait())
            for event in (self.interrupted, self.violated, self._halt)
        ]
        try:
            await asyncio.wait({getter, *waits}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for wait in (getter, *waits):
                wait.cancel()
        if self.closed or self.terminated:
            return TERMINATED_EXIT
        if self.interrupted.is_set():
            return INTERRUPTED_EXIT
        if self.violation is not None:  # the previous result stands: no turn is running
            self._violation_logged = True
            return self.fail_policy(self.violation, result=False)
        if self.gone:
            return await self.idle_exit()
        return getter.result()

    async def idle_exit(self) -> int:
        """The agent exited between turns: the driver goes with its code."""
        assert self.proc and self.control
        try:
            await asyncio.wait_for(self.proc.wait(), self.spec.grace_s)
        except TimeoutError:
            await self.end()
        self.control.emit({"t": "gone", "why": "exit"})
        self._gone_sent = True
        return _code(await self.proc.wait())

    async def open_turn(self, session: Session, frame: dict, first: bool) -> int | None:
        """One message's turn. None: it ended and the agent stays open. An int: the driver
        exits with it."""
        assert self.control is not None
        n, spec = frame["turn"], self.spec
        self._turn_n, self._frame_cancelled = n, False
        path = frame.get("log")
        try:
            fresh = self.sink.switch(path) if isinstance(path, str) else False
        except OSError as exc:
            raise Fail(f"cannot open the turn's log {path!r}: {exc}") from exc
        # the log opens with the session line: the first turn's, written by the handshake, is in
        # the launch's own log
        if fresh or not first:
            # `cost_before`: the session's cost when the last turn ended, so the reader counts
            # this turn's own spend (`usage._stream_acp`); absent until a turn has ended with one
            base = {} if self._cost_base is None else {"cost_before": self._cost_base}
            self.emit(log.event("session", **session.fields, turn=n, continued=not first, **base))
        self.sink.release()
        self.emit(log.event("prompting"))
        text = frame["prompt"]
        if first and not session.caps["system_prompt"]:  # the context, once per process
            text = f"{spec.context}\n\n{text}"
        got = await self.run_turn(session.sid, text)
        if isinstance(got, int):
            return got
        await self.settle()
        if self.closed or self.terminated:
            return TERMINATED_EXIT
        if self.violation:  # `_run` turns it into the stop
            return 0
        if self.interrupted.is_set():
            return INTERRUPTED_EXIT
        stop = got.stop if isinstance(got.stop, str) else None
        if got.stop != "end_turn":
            print(f"kraft: the agent's turn ended with stopReason={got.stop}", flush=True)
        # The turn's last line, after every other: its calls resolved, its checks settled, any
        # policy event written. The frame follows, and the window shuts with no await between.
        self.emit(log.event(log.TURN_END, turn=n, stop=stop))
        self.control.emit({"t": "turn_end", "turn": n, "stop": stop, "code": 0})
        self._cost_base = self._costs.get(session.sid, self._cost_base)
        self.ts.reset()
        self._frame_cancelled = False
        self._turn_open = False
        return None

    async def run_turn(self, sid: str, text: str) -> Ended | int:
        """One turn: the prompt, and the prompts that continue it after a rejection. The turn
        ended with the agent's answer (`Ended`, its calls resolved), or the driver must exit
        with the code."""
        self._turning = True
        try:
            return await self._run_turn(sid, text)
        finally:
            self._turning = False

    async def _run_turn(self, sid: str, text: str) -> Ended | int:
        spec, ts = self.spec, self.ts
        while True:
            got = await self.turn(sid, text)
            if isinstance(got, int):
                return got
            await self.end_asks("ended")  # the turn is over: nobody can use an answer now
            reason = got.get("stopReason")
            ts.last_stop = reason if isinstance(reason, str) else None
            self.emit(log.event("stop", stop_reason=reason))
            if self.closed:  # ended by `close`: what the agent made of it is not the result
                return TERMINATED_EXIT
            if self._frame_cancelled:  # the worker's cancel: whatever the agent answered, it is
                reason = "cancelled"
            self.resolve_turn(reason if isinstance(reason, str) else "")
            # OpenCode ends the turn `cancelled` once Kraft rejects a tool (spec §10): the task is
            # not over, so the same session is prompted again, naming what is not available. Not
            # when the worker cancelled it: that `cancelled` is the person's.
            if reason != "cancelled" or not ts.turn_rejects or self._frame_cancelled:
                return Ended(reason)
            await self.settle()
            if self.violation:  # `run` turns it into the stop
                return 0
            if self.terminated:
                return TERMINATED_EXIT
            if self.interrupted.is_set():  # a pause is never continued past
                return INTERRUPTED_EXIT
            if self._frame_cancelled:  # a cancel arrived while the continuation was prepared
                return Ended("cancelled")
            if ts.continuations >= spec.max_continuations:
                return self.stop_after_rejections()
            ts.continuations += 1
            text = self.continuation_prompt()
            self.emit(
                log.event(
                    "continuing",
                    n=ts.continuations,
                    tools=list(dict.fromkeys(what for what, _, _ in ts.turn_rejects)),
                )
            )

    async def turn(self, sid: str, text: str) -> dict | int:
        """One `session/prompt`: the agent's answer, or the exit code of a turn that ended
        otherwise (a pause, a violation, the agent gone)."""
        self.ts.turn_rejects = []
        self._cancel_out.clear()
        self._prompting = True
        try:
            return await self._prompt(sid, text)
        finally:
            self._prompting = False
            self._cancel_req.clear()
            self._cancel_out.set()

    async def _prompt(self, sid: str, text: str) -> dict | int:
        prompt = asyncio.ensure_future(
            self.request("session/prompt", {"sessionId": sid, "prompt": wire.prompt_blocks(text)})
        )
        interrupted = asyncio.ensure_future(self.interrupted.wait())
        violated = asyncio.ensure_future(self.violated.wait())
        cancelled = asyncio.ensure_future(self._cancel_req.wait())
        await asyncio.wait(
            {prompt, interrupted, violated, cancelled}, return_when=asyncio.FIRST_COMPLETED
        )
        for wait in (interrupted, violated, cancelled):
            wait.cancel()
        if not prompt.done():  # SIGINT: a pause; a violation: the turn is cancelled, usage lands
            if self._cancel_req.is_set() and not (self.interrupted.is_set() or self.violation):
                return await self.cancel_by_frame(sid, prompt)
            code = await self.cancel(sid, prompt)
            return (
                POLICY_VIOLATION_EXIT if self.violation and not self.interrupted.is_set() else code
            )
        try:
            return prompt.result()
        except AgentGone:  # the group's SIGINT may take the agent first: still a pause
            return await self.agent_exit()
        except RpcError as exc:
            raise Fail(f"the agent refused the prompt: {exc}") from exc

    def continuation_prompt(self) -> str:
        """What the agent is told after a rejection ended its turn."""
        reasons = {what: why for what, _, why in self.ts.turn_rejects}
        names = ", ".join(reasons)
        one = len(reasons) == 1
        detail = "; ".join(f"{what}: {why}" for what, why in reasons.items())
        return (
            f"Kraft's permission gate rejected {detail}. {names} "
            f"{'is' if one else 'are'} not available in this task: continue without "
            f"{'it' if one else 'them'}. Any other call of yours that failed as declined when the "
            "turn ended was cancelled with it, not denied by Kraft's policy: it can be tried again."
        )

    def stop_after_rejections(self) -> int:
        """The continuations ran out: a failure that names the tool and the limit, never a
        `failed` result with no cause (`log.cause` reads the event)."""
        spec = self.spec
        rejected = list(dict.fromkeys(what for what, _, _ in self.ts.turn_rejects))

        def limit(names: tuple[str, ...]) -> str:
            if any(n in spec.always_deny for n in names):
                return "always_deny"
            if any(n in spec.deny_tools for n in names):
                return "deny_tools"
            return "allowed_tools" if spec.allowlist else "the task's tool policy"

        limits = list(dict.fromkeys(limit(names) for _, names, _ in self.ts.turn_rejects))
        message = (
            f"{log.REJECTION_PREFIX}{', '.join(rejected)} ({', '.join(limits)}) "
            f"{self.ts.continuations + 1} times"
        )
        self.emit(log.event("rejection_limit", message=message, tools=rejected))
        print(f"kraft: {message}", flush=True)
        self._write_failed(message)
        return POLICY_VIOLATION_EXIT  # never a clean exit; the status is the logged event's

    async def open_session(self, params: dict, caps: dict):
        """`session/new`, or on a resume `session/resume`, else `session/load`."""
        spec = self.spec
        limit = spec.handshake_timeout_s
        try:
            if not spec.resume:
                res = await self.request("session/new", params, timeout=limit)
                return res["sessionId"], None, list(res.get("configOptions") or [])
            if caps["resume"]:
                res = await self.request(
                    "session/resume", {"sessionId": spec.resume, **params}, timeout=limit
                )
                return spec.resume, "resume", list(res.get("configOptions") or [])
            if caps["load_session"]:
                self.replay = True  # history replayed before the answer is marked in the log
                try:
                    res = await self.request(
                        "session/load", {"sessionId": spec.resume, **params}, timeout=limit
                    )
                finally:
                    self.replay = False
                return spec.resume, "load", list(res.get("configOptions") or [])
        except RpcError as exc:
            raise Fail(f"the agent refused to open the session: {exc}") from exc
        raise Fail("the agent can resume neither with session/resume nor session/load")

    async def apply_options(self, sid: str, offered: list) -> str | None:
        """`session/set_config_option` for model and effort; returns the effective model."""
        for name, value in (("model", self.spec.model), ("effort", self.spec.effort)):
            if value is None:
                continue
            cid = self.spec.options.get(name)
            if cid is None:
                raise Fail(
                    f"this launch sets {name}={value!r} but the entry maps no {name!r} "
                    "under options:",
                    config=True,
                )
            await self.set_option(sid, cid, value, offered, name)
        cid = self.spec.options.get("model")
        return self.spec.model or next(
            (o.get("currentValue") for o in offered if o.get("id") == cid), None
        )

    async def set_option(self, sid: str, cid: str, value: str, offered: list, what: str) -> None:
        try:
            res = await self.request(
                "session/set_config_option",
                {"sessionId": sid, "configId": cid, "value": value},
                timeout=self.spec.handshake_timeout_s,
            )
        except RpcError as exc:
            raise Fail(
                f"the agent refused {what} {value!r} (config option {cid!r}); it offers: "
                f"{', '.join(_values(offered, cid)) or 'nothing'} ({exc})",
                config=True,
            ) from exc
        offered[:] = res.get("configOptions") or offered

    async def apply_asks(self, sid: str, offered: list) -> None:
        """`asks_everything`'s session half, new and resumed launches alike (its env half is the
        spawn env)."""
        spec = self.spec
        for cid, value in spec.asks_config.items():
            await self.set_option(sid, cid, value, offered, "asks_everything")
        if spec.asks_mode is not None:
            if any(o.get("id") == "mode" for o in offered):
                await self.set_option(sid, "mode", spec.asks_mode, offered, "asks_everything mode")
            else:
                try:
                    await self.request(
                        "session/set_mode",
                        {"sessionId": sid, "modeId": spec.asks_mode},
                        timeout=spec.handshake_timeout_s,
                    )
                except RpcError as exc:
                    raise Fail(
                        f"the agent refused asks_everything mode {spec.asks_mode!r}: {exc}",
                        config=True,
                    ) from exc
        if spec.agent_env or spec.asks_config or spec.asks_mode is not None:
            self.emit(
                log.event(
                    "asks_everything",
                    env=sorted(spec.agent_env),
                    config=spec.asks_config,
                    mode=spec.asks_mode,
                )
            )

    async def ask_to_cancel(self, sid: str, prompt) -> dict | None:
        """`session/cancel`, then the turn's answer (its usage) if it comes in time: None when
        it does not (`cancel_timeout` is logged), or when the agent is gone."""
        await self.notify("session/cancel", {"sessionId": sid})
        await self.end_asks("cancelled")
        # ACP: after `session/cancel` the client answers every pending ask `cancelled`, or an
        # agent that waits on them never ends the turn and its usage never lands.
        for fut in self._withdrawn.values():
            if not fut.done():
                fut.set_result(True)
        try:
            return await asyncio.wait_for(prompt, self.spec.cancel_wait_s)
        except TimeoutError:
            self.emit(log.event("cancel_timeout", waited_s=self.spec.cancel_wait_s))
        except (AgentGone, RpcError):
            pass
        return None

    async def cancel(self, sid: str, prompt) -> int:
        """A pause: the turn is cancelled and the driver exits."""
        result = await self.ask_to_cancel(sid, prompt)
        if result is not None:
            self.emit(log.event("stop", stop_reason=result.get("stopReason")))
        return INTERRUPTED_EXIT

    async def cancel_by_frame(self, sid: str, prompt) -> dict | int:
        """The worker cancelled the turn (`cancel{turn}`): the agent's answer, as the turn's own,
        and it stays open (`run_turn` ends the turn `cancelled`). An agent that does not answer in
        time is ended, as a pause ends it: closing is the plain answer to a turn that will not
        stop, and a late answer after it would be idle output."""
        result = await self.ask_to_cancel(sid, prompt)
        if result is not None:
            self._frame_cancelled = True
            return result
        if self.gone:  # it went rather than answered: the one-shot's reading of that
            return await self.agent_exit()
        return INTERRUPTED_EXIT

    async def cancel_in_flight(self) -> None:
        """A `close` or SIGTERM arriving while a cancel is out waits for the agent's answer, so the
        turn's usage lands before the agent is ended; bounded, as the answer's own wait is.
        The extra second is the slack past `ask_to_cancel`'s own `cancel_wait_s` wait, which the
        prompt's end (clearing `_cancel_out`) follows by a moment: a shorter bound would give up
        on an answer that is already coming."""
        if self._prompting and (self._cancel_req.is_set() or self.interrupted.is_set()):
            with suppress(TimeoutError):
                await asyncio.wait_for(self._cancel_out.wait(), self.spec.cancel_wait_s + 1.0)

    async def agent_exit(self) -> int:
        assert self.proc
        try:  # EOF means it is exiting; a failed pump leaves it running, so end it after the grace
            await asyncio.wait_for(self.proc.wait(), self.spec.grace_s)
        except TimeoutError:
            await self.end()  # terminate, then kill: an agent that ignores SIGTERM must not hang us
        rc = _code(await self.proc.wait())
        # Whatever the agent exits with, a signal sent to Kraft's group is why: SIGTERM is a stop,
        # SIGINT a pause, and a pause is never a failed result.
        if self.terminated:
            return TERMINATED_EXIT
        if self.interrupted.is_set():
            return INTERRUPTED_EXIT
        if rc == 0:
            raise Fail("the agent exited before answering the prompt")
        self.emit(log.event("error", message=f"the agent exited with code {rc} mid-turn"))
        return rc

    # -- ending ------------------------------------------------------------------------
    async def end(self) -> None:
        proc = self.proc
        if proc is None or proc.returncode is not None:
            return
        with suppress(Exception):
            assert proc.stdin
            proc.stdin.close()
        try:
            await asyncio.wait_for(proc.wait(), self.spec.grace_s)
            return
        except TimeoutError:
            pass
        with suppress(ProcessLookupError):
            proc.terminate()
        try:
            await asyncio.wait_for(proc.wait(), 2)
        except TimeoutError:
            with suppress(ProcessLookupError):
                proc.kill()
            await proc.wait()

    def fail(self, message: str, *, config: bool = False) -> int:
        """The client's own failure: the result file (only if the agent wrote none), the log."""
        self.emit(log.event("config_error" if config else "error", message=message))
        print(f"kraft: {message}", flush=True)
        self._write_failed(message)
        return CONFIG_ERROR_EXIT if config else 1

    def _write_failed(self, message: str) -> None:
        path = Path(self.spec.result_path)
        # Kraft pre-creates an empty result file at session start: empty is as good as absent.
        with suppress(OSError):
            if path.exists() and path.stat().st_size > 0:
                return
            # The folder is the sandbox's to write, and this client runs on the host: a link the
            # agent planted at the temp name is removed, never followed (O_EXCL refuses one that
            # reappears in between).
            tmp = path.with_name(f".{path.name}.acp")
            tmp.unlink(missing_ok=True)
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            with os.fdopen(fd, "w") as out:
                out.write(json.dumps({"status": "failed", "error": message}))
            os.replace(tmp, path)

    async def run(self) -> int:
        """The launch, reported on the control channel when there is one: `hello` first and
        `turn_end` last, after everything else (the result file, a violation's exit code)."""
        control = self.control
        if control is None:
            return await self._run()
        control.emit({"t": "hello", "v": 1, "pid": os.getpid()})
        watcher = asyncio.ensure_future(self._watch_control(control))
        try:
            code = await self._run()
        finally:
            watcher.cancel()
        if not self._open:
            control.emit({"t": "turn_end", "turn": 1, "stop": self.ts.last_stop, "code": code})
        elif self.violation is not None and not self._gone_sent:
            control.emit({"t": "gone", "why": "violation"})
        await control.aclose()
        return code

    async def _watch_control(self, control: DriverChannel) -> None:
        """The worker's frames, each to its handler (`_frame_handlers`); a frame with none is
        logged as ignored. EOF is `close` for an open agent (`spec.open`) and nothing for a
        one-shot launch: there it means the worker went away, and the next worker adopts a launch
        that must finish its prompt."""
        handlers = self._frame_handlers(control)
        async for frame in control.frames():
            kind = frame.get("t")
            handler = handlers.get(kind) if isinstance(kind, str) else None
            if handler is None:
                self.note(log.event("control_ignored", frame=str(kind)))
            elif await handler(frame):
                return
        self.ts.asks.deafen()  # nobody reads our asks now: those in flight are denied
        if self.spec.open:
            await self._close(control)

    def _frame_handlers(self, control: DriverChannel) -> dict:
        """Frame type -> an async handler taking the frame; True stops the watching. The one
        place a frame type is added."""

        async def close(_frame: dict) -> bool:
            await self._close(control)
            return True

        async def message(frame: dict) -> bool:
            turn, prompt = frame.get("turn"), frame.get("prompt")
            if (
                self._turn_open
                or not isinstance(turn, int)
                or isinstance(turn, bool)
                or not isinstance(prompt, str)
            ):  # a turn is running (or it is no message): never queued
                self.note(log.event("control_ignored", frame="message"))
            else:
                self._turn_open = True
                self._messages.put_nowait(frame)
            return False

        async def cancel(frame: dict) -> bool:
            turn = frame.get("turn")
            live = (
                self._turn_open
                and isinstance(turn, int)
                and not isinstance(turn, bool)
                and turn == self._turn_n
            )
            if live and self._prompting:
                self._cancel_req.set()
            elif live and self._turning:
                # between a turn's prompts (a rejection's continuation is next): the cancel is
                # latched, and `run_turn` ends the turn `cancelled` instead of prompting again
                self._frame_cancelled = True
            else:  # not the live turn, or no prompt of it is left: nothing to cancel
                self.note(log.event("control_ignored", frame="cancel"))
            return False

        async def answer(frame: dict) -> bool:
            if self.ts.asks.answer(frame) is None:  # late, repeated or not ours
                self.note(log.event("control_ignored", frame="answer"))
            return False

        return {
            "close": close,
            "answer": answer,
            **({"message": message, "cancel": cancel} if self._open else {}),
        }

    async def _close(self, control: DriverChannel) -> None:
        self.closed = self.terminated = True
        await self.cancel_in_flight()
        self._halt.set()
        control.emit({"t": "gone", "why": "close"})
        self._gone_sent = True
        await self.end()

    async def _run(self) -> int:
        self.emit(log.event("starting", agent=self.spec.logged_agent_argv or self.spec.agent_argv))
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
                with suppress(OSError):
                    Path(self.spec.started_marker).write_text("1")
            # the client's own environment, plus the entry's asking switch, for the agent only
            env = {**os.environ, **self.spec.agent_env, CLIENT_ENV: "1"}
            self.proc = await asyncio.create_subprocess_exec(
                *self.spec.agent_argv,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
                limit=self.spec.line_limit,
            )
        except OSError as exc:
            return self.fail(
                f"cannot start the agent {self.spec.agent_argv[0]!r}: {exc}", config=True
            )
        if self.closed:
            # A `close` read while the agent was spawning found no process to end.
            await self.end()
            return TERMINATED_EXIT
        loop = asyncio.get_running_loop()
        loop.add_signal_handler(signal.SIGINT, self.interrupted.set)
        loop.add_signal_handler(signal.SIGTERM, self.on_term)
        pumps = [asyncio.ensure_future(self.pump()), asyncio.ensure_future(self._stderr())]
        try:
            code = await self.conversation()
        except Fail as exc:
            code = self.fail(str(exc), config=exc.config)
        except AgentGone:
            try:
                code = await self.agent_exit()
            except Fail as exc:
                code = self.fail(str(exc), config=exc.config)
        except Exception as exc:  # noqa: BLE001 -- a bug here is still a failed result file
            code = self.fail(f"the client failed: {exc!r}")
        finally:
            await self.end_asks("ended")
            for task in list(self._asks.values()):
                task.cancel()
            self.resolve_turn(None)  # a turn that never answered: what it left running is checked
            await self.settle()
            await self.end()
            # The agent is gone: what it wrote last (a crash's traceback) may still be buffered.
            _, rest = await asyncio.wait(pumps, timeout=PUMP_DRAIN_S)
            for pump in rest:
                pump.cancel()
            # what was held between turns (a crash's traceback, an idle close's last words) has no
            # next turn to open: it goes into the log this driver ends in
            self.sink.release()
        if self.violation is not None and not self._violation_logged:
            if code in (INTERRUPTED_EXIT, TERMINATED_EXIT):
                # a pause or a stop keeps its code, but the violation is still on record
                self.emit(log.event("policy_violation", message=self.violation))
            else:
                code = self.fail_policy(self.violation)  # never a clean exit, whatever else
        return code

    def on_term(self) -> None:
        """SIGTERM is forwarded; the conversation then sees the agent go and exits with its code."""
        self.terminated = True
        if self.proc is not None and self.proc.returncode is None:
            if (
                self._open
                and self._prompting
                and (self._cancel_req.is_set() or self.interrupted.is_set())
            ):
                # a cancel is out on an open agent: its answer carries the turn's usage, so the
                # agent is terminated once it is in, or when the wait for it is over. A one-shot
                # launch terminates at once, as it always did.
                self._term_after_cancel = asyncio.ensure_future(self._terminate_after_cancel())
            else:
                with suppress(ProcessLookupError):
                    self.proc.terminate()

    async def _terminate_after_cancel(self) -> None:
        await self.cancel_in_flight()
        if self.proc is not None and self.proc.returncode is None:
            with suppress(ProcessLookupError):
                self.proc.terminate()


async def _launch(spec: LaunchSpec) -> int:
    if spec.protocol == "claude-stream-json":
        from kraft.acp import claude_driver  # imports this module: not at the top

        return await claude_driver.launch(spec)
    control = await open_from_env()  # first: it removes the control variable from `os.environ`
    return await Client(spec, sys.stdout, control=control).run()


def main(spec_path: str) -> int:
    spec = LaunchSpec.model_validate_json(Path(spec_path).read_text())
    return asyncio.run(_launch(spec))
