"""The driver's half of asking the person (agent chat, part 5). Stdlib only: the driver is on every
ACP session's critical path and never loads the server's code.

When Kraft's permission gate finds an ACP call is only missing from the turn's allowed tools, the
driver may put the call to the person instead of rejecting it: an `ask` frame goes out on the
control channel, an `answer` frame comes back. What a person allows is exactly the arguments they
were shown, so the allow is bound to the digest of their canonical form (`Asks.changed`): the same
call run with other arguments is a policy violation.

The digest is of exact JSON: `1` and `1.0` differ, so an agent that re-serialises its input fails
closed (the ask is denied, or the run is a violation), never open.

`Asks` is one object on `TurnState`: it holds what the turn has put to the person and what it was
told, and `reset()` forgets it with the rest of the turn. It does no I/O; `Client` sends frames."""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import dataclass, field

#: On: the chat's cards answer an ask. A launch still asks only if its entry allows it (`asks` on a
#: `kind: acp` entry; an entry whose input is not measured stable sets it false).
ENABLED = True
ASK_S = 300.0  # how long a person has: the server's clock; the driver's own runs GRACE_S longer
GRACE_S = 15.0  # the driver's backstop deadline past `ask_s`: it denies, when nobody answers
RESEND_S = 30.0  # the `ask` frame goes out again this often until answered (a frame can be lost)
INPUT_MAX = 64 * 1024  # the most canonical input an ask carries
TITLE_MAX = 200
WHY_MAX = 1000


def canonical(raw: object) -> str | None:
    """The text a person is shown and the digest is taken of: `raw` as compact JSON with sorted
    keys, every non-ASCII character escaped (so a bidi override or a zero-width character is
    written out and cannot disguise what was shown). None when `raw` is not an object or is over
    `INPUT_MAX`: such a call is not asked about."""
    if not isinstance(raw, dict):
        return None
    try:
        text = json.dumps(raw, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    except (TypeError, ValueError):
        return None
    return text if len(text) <= INPUT_MAX else None


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def window(offered: object) -> float:
    """The seconds a person has: what the gate offered, never more than `ASK_S`."""
    if isinstance(offered, bool) or not isinstance(offered, (int, float)) or offered <= 0:
        return ASK_S
    return min(float(offered), ASK_S)


def _pending() -> asyncio.Future:
    return asyncio.get_running_loop().create_future()


@dataclass
class Held:
    """One ask on its way to the person."""

    id: str
    cid: str  # the agent's tool-call id
    rid: object  # the agent's permission request id: ending it answers the agent `cancelled`
    tool: str
    names: tuple[str, ...]
    title: str
    text: str  # the canonical input shown
    sha: str
    why: str
    ask_s: float
    #: Set once, to `(allow, why)`: the person's answer, or the driver's own denial.
    future: asyncio.Future = field(default_factory=_pending)

    def frame(self) -> dict:
        return {
            "t": "ask",
            "id": self.id,
            "call": self.cid,
            "tool": self.tool,
            "names": list(self.names),
            "title": self.title,
            "input": self.text,
            "sha": self.sha,
            "why": self.why,
            "ask_s": self.ask_s,
        }

    def settle(self, allow: bool, why: str) -> None:
        if not self.future.done():
            self.future.set_result((allow, why))


@dataclass
class Asks:
    held: dict[str, Held] = field(default_factory=dict)  # ask id -> the ask still unanswered
    allowed: dict[str, str] = field(default_factory=dict)  # tool-call id -> digest a person allowed
    #: Allowed by a person, not yet taken up by `Client.permission` (`accept`): a withdrawal that
    #: wins the race leaves no allow behind.
    pending: dict[str, str] = field(default_factory=dict)
    #: Asks sent from this launch: ids never repeat, an agent reuses tool-call ids per prompt.
    count: int = 0
    #: False once the worker stopped reading our frames: nobody can answer, so nothing is asked.
    listening: bool = True

    def hold(
        self,
        *,
        cid: str,
        rid: object,
        tool: str,
        names: tuple[str, ...],
        title: object,
        text: str,
        why: str,
        ask_s: float,
    ) -> Held:
        self.count += 1
        held = Held(
            id=f"ask-{self.count}",
            cid=cid,
            rid=rid,
            tool=tool,
            names=names,
            title=title[:TITLE_MAX] if isinstance(title, str) else "",
            text=text,
            sha=digest(text),
            why=why[:WHY_MAX],
            ask_s=ask_s,
        )
        self.held[held.id] = held
        return held

    def answer(self, frame: dict) -> Held | None:
        """The worker's `answer`: the held ask it settles, or None for one we do not hold (late,
        unknown or repeated). An answer that is not an `allow: true`, or was given for other
        arguments than we asked with, is a denial."""
        aid = frame.get("id")
        held = self.held.get(aid) if isinstance(aid, str) else None
        if held is None:
            return None
        del self.held[held.id]
        if frame.get("sha") != held.sha:
            held.settle(False, "the answer was not for the arguments the agent asked with")
        elif frame.get("allow") is True:
            self.pending[held.cid] = held.sha
            held.settle(True, "the person allowed it")
        else:
            held.settle(False, "the person declined it")
        return held

    def accept(self, cid: str, raw: object) -> bool:
        """The agent is about to be told `allow_once`. A call a person allowed becomes `allowed`
        only if its input as known now (`raw`, every update merged) is still what they saw: False
        when it changed while they decided, and nothing is allowed. True for a call no person
        decided (the gate allowed it)."""
        sha = self.pending.pop(cid, None)
        if sha is None:
            return True
        text = canonical(raw)
        if text is None or digest(text) != sha:
            return False
        self.allowed[cid] = sha
        return True

    def discard(self, cid: str) -> None:
        """The agent is not told `allow_once` (the person declined, the input changed, or the
        agent withdrew the request first): a person's allow, if any, is dropped, so a later call
        that reuses the id is not held to it."""
        self.pending.pop(cid, None)

    def end(self, aid: str) -> Held | None:
        """Stop holding an ask, unanswered: it, or None when it was answered or ended already."""
        return self.held.pop(aid, None)

    def end_all(self) -> list[Held]:
        gone = list(self.held.values())
        self.held.clear()
        return gone

    def of_request(self, rid: object) -> list[Held]:
        return [h for h in self.held.values() if h.rid == rid]

    def deafen(self) -> list[Held]:
        """The worker stopped reading: every ask in flight is denied, and no more is sent."""
        self.listening = False
        gone = self.end_all()
        for held in gone:
            held.settle(False, "Kraft's worker went away before the person answered")
        return gone

    def changed(self, cid: str, raw: object) -> bool:
        """Does a call a person allowed now carry other arguments than the ones they saw? `raw`
        is the call's input as known now (every update merged)."""
        sha = self.allowed.get(cid)
        if sha is None:
            return False
        text = canonical(raw)
        return text is None or digest(text) != sha

    def release(self, cid: str) -> None:
        """An allow is once: the call ended, so it covers nothing more."""
        self.allowed.pop(cid, None)

    def reset(self) -> None:
        """A turn ended: its asks and allows go with it (`count` and `listening` are the
        launch's)."""
        self.held.clear()
        self.allowed.clear()
        self.pending.clear()
