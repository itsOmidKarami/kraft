"""The server's half of asking the person (agent chat, part 5).

The driver puts a call to the person with an `ask` frame (`kraft.acp.asks`); a `Desk` is where
that frame is read. One desk serves one launch's frames, keyed by its work item. It records the
ask (`store.asks`), times it, and sends the person's answer back as an `answer` frame.

Nothing here lets an agent raise an ask of its own: the permission gate only says a call is
askable and writes nothing. A row exists only because a frame came from the driver's own pipe,
and the desk asks the policy again before it records one, so a driver that is wrong cannot put
a denied tool to a person.

The switch is `kraft.acp.asks.ENABLED`, the driver's, read here at every use: one constant for
both halves."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from typing import NamedTuple

from kraft import ids, store
from kraft.acp import asks as driver
from kraft.remote import protocol
from kraft.store import asks as rows
from kraft.vocab import LIVE

logger = logging.getLogger(__name__)

#: `(work_item_id, turn_session_id, tool, also, input) -> bool`: does the policy still call this
#: call askable? Installed at startup, from the permission gate.
Classify = Callable[[str, str, str, list[str], dict], Awaitable[bool]]

_classify: Classify | None = None
_desks: dict[str, Desk] = {}

#: What the driver's `ask_end` says ended the ask, as who decided.
_ENDED_BY = {
    "withdrawn": rows.WITHDRAWN,
    "cancelled": rows.STOP,
    "timeout": rows.TIMEOUT,
    "ended": rows.TURN,
}


class Answered(NamedTuple):
    """What became of a person's answer. `won`: it decided the ask and the driver has it.
    Otherwise `state` is the ask's (`unknown` for an id the item lacks) and `why` says more
    when the answer won but never reached the driver."""

    won: bool
    state: str
    why: str | None = None


def install(classify: Classify | None) -> None:
    global _classify
    _classify = classify


def enabled() -> bool:
    return driver.ENABLED


def open_desk(db, link, wid: str, session_id: str) -> Desk:
    """The desk for the launch `session_id` of `wid`, replacing an earlier one."""
    if (old := _desks.pop(wid, None)) is not None:
        old.close()
    desk = _desks[wid] = Desk(db, link, wid, session_id)
    return desk


def close_desk(wid: str, session_id: str) -> None:
    """The open agent launched as `session_id` is over: its desk goes, unless a later launch of
    the item has already replaced it."""
    desk = _desks.get(wid)
    if desk is not None and desk.session_id == session_id:
        desk.close()


def desk_for(wid: str) -> Desk | None:
    """The item's desk, while its driver can still be told an answer."""
    desk = _desks.get(wid)
    if desk is not None and not desk.can_answer():
        _desks.pop(wid, None)
        desk.close()
        return None
    return desk


def drop_all() -> None:
    for desk in list(_desks.values()):
        desk.close()
    _desks.clear()


async def feed(wid: str, body: dict) -> None:
    """An `ask` or `ask_end` frame an open agent's supervisor read."""
    desk = _desks.get(wid)
    if desk is not None:
        await desk.feed(body)


class Desk:
    def __init__(self, db, link, wid: str, session_id: str) -> None:
        self.db, self.link, self.wid, self.session_id = db, link, wid, session_id
        self.ref = ids.session_ref(wid, session_id)
        self._timers: dict[str, asyncio.Task] = {}
        self.closed = False

    # -- what the gate asks ---------------------------------------------------------------
    def can_answer(self) -> bool:
        return not self.closed and self.link.has_control(self.ref)

    def turn(self) -> str | None:
        """The session row of the turn this launch is running, or None when none is: an open
        agent that is idle has the launch's row, but no turn to ask for. A launch with no agent
        record is a one-shot turn, and is its own."""

        def read(c) -> str | None:
            rec = store.agents.get_by_launch(c, self.wid, self.session_id)
            return self.session_id if rec is None else rec.current_turn_sid

        return self.db.read(read)

    # -- frames in ------------------------------------------------------------------------
    async def pump(self, sub) -> None:
        """A one-shot launch's reader: every frame its driver sends, until it is closed."""
        async for frame in sub:
            body = frame.get("body")
            if isinstance(body, dict) and body.get("t") in ("ask", "ask_end"):
                await self.feed(body)

    async def feed(self, body: dict) -> None:
        if not enabled():
            return  # dark: whatever a driver sends, nothing is recorded
        try:
            if body.get("t") == "ask":
                await self._ask(body)
            elif body.get("t") == "ask_end":
                await self._end(body)
        except Exception:  # noqa: BLE001 -- a bad frame never ends the reader
            logger.exception("ask desk %s: could not read a frame", self.wid)

    async def _ask(self, body: dict) -> None:
        frame_id, call = body.get("id"), body.get("call")
        text, sha, names = body.get("input"), body.get("sha"), body.get("names")
        if not (
            isinstance(frame_id, str)
            and isinstance(call, str)
            and isinstance(text, str)
            and isinstance(sha, str)
            and isinstance(names, list)
            and names
            and all(isinstance(n, str) for n in names)
        ):
            return  # not an ask frame: nothing to answer, nothing to record
        sid = self.turn()
        refusal = await self._refusal(sid, names, text, sha)
        if refusal is not None:
            await self._refuse(frame_id, sha, sid or self.session_id, names[0], refusal)
            return
        assert sid is not None
        title, why = body.get("title"), body.get("why")
        ask_s = driver.window(body.get("ask_s"))
        row = await self.db.write(
            lambda c: rows.create(
                c,
                self.wid,
                session_id=sid,
                node_id=rows.node_of(c, self.wid, sid),
                frame_id=frame_id,
                call_id=call,
                tools=names,
                title=title[: driver.TITLE_MAX] if isinstance(title, str) else "",
                text=text,
                sha=sha,
                why=why[: driver.WHY_MAX] if isinstance(why, str) else "",
                ask_s=ask_s,
            )
        )
        # None: a re-sent frame is the same ask, or the turn ended since `_refusal` looked.
        # A desk closed meanwhile has no clock to keep; the row ended with its turn.
        if row is not None and not self.closed:
            self._timers[row] = asyncio.get_running_loop().create_task(self._lapse(row, ask_s))

    async def _refusal(self, sid: str | None, names: list[str], text: str, sha: str) -> str | None:
        """Why this frame is not asked about, or None."""
        if sid is None:
            return "its turn is not running"
        live = self.db.read(
            lambda c: (
                c.execute(
                    "SELECT status FROM worker_sessions WHERE work_item_id = ? AND id = ?",
                    (self.wid, sid),
                ).fetchone(),
                rows.person_turn(c, self.wid, sid),
            )
        )
        if live[0] is None or live[0][0] not in LIVE:
            return "its turn is not running"
        if not live[1]:
            return "its turn was not started by a person"
        try:
            raw = json.loads(text)
        except ValueError:
            raw = None
        if not isinstance(raw, dict) or not raw or driver.canonical(raw) != text:
            return "the arguments are not the canonical JSON of an object"
        if driver.digest(text) != sha:
            return "the arguments do not match their digest"
        if _classify is None or not await _classify(self.wid, sid, names[0], names[1:], raw):
            return "the task's policy does not leave this call to a person"
        return None

    async def _refuse(self, frame_id: str, sha: str, sid: str, tool: str, why: str) -> None:
        await self.db.write(lambda c: rows.refused(c, self.wid, sid, tool, why))
        await self._tell(
            {"t": "answer", "id": frame_id, "allow": False, "sha": sha, "by": "policy"}
        )

    async def _end(self, body: dict) -> None:
        frame_id = body.get("id")
        if not isinstance(frame_id, str):
            return
        by = _ENDED_BY.get(body.get("why"), rows.TURN)

        def settle(c) -> str | None:
            ask_id = rows.by_frame(c, self.wid, frame_id)
            return ask_id if ask_id is not None and rows.settle(c, self.wid, ask_id, by) else None

        if (ended := await self.db.write(settle)) is not None:
            self._cancel_timer(ended)

    # -- time -----------------------------------------------------------------------------
    async def _lapse(self, ask_id: str, after: float) -> None:
        await asyncio.sleep(after)
        ended = await self.db.write(lambda c: rows.settle(c, self.wid, ask_id, rows.TIMEOUT))
        if ended:
            ask = self.db.read(lambda c: rows.get(c, self.wid, ask_id))
            await self._tell(_answer_frame(ask, False, "timeout"))
        self._timers.pop(ask_id, None)

    # -- frames out -----------------------------------------------------------------------
    async def _tell(self, frame: dict) -> bool:
        """Send the driver a frame. False when it could not be sent: the driver then denies at
        its own deadline, which is later than ours."""
        try:
            sent = await self.link.send(self.ref, frame)
        except (protocol.Closed, OSError):
            return False
        return sent.ok

    async def answer(
        self, ask_id: str, *, allow: bool, device_id: str | None, device_agent: str | None
    ) -> Answered:
        """A person's answer. It wins only if it is the first and the ask is still pending
        and in time; the driver is told after the write, and if it cannot be the row is
        rewritten as lost."""
        got = await self.db.write(
            lambda c: rows.answer(
                c, self.wid, ask_id, allow=allow, device_id=device_id, device_agent=device_agent
            )
        )
        if got == rows.LAPSED:
            # The answer lost to the clock, and the clock's own timer has not run: the driver
            # is told the ask timed out, as `_lapse` would have.
            self._cancel_timer(ask_id)
            ask = self.db.read(lambda c: rows.get(c, self.wid, ask_id))
            await self._tell(_answer_frame(ask, False, "timeout"))
            return Answered(False, rows.EXPIRED)
        if isinstance(got, str):
            return Answered(False, got)
        self._cancel_timer(ask_id)
        if await self._tell(_answer_frame(got, allow, "person")):
            return Answered(True, got["state"])
        await self.db.write(lambda c: rows.lose(c, self.wid, ask_id))
        return Answered(False, rows.EXPIRED, "Kraft could not reach the agent with your answer")

    def _cancel_timer(self, ask_id: str) -> None:
        if (timer := self._timers.pop(ask_id, None)) is not None:
            timer.cancel()

    def close(self) -> None:
        """The launch is over. Its rows were ended where its turn ended (`store.asks`)."""
        self.closed = True
        for timer in self._timers.values():
            timer.cancel()
        self._timers.clear()
        if _desks.get(self.wid) is self:
            del _desks[self.wid]


def _answer_frame(ask, allow: bool, by: str) -> dict:
    return {
        "t": "answer",
        "id": ask["frame_id"],
        "allow": allow,
        "sha": ask["input_sha"],
        "by": by,
    }


async def answer(
    db, wid: str, ask_id: str, *, allow: bool, device_id: str | None, device_agent: str | None
) -> Answered:
    """A person's answer for the item's ask. With no desk to carry it the ask is ended, not
    answered: nobody can tell the agent."""
    desk = _desks.get(wid)
    if desk is None or not desk.can_answer():
        await db.write(lambda c: rows.settle(c, wid, ask_id, rows.TURN))
        got = db.read(lambda c: rows.get(c, wid, ask_id))
        return Answered(False, got["state"] if got is not None else "unknown")
    return await desk.answer(ask_id, allow=allow, device_id=device_id, device_agent=device_agent)
