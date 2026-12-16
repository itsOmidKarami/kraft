"""Asks: a gate (PR 5: a question) Kraft gives a listening, granted agent.

An ask is events on the item it is about: `agent_ask_started`, then
`agent_ask_taken` once the agent reads it (`get_ask`), and one
`agent_ask_closed`. `agent_ask_handed_to_person` is the page a person gets
when the agent lets it go. Nothing is sent to an agent: it reads its inbox,
or follows `/ws/events`, and while it does it is listening (`Listening`).

Every timer is `tick(st, now)` over persisted instants, so a test passes
`now` and never sleeps.
"""

from __future__ import annotations

import asyncio
import json
import secrets
import sqlite3
import time
from collections.abc import Callable

from kraft import events
from kraft.identity import AgentIdentity
from kraft.vocab import AgentEvent

#: A session is listening this long after any call carrying its identity.
LISTEN_S = 120
#: A taken ask is handed back when its holder has been silent this long.
STOPPED_LISTENING_S = 300
#: An ask nobody read (`get_ask`) is handed back after this.
NOT_TAKEN_S = 300
#: `review_within`: fixed in this version, no grant sets it.
REVIEW_WITHIN_S = 3600
#: An ask still open this long after its deadline closes `undecided`.
CLOSE_AFTER_S = 86400
#: `wait_for_inbox` blocks at most this long, inside a client's 30 s timeout.
WAIT_MAX_S = 25
#: A held page whose ask never opened is sent after this.
HELD_GRACE_S = 60
_INTERVAL_S = 10

_Key = tuple[str, str]


class Listening:
    """Which agent sessions are listening, in memory: a restart resets it,
    and agents listen again when they reconnect. Keyed on `(harness,
    session)`; a session's name is only how an agent grant (no session)
    finds it."""

    def __init__(self, *, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self.started_at = clock()
        self._heard: dict[_Key, float] = {}
        self._streams: dict[_Key, int] = {}
        self._names: dict[tuple[str, str], set[str]] = {}
        self._waiters: dict[_Key, set[asyncio.Event]] = {}
        self._other: set[_Key] = set()

    @staticmethod
    def _key(identity: AgentIdentity) -> _Key | None:
        return (identity.harness, identity.session) if identity.session else None

    def heard(self, identity: AgentIdentity, *, stream: bool = False) -> None:
        key = self._key(identity)
        if key is None:
            return
        self._heard[key] = self._clock()
        if stream:
            self._streams[key] = self._streams.get(key, 0) + 1
        if identity.name:
            self.goes_by(identity)

    def closed(self, identity: AgentIdentity) -> None:
        key = self._key(identity)
        if key is None:
            return
        left = self._streams.get(key, 0) - 1
        if left > 0:
            self._streams[key] = left
        else:
            self._streams.pop(key, None)
        self._heard[key] = self._clock()

    def goes_by(self, identity: AgentIdentity) -> None:
        if identity.session and identity.name:
            self._names.setdefault((identity.harness, identity.name), set()).add(identity.session)

    def _sessions(self, identity: AgentIdentity) -> list[_Key]:
        if identity.session:
            return [(identity.harness, identity.session)]
        sessions = self._names.get((identity.harness, identity.name or ""), set())
        return [(identity.harness, s) for s in sessions]

    def _seen(self, key: _Key) -> float | None:
        if self._streams.get(key):
            return self._clock()
        return self._heard.get(key)

    def _fresh(self, key: _Key) -> float | None:
        seen = self._seen(key)
        if seen is None or (not self._streams.get(key) and self._clock() - seen >= LISTEN_S):
            return None
        return seen

    def last_heard(self, identity: AgentIdentity) -> float | None:
        """Now while a stream of the session is open, else its last call if
        within `LISTEN_S`, else None. With no session, the freshest session
        that goes by the name."""
        found = [t for k in self._sessions(identity) if (t := self._fresh(k)) is not None]
        return max(found) if found else None

    def last_seen(self, identity: AgentIdentity) -> float | None:
        """As `last_heard`, but it never expires."""
        found = [t for k in self._sessions(identity) if (t := self._seen(k)) is not None]
        return max(found) if found else None

    def freshest(self, identity: AgentIdentity) -> AgentIdentity | None:
        """The listening session heard most recently, named `identity.name`."""
        found = [(t, k) for k in self._sessions(identity) if (t := self._fresh(k)) is not None]
        if not found:
            return None
        _, (harness, session) = max(found)
        return AgentIdentity(harness, identity.name, session)

    def wake(self, identity: AgentIdentity) -> None:
        for key in self._sessions(identity):
            for ev in self._waiters.get(key, ()):
                ev.set()

    async def wait(self, identity: AgentIdentity, timeout_s: float) -> None:
        """Until `wake` for this session, or `timeout_s`."""
        key = self._key(identity)
        if key is None:
            return
        ev = asyncio.Event()
        self._waiters.setdefault(key, set()).add(ev)
        try:
            await asyncio.wait_for(ev.wait(), timeout_s)
        except TimeoutError:
            pass
        finally:
            self._waiters[key].discard(ev)

    def saw_other_work(self, identity: AgentIdentity) -> None:
        if (key := self._key(identity)) is not None:
            self._other.add(key)

    def other_work(self, identity: AgentIdentity) -> bool:
        return any(k in self._other for k in self._sessions(identity))


_listening: Listening | None = None


def install(listening: Listening | None) -> None:
    """The running server's table, for the executor, which has no app state."""
    global _listening
    _listening = listening


def current() -> Listening | None:
    return _listening


def new_ask_id() -> str:
    return f"ask_{secrets.token_hex(6)}"


def _first(kind: AgentEvent, column: str) -> str:
    return (
        f"(SELECT {column} FROM events x WHERE x.work_item_id = s.work_item_id"
        f" AND x.type = '{kind}' AND json_extract(x.payload, '$.ask_id') = s.ask_id"
        " ORDER BY x.seq LIMIT 1)"
    )


_ASKS = (
    "SELECT s.*, "
    + _first(AgentEvent.ASK_TAKEN, "x.created_at")
    + " AS taken_at, "
    + _first(AgentEvent.ASK_HANDED_TO_PERSON, "x.created_at")
    + " AS handed_at, "
    + _first(AgentEvent.ASK_CLOSED, "json_extract(x.payload, '$.outcome')")
    + " AS outcome FROM (SELECT seq, work_item_id, payload, created_at,"
    " json_extract(payload, '$.ask_id') AS ask_id FROM events"
    f" WHERE type = '{AgentEvent.ASK_STARTED}') s"
)


def _ask(r) -> dict:
    return json.loads(r["payload"]) | {
        "work_item_id": r["work_item_id"],
        "started_at": r["created_at"],
        "seq": r["seq"],
        "taken_at": r["taken_at"],
        "handed_at": r["handed_at"],
        "outcome": r["outcome"],
    }


def open_asks(conn: sqlite3.Connection, wid: str | None = None) -> list[dict]:
    """Asks started and not closed, oldest first."""
    where = " WHERE outcome IS NULL" + (" AND work_item_id = ?" if wid else "")
    rows = conn.execute(
        f"SELECT * FROM ({_ASKS}) q{where} ORDER BY seq", (wid,) if wid else ()
    ).fetchall()
    return [{k: v for k, v in _ask(r).items() if k != "outcome"} for r in rows]


def ask_of(conn: sqlite3.Connection, ask_id: str) -> dict | None:
    r = conn.execute(f"{_ASKS} WHERE s.ask_id = ?", (ask_id,)).fetchone()
    return _ask(r) if r else None


def owner_of(conn: sqlite3.Connection, ask_id: str) -> dict | None:
    """The `agent` an ask went to."""
    ask = ask_of(conn, ask_id)
    return ask["agent"] if ask else None


def take_ask(conn: sqlite3.Connection, ask_id: str) -> None:
    ask = ask_of(conn, ask_id)
    if ask is not None and ask["taken_at"] is None:
        events.append(conn, ask["work_item_id"], AgentEvent.ASK_TAKEN, {"ask_id": ask_id})


def _handed(conn, ask: dict, reason: str, extra: dict | None) -> None:
    gate = {"gate": ask["gate"]} if ask.get("gate") else {}
    events.append(
        conn,
        ask["work_item_id"],
        AgentEvent.ASK_HANDED_TO_PERSON,
        {"ask_id": ask["ask_id"], "reason": reason, **gate, **(extra or {})},
    )


def close_ask(
    conn: sqlite3.Connection,
    ask_id: str,
    outcome: str,
    *,
    hand_back: str | None = None,
    note: str | None = None,
    extra: dict | None = None,
) -> bool:
    """Close the ask with `outcome`, and with `hand_back` page the person.
    False, writing nothing, when it is already closed."""
    ask = ask_of(conn, ask_id)
    if ask is None or ask["outcome"] is not None:
        return False
    payload = {"ask_id": ask_id, "outcome": outcome, **({"note": note} if note else {})}
    events.append(conn, ask["work_item_id"], AgentEvent.ASK_CLOSED, payload)
    if hand_back:
        _handed(conn, ask, hand_back, extra)
    return True


def hand_back(conn: sqlite3.Connection, ask_id: str, reason: str) -> bool:
    """Page the person once, leaving the ask open (the deadline)."""
    ask = ask_of(conn, ask_id)
    if ask is None or ask["outcome"] is not None or ask["handed_at"] is not None:
        return False
    _handed(conn, ask, reason, None)
    return True
