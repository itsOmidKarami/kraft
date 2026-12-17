from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime

from kraft import events
from kraft.db import Database
from kraft.identity import AgentIdentity

logger = logging.getLogger(__name__)


class Client:
    __slots__ = ("queue", "dropped", "live", "who")

    def __init__(self, maxsize: int, live: bool = False, who: AgentIdentity | None = None) -> None:
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=maxsize)
        self.dropped: bool = False
        self.live = live
        #: The agent session this connection is (`X-Kraft-Agent` with a
        #: session), or None for a person's board and every other client.
        self.who = who


def same_session(who: AgentIdentity, identity: AgentIdentity) -> bool:
    """Whether a connection's identity is `identity`'s session. A stream may
    carry no name (a channel's), so the name counts only when it has one."""
    if (who.harness, who.session) != (identity.harness, identity.session):
        return False
    return who.name is None or identity.name is None or who.name == identity.name


class Broadcaster:
    """Fans committed `events` rows to every connected WebSocket client.

    Fed by `Database.on_commit` -> `notify()`. The fan-out task is the only
    reader of the `events` tail; `_cursor` is the last seq it has delivered.
    A client whose bounded queue fills is marked `dropped` and starved — its
    WebSocket handler closes the socket and the browser reconnects, catching
    up from its own tracked `after_seq`.
    """

    def __init__(self, db: Database, *, maxsize: int = 1000) -> None:
        self._db = db
        self._maxsize = maxsize
        self._clients: set[Client] = set()
        self._cursor: int = 0
        self._wakeup = asyncio.Event()
        self._task: asyncio.Task | None = None

    @property
    def cursor(self) -> int:
        return self._cursor

    async def start(self) -> None:
        self._cursor = self._db.read(
            lambda c: c.execute("SELECT COALESCE(MAX(seq), 0) FROM events").fetchone()[0]
        )
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    def notify(self) -> None:
        self._wakeup.set()

    def publish(self, type: str, payload: dict) -> None:
        """A live-only message: no `events` row, no seq, no replay. It is a
        `{frame: "live"}` frame, not an event row, and only a client that
        registered with `live=True` is sent one: the shipped board applies
        every message it reads as an event and would take it for a cursor."""
        frame = {
            "frame": "live",
            "type": type,
            "payload": payload,
            "created_at": datetime.now(UTC).isoformat(),
        }
        for client in self._clients:
            if client.live:
                self._put(client, frame)

    def send_to(self, identity: AgentIdentity, frame: dict) -> None:
        """`frame` to every connection of `identity`'s agent session."""
        for client in self._clients:
            if client.who is not None and same_session(client.who, identity):
                self._put(client, frame)

    def _put(self, client: Client, frame: dict) -> None:
        if client.dropped:
            return
        try:
            client.queue.put_nowait(frame)
        except asyncio.QueueFull:
            client.dropped = True
            logger.warning("ws client queue overflow; dropping client")

    def register(self, *, live: bool = False, who: AgentIdentity | None = None) -> Client:
        client = Client(self._maxsize, live, who)
        self._clients.add(client)
        return client

    def unregister(self, client: Client) -> None:
        self._clients.discard(client)

    async def _run(self) -> None:
        while True:
            try:
                await self._wakeup.wait()
                self._wakeup.clear()
                new = self._db.read(lambda c: events.read_after(c, self._cursor))
                for ev in new:
                    for client in self._clients:
                        if client.dropped:
                            continue
                        try:
                            client.queue.put_nowait(ev)
                        except asyncio.QueueFull:
                            client.dropped = True
                            logger.warning("ws client queue overflow; dropping client")
                    self._cursor = ev["seq"]
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("broadcaster fan-out iteration failed")
