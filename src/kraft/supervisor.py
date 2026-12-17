"""An open agent's supervisor: one task per agent that lives between turns.

`_run_task` launches the agent's driver and hands the launch over (`adapters.subprocess`, when
it is given an `OpenSpec`). From then on the supervisor owns the process: it sends each turn's
message, decides when the turn ended, closes the agent when it idles or dies, and tears it down.
It lives in `_registry`, never in the walk's task registry: cancelling a walk task must not end
an agent that outlives its turn.

**The log decides.** A turn ends when its own log says so (`usage.Reader.turn_end`). The
driver's control frames only wake the loop early: a lost frame, a silent channel (a
`Subscription` is told nothing when its connection drops) or a driver that never answers are all
handled by the poll, which looks at the log, the process and the clocks every `POLL_S`.

**Shutdown.** While the server is stopping the supervisor neither settles a turn nor deletes
its record: the stop kills the agents' groups and the next start settles what they left
(`open_agents.kill_all_at_startup`). `stop_all` joins every supervisor before the database
closes.

The timers are module constants read at call time, so a test patches them here."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from kraft import asks as _asks
from kraft import caps, events, open_agents, store
from kraft import usage as _usage
from kraft.acp.spec import LaunchSpec
from kraft.adapters import subprocess as _sp
from kraft.remote import protocol
from kraft.vocab import LIVE, EscalationEvent, SessionStatus

if TYPE_CHECKING:
    from kraft.adapters.launched import Launched
    from kraft.remote.local_link import Subscription

logger = logging.getLogger(__name__)

#: An open agent that has been idle this long is closed. Fixed, not configurable.
IDLE_CLOSE_S = 900.0
#: How often the loop looks at the log, the process and the clocks when no frame woke it.
POLL_S = 0.5
#: A turn whose log shows no session line within this long failed to start (a lost message).
#: Turn 1 of an ACP launch is given its handshake's timeout on top (`Turn.handshake_s`).
START_WAIT_S = 60.0
#: How often a running turn's log is folded into the live usage on its row.
PROGRESS_S = 5.0
#: Slack on top of one wind-down's own bounds (`soft_close_s`) for the database writes and the
#: scheduler.
WIND_DOWN_SLACK_S = 5.0
#: How long `_ask_to_leave` gives the `close` frame to be sent.
CLOSE_SEND_S = 1.0
#: How long `stop_watcher` may wait for the watcher thread.
WATCHER_JOIN_S = 2.0
#: How long a `close` frame is given to end the agent before its group is signalled.
CLOSE_FRAME_S = 2.0
#: How long the driver gives an agent to answer `session/cancel` (`LaunchSpec.cancel_wait_s`),
#: and the slack `cancel_turn` adds for the log to show the turn's end after it. The supervisor
#: holds no launch spec, so this is the class default: a launch built with another `cancel_wait_s`
#: must change this in step, or `cancel_turn` closes the agent before the driver gives up.
CANCEL_WAIT_S = LaunchSpec.model_fields["cancel_wait_s"].default
CANCEL_SLACK_S = 2.0

STARTING, TURN, IDLE, CLOSING, CLOSED = "starting", "turn", "idle", "closing", "closed"

#: Why a close began, as the supervisor's own reasons name it.
BY_DOOR = "close"
#: The supervisor's own reasons that show in the chat as a divider, by the `reason` the
#: `open_agent_closed` event carries. The rest (a door's close, a self-retry, a turn that never
#: began, an error) have a divider of their own, or the failed turn says it.
CLOSED_AS = {"idle": "idle", "watchdog": "watchdog", "job": "job", "exit": "exit", "gone": "exit"}


@dataclass(frozen=True)
class OpenSpec:
    """What `_run_task` needs to open an agent: the record's fixed fields, and the first prompt
    (the driver's own, which a launch carries nowhere else)."""

    thread: int
    job_ref: str
    policy_hash: str
    harness: str
    prompt: str


@dataclass(eq=False)
class Turn:
    """One turn the supervisor is watching: its row, its log from `offset`, and its clocks."""

    sid: str
    log: Path
    offset: int
    time_cap: caps.Deadline | None
    idle_s: float | None
    #: The newest event of the item when the turn began: a self-retry the turn asks for is one
    #: after it (`store.agents.end_turn`).
    cursor: int = 0
    began: float = field(default_factory=time.monotonic)
    #: The result status once the turn is over; set once, whatever ended it.
    done: asyncio.Future = field(default_factory=lambda: asyncio.get_running_loop().create_future())
    #: Where the log was last scanned to: the end of its last whole line with no end of the
    #: turn among those read. The next look starts here, so each line is read once.
    scanned: int = 0
    #: Whether the log shows the agent's session line yet.
    started: bool = False
    #: How much longer than `START_WAIT_S` the session line may take. Turn 1 of an ACP launch
    #: is given one handshake request's timeout (`LaunchSpec.handshake_timeout_s`): its line is
    #: written once the agent has answered `initialize` and opened its session, which a first
    #: start (an `npx` download) can take minutes over. That covers one slow request, such as a
    #: first-run download on `initialize`, not every request of the handshake at its limit. Every
    #: later turn's line is written when its message arrives, so `START_WAIT_S` alone is a lost
    #: message's bound.
    handshake_s: float = 0.0
    seen: dict = field(default_factory=dict)
    usage_offset: int = 0
    next_progress: float = 0.0
    last_size: int = 0
    active_at: float = field(default_factory=lambda: caps.monotonic())


AgentLeftForStop = open_agents.AgentLeftForStop

_registry: dict[str, Supervisor] = {}


def get(work_item_id: str) -> Supervisor | None:
    return _registry.get(work_item_id)


def owns(work_item_id: str, launch_session_id: str) -> bool:
    """Whether a supervisor holds the launch `launch_session_id` of the item."""
    sup = _registry.get(work_item_id)
    return sup is not None and sup.launch.session_id == launch_session_id


async def stop_all() -> None:
    """Cancel every supervisor and wait for each to leave: before the database closes. Each
    one, seeing the server stopping, settles and deletes nothing."""
    tasks = [s.task for s in _registry.values() if s.task is not None]
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


class Supervisor:
    def __init__(self, launch: Launched, rec, link, ref: str, sub: Subscription | None, db):
        self.launch, self.rec, self.link, self.ref, self.sub, self.db = (
            launch,
            rec,
            link,
            ref,
            sub,
            db,
        )
        self.wid = launch.work_item_id
        self.state = STARTING
        self.turn: Turn | None = None
        self.turns = 0
        self.idle_since = time.monotonic()
        self.wake = asyncio.Event()
        #: How many times the loop has looked: a test waits for the look it provoked.
        self.ticks = 0
        #: Facts a frame carried; nothing is ever required of one.
        self.pid: int | None = None
        self.gone_why: str | None = None
        self.close_reason: str | None = None
        #: Set once the agent is gone and the record can go (`clean`), or the supervisor left.
        self.closed = asyncio.Event()
        self.clean = False
        self.left_for_stop = False
        self.task: asyncio.Task | None = None
        self._pump_task: asyncio.Task | None = None
        self._reader = _usage.READERS[launch.reader] if launch.reader else None

    # -- the registry and the tasks -----------------------------------------------------
    def start(self) -> None:
        _registry[self.wid] = self
        loop = asyncio.get_running_loop()
        if self.sub is not None:
            self._pump_task = loop.create_task(self._pump())
        self.task = loop.create_task(self._run())

    async def _pump(self) -> None:
        """Fold the driver's frames into facts and wake the loop. A frame that never comes is
        no loss: the poll finds what it would have said."""
        assert self.sub is not None
        async for frame in self.sub:
            body = frame.get("body")
            body = body if isinstance(body, dict) else {}
            kind = body.get("t")
            if kind == "hello" and isinstance(body.get("pid"), int):
                self.pid = body["pid"]
            elif kind == "gone":
                self.gone_why = str(body.get("why") or "gone")
            elif kind in ("ask", "ask_end"):
                await _asks.feed(self.wid, body)  # the item's desk, if it has one
            self.wake.set()  # whatever it said, and a gap in `seq` too: the poll does the rest

    # -- turns --------------------------------------------------------------------------
    async def begin_turn(
        self,
        sid: str,
        log: Path,
        prompt: str,
        *,
        time_cap: caps.Deadline | None = None,
        idle_s: float | None = None,
        cursor: int | None = None,
    ) -> Turn:
        """Send a turn's message and start watching its log. The turn is registered before the
        send: a send that fails, or a message the driver never gets, ends the turn and the
        agent through the loop. `cursor`: the item's newest event as the turn began, which
        its caller already read; read here when it is not given."""
        if self.state not in (STARTING, IDLE):
            raise RuntimeError(f"an open agent in state {self.state} cannot start a turn")
        try:
            offset = log.stat().st_size
        except OSError:
            offset = 0
        if cursor is None:
            cursor = self.db.read(lambda c: events.last_seq(c, self.wid))
        spec = self.launch.agent
        first_acp = self.turns == 0 and getattr(spec, "protocol", None) == "acp"
        turn = Turn(
            sid,
            log,
            offset,
            time_cap,
            idle_s,
            cursor=cursor,
            usage_offset=offset,
            scanned=offset,
            handshake_s=spec.handshake_timeout_s if first_acp else 0.0,
        )
        # The agent is idle, so nothing is writing it: the result file is this turn's alone.
        # Left as it is, a turn that logs its end but writes none would settle on the last turn's.
        with contextlib.suppress(OSError):
            if self.launch.result_path.exists():
                self.launch.result_path.write_text("")
        self.turns += 1
        self.turn, self.state = turn, TURN
        self.wake.set()
        frame = {"t": "message", "turn": self.turns, "log": str(log), "prompt": prompt}
        try:
            sent = await self.link.send(self.ref, frame)
        except (protocol.Closed, OSError) as exc:
            self._fail(turn, f"the message could not be sent: {exc}", "send")
        else:
            if not sent.ok:
                self._fail(turn, f"the message was not accepted ({sent.why})", "send")
        return turn

    async def cancel_turn(self) -> bool:
        """End the live turn and keep the agent: a `cancel` frame, then the turn's end in its log
        (the loop settles it as any turn). Whether the agent is still open afterwards. A driver
        that does not end the turn in `CANCEL_WAIT_S` plus the slack is closed (`cancel_timeout`),
        as is one the frame could not be sent to. Never signals the group: the driver cancels the
        turn itself, and a signal would end the agent as a Pause does."""
        turn = self.turn
        if turn is None or self.state != TURN:
            return False
        frame = {"t": "cancel", "turn": self.turns}
        try:
            sent = await self.link.send(self.ref, frame, timeout=CLOSE_SEND_S)
            ok = sent.ok
        except (protocol.Closed, OSError):
            ok = False
        if ok:
            await asyncio.wait({turn.done}, timeout=CANCEL_WAIT_S + CANCEL_SLACK_S)
        if not turn.done.done():
            self.request_close("cancel_timeout")
        return turn.done.done() and self.state == IDLE

    def _fail(self, turn: Turn, why: str, reason: str) -> None:
        with_log = f"\nkraft: failed: {why}\n"
        try:
            _sp._append(turn.log, with_log)
        except OSError:
            logger.exception("open agent %s: could not note %r in the log", self.wid, why)
        self.request_close(reason)

    def request_close(self, reason: str) -> None:
        if self.close_reason is None:
            self.close_reason = reason
        self.wake.set()

    # -- the loop -----------------------------------------------------------------------
    async def _wait(self) -> None:
        try:
            await asyncio.wait_for(self.wake.wait(), POLL_S)
        except TimeoutError:
            pass
        self.wake.clear()

    async def _run(self) -> None:
        try:
            reason = None
            while reason is None:
                await self._wait()
                if _sp.server_is_stopping():
                    return self._leave_for_stop()
                reason = await self._check()
                self.ticks += 1
            self.request_close(reason)
            await self._note_closed(reason)
            # One close per item: a door that arrives meanwhile joins this task.
            open_agents.begin_close(self.db, self.wid)
            await self._wind_down()
        except asyncio.CancelledError:
            self._leave_for_stop()
            raise
        except Exception:
            logger.exception("open agent %s: the supervisor failed", self.wid)
            self.request_close("error")
            try:
                await self._wind_down()
            except Exception:
                logger.exception("open agent %s: could not be closed after a failure", self.wid)
        finally:
            await self._finish()

    async def _note_closed(self, reason: str) -> None:
        """The chat's divider for a close the agent's own life caused. It is the event that says
        so, written before the wind-down: a failure to write it must not keep the agent open."""
        as_ = CLOSED_AS.get(reason)
        if as_ is None:
            return
        try:
            await self.db.write(
                lambda c: events.append(
                    c, self.wid, EscalationEvent.OPEN_AGENT_CLOSED, {"reason": as_}
                )
            )
        except Exception:
            logger.exception("open agent %s: could not note that it closed (%s)", self.wid, as_)

    def _leave_for_stop(self) -> None:
        """Leave the turn unsettled. The walk waiting on it is cancelled only when the server is
        stopping, as a stop cancels walks; any other leaver (a cancelled supervisor) fails it
        in `_finish`, so the walk never sees a cancel it was not sent."""
        self.left_for_stop = True
        turn = self.turn
        if turn is not None and not turn.done.done() and _sp.server_is_stopping():
            turn.done.cancel()

    async def _finish(self) -> None:
        self.state = CLOSED
        turn = self.turn
        if turn is not None and not turn.done.done() and not _sp.server_is_stopping():
            # Whatever ended the supervisor without settling its turn (a wind-down that raised):
            # a walk waiting on it must not wait for ever.
            turn.done.set_result("failed")
        if _registry.get(self.wid) is self:
            del _registry[self.wid]
        _asks.close_desk(self.wid, self.launch.session_id)  # its timers end with its run
        self.link.forget(self.ref)
        if self._pump_task is not None:
            self._pump_task.cancel()
        if self.sub is not None:
            await self.sub.aclose()
        self.closed.set()

    async def _check(self) -> str | None:
        """Why the agent should close now, or None. In order: a close asked for; the agent said
        it is gone; its process or sandbox is gone; then the turn (its end, its caps) or the
        idle clock."""
        if self.close_reason is not None:
            return self.close_reason
        if self.gone_why is not None:
            return "gone"
        if self.launch.proc.poll() is not None or not await self.launch.alive():
            return "exit"
        if self.state == TURN and self.turn is not None:
            return await self._check_turn(self.turn)
        if self.state == IDLE and time.monotonic() - self.idle_since >= IDLE_CLOSE_S:
            # The record decides, not `state`: a delivery that committed a moment ago has a turn
            # the loop has not been told of, and it wins.
            if await self.db.write(
                lambda c: store.agents.mark_closing(c, self.wid, idle_only=True)
            ):
                return "idle"
        return None

    async def _check_turn(self, turn: Turn) -> str | None:
        reader = self._reader
        if reader is not None:
            end, turn.scanned = await asyncio.to_thread(reader.turn_scan, turn.log, turn.scanned)
            if end is not None:
                return await self._end_turn(turn)
            if not turn.started:
                turn.started = (await asyncio.to_thread(reader.session_id, turn.log)) is not None
        wait = START_WAIT_S + turn.handshake_s
        if time.monotonic() - turn.began >= wait and not turn.started:
            why = f"the agent wrote no session line in {wait:g} s: the turn never began"
            self._fail(turn, why, "start")
            return "start"
        if turn.time_cap is not None and caps.monotonic() >= turn.time_cap.at:
            self.launch.capped, self.launch.hit = True, turn.time_cap.hit
            return "watchdog"
        if time.monotonic() >= turn.next_progress:
            turn.next_progress = time.monotonic() + PROGRESS_S
            await self._tick(turn)
            if turn.idle_s is not None:
                try:
                    size = turn.log.stat().st_size
                except OSError:
                    size = turn.last_size
                if size > turn.last_size:
                    turn.last_size, turn.active_at = size, caps.monotonic()
                elif caps.monotonic() - turn.active_at >= turn.idle_s:
                    self.launch.capped = True
                    self.launch.hit = caps.Hit(
                        self.launch.hook_point, "idle_minutes", _sp.IDLE_MINUTES, 0.0
                    )
                    return "watchdog"
        return None

    async def _tick(self, turn: Turn) -> None:
        """One usage tick, as `_run_task`'s poll loop does it: new lines folded in, the running
        total on the row. A bad line must not end the supervisor."""
        try:
            turn.usage_offset, live = _sp._progress_usage(
                turn.log, turn.usage_offset, turn.seen, self.launch.reader
            )
            if live is not None:
                await self.db.write(
                    lambda c: store.session_progress(c, turn.sid, live, work_item_id=self.wid)
                )
        except Exception:
            logger.exception("open agent %s: usage progress tick failed for %s", self.wid, turn.sid)

    async def _end_turn(self, turn: Turn) -> str | None:
        """The turn's log says it ended. Publish what it left, settle its row from its result
        file, and go idle; the reason to close, when the turn left a job running."""
        launch = self.launch
        await launch.turn_end_sync()
        status = await launch.finish_turn(turn.sid, turn.log, returncode=0)
        jobs = self._reader.unfinished_jobs(turn.log) if self._reader is not None else []
        # One write: the turn is cleared, and the agent is closing when the turn left a job or
        # asked for a retry, so no message is delivered to an agent that is about to close.
        closing = await self.db.write(
            lambda c: store.agents.end_turn(c, self.wid, retry_since=turn.cursor, job=bool(jobs))
        )
        self.turn, self.state = None, IDLE
        self.idle_since = time.monotonic()
        if not turn.done.done():
            turn.done.set_result(status)
        return closing

    # -- closing ------------------------------------------------------------------------
    async def _wind_down(self) -> None:
        """End the agent: tell it, tear it down, settle the turn it was in, and confirm that
        nothing of it is left. Never settles or deletes while the server stops."""
        if _sp.server_is_stopping():
            return self._leave_for_stop()
        self.state = CLOSING
        launch, turn = self.launch, self.turn
        await self.db.write(lambda c: store.agents.mark_closing(c, self.wid))
        await self._ask_to_leave()
        await asyncio.to_thread(launch.stop_watcher)
        await launch.teardown(
            cancelled=False,
            turn_sid=turn.sid if turn else None,
            turn_log=turn.log if turn else None,
        )
        if _sp.server_is_stopping():
            return self._leave_for_stop()
        if turn is not None:
            await self._settle(turn)
        await self.settle_unwatched_turn()
        deadline = time.monotonic() + open_agents.GONE_WAIT_S
        while await open_agents._members_left(self.rec, killed=True):
            if time.monotonic() >= deadline:
                logger.warning("open agent %s: something of it is still running", self.wid)
                return  # `_finish` sets `closed`, last
            await asyncio.sleep(open_agents._POLL_S)
        self.clean = True

    async def _ask_to_leave(self) -> None:
        """A `close` frame, and a moment for the agent to go by itself; the group is signalled
        after, whether it did or not."""
        try:
            await self.link.send(self.ref, {"t": "close"}, timeout=CLOSE_SEND_S)
        except (protocol.Closed, OSError):
            return
        deadline = time.monotonic() + CLOSE_FRAME_S
        while self.launch.proc.poll() is None and time.monotonic() < deadline:
            await asyncio.sleep(0.05)

    async def settle_unwatched_turn(
        self, why: str = "the agent closed before the turn began"
    ) -> None:
        """A turn row the record names that no `Turn` is watching: a delivery committed it and
        the close came before `begin_turn` registered it, or `begin_turn` could not. It never
        ran, so it is failed, as any turn a close ends is, and the record's turn is cleared."""

        def settle(c) -> None:
            rec = store.agents.get(c, self.wid)
            sid = rec.current_turn_sid if rec is not None else None
            if sid is None or (self.turn is not None and self.turn.sid == sid):
                return
            if store.session_status(c, sid, work_item_id=self.wid) in LIVE:
                store.session_exited(
                    c, sid, SessionStatus.FAILED, work_item_id=self.wid, reason=why
                )
            store.agents.clear_turn(c, self.wid)

        await self.db.write(settle)

    async def _settle(self, turn: Turn) -> None:
        """The turn the agent was in when it closed. If its log shows it ended, that is its
        status; otherwise it did not finish, whatever the process's exit code says."""
        code = self.launch.proc.returncode
        reader = self._reader
        # From the turn's start, not `scanned`: a close during turn end finds the cursor already
        # past the end line, and must still see that the turn finished.
        ended = reader is not None and reader.turn_end(turn.log, turn.offset) is not None
        if not ended:
            # Never a success, whatever the agent exits with or an earlier turn left in the
            # thread's shared result file.
            code = code or 1
            with contextlib.suppress(OSError):
                self.launch.result_path.write_text("")
        status = await self.launch.finish_turn(turn.sid, turn.log, returncode=code or 0)
        await self.db.write(lambda c: store.agents.clear_turn(c, self.wid))
        self.turn = None
        if not turn.done.done():
            turn.done.set_result(status)


def soft_close_s(sup: Supervisor) -> float:
    """How long the closer gives a supervisor's own close: one wind-down's bounds (the frame
    sent, the agent given `CLOSE_FRAME_S` to go, the watcher joined, the group killed with its
    grace, then up to `GONE_WAIT_S` for the last member to leave) and `WIND_DOWN_SLACK_S`. Read
    at call time, so a patched bound moves it."""
    return (
        CLOSE_SEND_S
        + CLOSE_FRAME_S
        + WATCHER_JOIN_S
        + sup.launch.group_kill_grace
        + open_agents.GONE_WAIT_S
        + WIND_DOWN_SLACK_S
    )


class SupervisorCloser(open_agents.KeyCloser):
    """The closer a running server installs: the agent's own supervisor first, the record's
    launch key for an agent with none (one that survived nothing) or one that does not answer.
    While the server stops it closes nothing: the stop's own kill ends every open agent, with
    or without a supervisor, and the record stays for the next start to settle."""

    async def close(self, rec) -> None:
        if _sp.server_is_stopping():
            # The supervisor may have left for the stop already and dropped out of the
            # registry; the key close below would then delete a record the next start settles.
            raise open_agents.AgentLeftForStop("the server is stopping")
        sup = _registry.get(rec.work_item_id)
        if sup is None or sup.launch.session_id != rec.launch_session_id:
            return await super().close(rec)
        sup.request_close(BY_DOOR)
        try:
            await asyncio.wait_for(sup.closed.wait(), soft_close_s(sup))
        except TimeoutError:
            return await super().close(rec)
        if sup.left_for_stop:
            raise open_agents.AgentLeftForStop("the server is stopping")
        if sup.clean and not await open_agents._members_left(rec, killed=True):
            return
        await super().close(rec)
