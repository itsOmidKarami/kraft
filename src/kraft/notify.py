"""Outbound notifications: the one channel that reaches a human who is not at
the machine (sub-project B design §1-§3).

Third subscriber on the `Database.set_on_commit` fan-out, built like
`ws.Broadcaster` and `index.service.Indexer`: wake on commit, read the `events`
tail past an in-memory cursor, act, advance.

The cursor starts at the current maximum, so a restart drops notifications for
events that happened while the process was down. That is the trade the design
asks for: a persisted cursor would fire a burst of stale "a gate is waiting"
messages for gates handled hours ago, and a notification the human has already
acted on trains them to ignore the channel.

**The URL in `self._config["url"]` is a secret.** It usually embeds a token in
its path or query and, unlike `access.yaml`'s password hash, cannot be hashed
because Kraft has to send it. It is never logged, never returned by an API
route (the `config` property excludes it, exposing `url_set: bool` instead),
and never written into an event payload -- `notification_failed` records a
status code and a host. Every `logger` call and every `events.append` in this
module is subject to that.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from kraft import config as config_mod
from kraft import events
from kraft.vocab import EscalationEvent, SettingsEvent

logger = logging.getLogger(__name__)

#: Two stops for one transition are one message. `POST /gates/{gate}/reject`
#: writes `reject_gate` and then `mark_needs_human` in the same second when the
#: reject loop is exhausted; that is one thing happening, not two.
COALESCE_SECONDS = 10.0

#: The events that open the chat, not the item: a person asked or answered there. Their link ends
#: in `?chat=1`, and they coalesce apart from the stops, so an ask five seconds after a stop
#: alert is not dropped as the same news.
CHAT_EVENTS = frozenset({EscalationEvent.AGENT_ASKING, EscalationEvent.AGENT_REPLIED})

#: Item-less notices that page a person at most once a minute.
COALESCED_NOTICES = frozenset({"agent_role_requested"})


class Notifier:
    def __init__(
        self,
        db,
        config_path: Path,
        *,
        fallback_base_url: str,
        timeout: float = 5.0,
        retry_delay: float = 2.0,
        coalesce_seconds: float = COALESCE_SECONDS,
        notice_coalesce_seconds: float = 60.0,
    ) -> None:
        self._db = db
        self._config_path = Path(config_path)
        self._fallback_base_url = fallback_base_url
        self._timeout = timeout
        self._retry_delay = retry_delay
        self._coalesce_seconds = coalesce_seconds
        self._config = self._load_config()
        self._cursor: int = 0
        self._last_sent: dict[tuple[str, str], float] = {}
        self._notice_coalesce_seconds = notice_coalesce_seconds
        self._last_notice: dict[str, float] = {}
        self._clock: Callable[[], float] = time.monotonic
        self._wakeup = asyncio.Event()
        self._task: asyncio.Task | None = None
        #: Detached sends. Held so the loop cannot garbage-collect a task
        #: mid-flight, and so `stop()` can wait them out.
        self._inflight: set[asyncio.Task] = set()
        #: Swapped for an `httpx.MockTransport` under test. `None` is already
        #: what `AsyncClient` means by "use the default transport".
        self._transport: httpx.AsyncBaseTransport | None = None
        self._last_test: dict | None = None
        #: Whether an event's page waits while an agent has its gate
        #: (`role_asks.holds_page`); a held event is kept here by seq until
        #: `release` sends it or the poller drops it.
        self.hold: Callable[[dict], bool] | None = None
        self.held: dict[int, dict] = {}

    @property
    def cursor(self) -> int:
        return self._cursor

    @property
    def last_test(self) -> dict | None:
        """`{at, status, ms, error}` from the most recent `send_test()` call, or
        None before the first one. In-memory only, like `_last_sent` — a restart
        loses it, same as the drain's own coalescing state, and for the same
        reason: nothing here is a record a human needs kept."""
        return self._last_test

    @property
    def config(self) -> dict:
        """`enabled`/`base_url`/`events`, plus `url_set` -- never `url` itself.
        The webhook URL must never leave `_send`; an API route (Task 3) reading
        this property to answer `GET /notify` cannot leak what it never sees."""
        return {
            **{k: v for k, v in self._config.items() if k != "url"},
            "url_set": bool(self._config.get("url")),
        }

    def reload(self) -> None:
        """Re-read `notify.yaml`. `PUT /notify` calls this after it saves, so a
        hand edit and a UI edit are the same operation to the rest of the app."""
        self._config = self._load_config()

    def _load_config(self) -> dict:
        """Fail safe on a `notify.yaml` Kraft cannot parse: `__init__` calling
        this must not raise -- that would leave the broadcaster, indexer,
        `index_conn` and database un-stopped on the way out of `lifespan` --
        and `reload()` calling this must not keep serving a stale config
        either. Falling back to the defaults (`enabled: False`) means a
        config Kraft cannot parse sends nothing, which is the same failure
        mode as any other invalid setting: safe, not silent -- the warning
        below is the record. `config_mod.Notify.load` already sanitizes the
        message before it ever reaches here, so logging it is not a leak."""
        try:
            return config_mod.Notify.load(self._config_path).model_dump()
        except config_mod.ConfigError as exc:
            logger.warning("%s -- notifications disabled until it is fixed", exc)
            return config_mod.Notify().model_dump()

    def notify(self) -> None:
        self._wakeup.set()

    async def start(self, *, cursor: int | None = None) -> None:
        # httpx's own logger records "HTTP Request: POST <full-url> ..." at
        # INFO, token and all -- a leak this module's own logging carefully
        # avoids. Closed here (scoped to a live notifier actually sending)
        # rather than at import time (a process-wide side effect of merely
        # importing this module). A later `logging.config.dictConfig` that
        # explicitly reconfigures the "httpx" logger would reopen this; this
        # repo has no central logging config to register the exception with,
        # so that residual is accepted rather than built around.
        logging.getLogger("httpx").setLevel(logging.WARNING)
        # `cursor`, when given, is a `MAX(seq)` snapshot the caller took
        # *before* anything that can itself emit events ran (reattach's
        # resumed executors, the indexer's startup scan). Reading `MAX(seq)`
        # here instead would snapshot past whatever those already produced
        # while this coroutine was still waiting its turn, and silently drop
        # it -- the exact "a gate is waiting and nobody was told" failure
        # this module exists to prevent. Every existing caller has no such
        # snapshot and keeps the old behaviour.
        if cursor is not None:
            self._cursor = cursor
        else:
            self._cursor = self._db.read(
                lambda c: c.execute("SELECT COALESCE(MAX(seq), 0) FROM events").fetchone()[0]
            )
        # `set_on_commit` -- the only other thing that ever calls `notify()`
        # -- is not wired up until `lifespan` gets back from this coroutine,
        # so nothing will wake the drain for events already sitting past the
        # cursor above (a resumed work item that stops and raises a gate
        # with no further commits after it, which is what "needs human"
        # means). Self-wake instead of waiting on a commit that may never
        # come. A no-op on the no-arg path: cursor is already `MAX(seq)`,
        # so `read_after` finds nothing to send.
        self._wakeup.set()
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        for task in list(self._inflight):
            task.cancel()
        if self._inflight:
            await asyncio.gather(*self._inflight, return_exceptions=True)

    # ---- the drain ----

    async def _run(self) -> None:
        while True:
            try:
                await self._wakeup.wait()
                self._wakeup.clear()
                new = self._db.read(lambda c: events.read_after(c, self._cursor))
                for ev in new:
                    self._cursor = ev["seq"]
                    if self._should_send(ev):
                        self._dispatch(ev)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("notifier drain iteration failed")

    def _subscribed(self, ev: dict) -> bool:
        if not self._config.get("enabled") or not self._config.get("url"):
            return False
        return ev["type"] in (self._config.get("events") or [])

    def _should_send(self, ev: dict) -> bool:
        if not self._subscribed(ev):
            return False
        # Before the coalescing window: a held event is no message, so a
        # hand-back seconds later still pages.
        if self._holds(ev):
            self.held[ev["seq"]] = ev
            return False
        now = time.monotonic()
        # prune first: `_last_sent` would otherwise grow one entry per work
        # item for the life of the process
        cutoff = now - self._coalesce_seconds
        self._last_sent = {k: v for k, v in self._last_sent.items() if v > cutoff}
        # A slice child shares its parent's window, so one family event (the
        # family cost cap stopping every child) pages once, not once per child.
        # A window is per kind too: `stop` or `chat`.
        family = self._parent_id(ev["work_item_id"]) or ev["work_item_id"]
        key = (family, "chat" if ev["type"] in CHAT_EVENTS else "stop")
        if key in self._last_sent:
            return False
        self._last_sent[key] = now
        return True

    def _holds(self, ev: dict) -> bool:
        if self.hold is None:
            return False
        try:
            return self.hold(ev)
        except Exception:
            # A page that is never held is late at worst; one held by mistake is lost.
            logger.exception("could not tell whether to hold %s; sending it", ev["type"])
            return False

    def release(self, seq: int) -> None:
        """Send a held event now, outside the coalescing window, if it is still
        subscribed."""
        ev = self.held.pop(seq, None)
        if ev is not None and self._subscribed(ev):
            self._dispatch(ev)

    def _parent_id(self, work_item_id: str) -> str | None:
        # A failed read must not abort the drain pass: the cursor is already past
        # this event, so raising would drop it with no `notification_failed`.
        try:
            row = self._db.read(
                lambda c: c.execute(
                    "SELECT parent_id FROM work_items WHERE id = ?", (work_item_id,)
                ).fetchone()
            )
        except Exception:
            logger.exception("could not read the parent of %s; coalescing alone", work_item_id)
            return None
        return row["parent_id"] if row is not None else None

    def _dispatch(self, ev: dict) -> None:
        """Fire and forget. A slow or hanging endpoint must not stall the commit
        fan-out the WebSocket broadcaster and the indexer share."""
        task = asyncio.create_task(self._send(ev))
        self._inflight.add(task)
        task.add_done_callback(self._inflight.discard)

    # ---- the send ----

    def _base_url(self) -> str:
        return (self._config.get("base_url") or self._fallback_base_url).rstrip("/")

    def _body(self, ev: dict) -> dict:
        row = self._db.read(
            lambda c: c.execute(
                "SELECT w.title, w.parent_id, p.title AS parent_title FROM work_items w "
                "LEFT JOIN work_items p ON p.id = w.parent_id WHERE w.id = ?",
                (ev["work_item_id"],),
            ).fetchone()
        )
        body = {
            "work_item_id": ev["work_item_id"],
            "title": row["title"] if row is not None else None,
            "type": ev["type"],
            "gate": ev["payload"].get("gate"),
            "url": f"{self._base_url()}/work-items/{ev['work_item_id']}"
            + ("?chat=1" if ev["type"] in CHAT_EVENTS else ""),
        }
        # A slice child's message stands for its whole family (siblings in the
        # same window were folded into it), so it names where to look.
        if row is not None and row["parent_id"]:
            body["parent_work_item_id"] = row["parent_id"]
            body["parent_title"] = row["parent_title"]
            body["parent_url"] = f"{self._base_url()}/work-items/{row['parent_id']}"
        return body

    async def _send(self, ev: dict) -> None:
        url = self._config.get("url")
        # `urlsplit` wants a str; notify.yaml has no schema validation (an
        # operator typo like `base_url: 8080` reads back as a YAML int), so a
        # malformed config value must not be assumed away here either.
        host = urlsplit(url).hostname if isinstance(url, str) else None
        status: int | None = None
        error: str | None = None
        try:
            body = self._body(ev)
            # One retry after a short delay, then give up. Two attempts, not a
            # queue: this channel reports that something stopped, and a
            # backlog of stale stops is the failure mode §1 rejects.
            for attempt in (0, 1):
                if attempt:
                    await asyncio.sleep(self._retry_delay)
                try:
                    async with httpx.AsyncClient(
                        timeout=self._timeout, transport=self._transport
                    ) as client:
                        res = await client.post(url, json=body)
                    status, error = res.status_code, None
                    if res.status_code < 400:
                        return
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    # `exc` is never formatted into the message: httpx puts the
                    # full request URL, token and all, into several of its
                    # exception strings. The class name and the host are what
                    # a human needs.
                    status, error = None, type(exc).__name__
                logger.warning(
                    "notification to %s failed (attempt %d): status=%s error=%s",
                    host,
                    attempt + 1,
                    status,
                    error,
                )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            # Anything raised while building the request -- a malformed
            # `base_url`, a DB error reading the work item's title, whatever
            # -- must still land as `notification_failed`. This is the same
            # class of bug the module exists to fix, one level further in:
            # a stop that silently produces no record at all.
            status, error = None, type(exc).__name__
            logger.warning("notification to %s failed before sending: error=%s", host, error)
        # The event matters. This channel exists to report that something
        # stopped; silently dropping the message reproduces the original bug one
        # level up, and the timeline is where the human eventually finds it.
        try:
            await self._db.write(
                lambda c: events.append(
                    c,
                    ev["work_item_id"],
                    SettingsEvent.NOTIFICATION_FAILED,
                    {"event_type": ev["type"], "status": status, "host": host, "error": error},
                )
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("could not record notification_failed for %s", ev["work_item_id"])

    def send_notice(
        self,
        kind: str,
        text: str,
        *,
        on_sent: Callable[[], None] | None = None,
        path: str = "",
    ) -> bool:
        """A server-wide message that belongs to no work item (`kraft_default_drift`).
        Scheduled like `_dispatch`, so `stop()` cancels a pending send. `on_sent`
        runs once the endpoint took it, or at once when the switch is off, so a
        later enable does not replay old news. A failure only logs: no item to
        hang a `notification_failed` event on, and the next start retries. Returns
        whether a send was scheduled: False with no running loop (a sync caller),
        or for a kind in `COALESCED_NOTICES` sent within the last
        `notice_coalesce_seconds`, so agents asking at once page a person once."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return False
        if kind in COALESCED_NOTICES:
            if not self._notice_wanted(kind):
                return False
            now = self._clock()
            last = self._last_notice.get(kind)
            if last is not None and now - last < self._notice_coalesce_seconds:
                return False
            self._last_notice[kind] = now
        task = asyncio.create_task(self._send_notice(kind, text, on_sent, path))
        self._inflight.add(task)
        task.add_done_callback(self._inflight.discard)
        return True

    def _notice_wanted(self, kind: str) -> bool:
        cfg = self._config
        # drift notices have their own switch; any other kind is subscribed like an event
        wanted = (
            cfg.get("kraft_default")
            if kind == "kraft_default_drift"
            else kind in (cfg.get("events") or ())
        )
        return bool(cfg.get("enabled") and cfg.get("url") and wanted)

    async def _send_notice(self, kind: str, text: str, on_sent, path: str = "") -> None:
        cfg = self._config
        url = cfg.get("url")
        if not self._notice_wanted(kind):
            if on_sent:
                on_sent()
            return
        host = urlsplit(url).hostname if isinstance(url, str) else None
        body = {
            "work_item_id": None,
            "title": "Kraft",
            "type": kind,
            "gate": None,
            "url": self._base_url() + path,
            "text": text,
        }
        for attempt in (0, 1):
            if attempt:
                await asyncio.sleep(self._retry_delay)
            try:
                async with httpx.AsyncClient(
                    timeout=self._timeout, transport=self._transport
                ) as client:
                    res = await client.post(url, json=body)
                if res.status_code < 400:
                    if on_sent:
                        on_sent()
                    return
                error = f"status {res.status_code}"
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 -- the URL is a secret: class name only
                error = type(exc).__name__
            logger.warning(
                "%s notice to %s failed (attempt %d): %s", kind, host, attempt + 1, error
            )

    async def send_test(self) -> dict:
        """`POST /notify/test`: a synchronous one-shot send, unlike `_dispatch`/`_send`
        which run off the event drain fire-and-forget. Raises `ValueError` if no
        URL is configured -- the route turns that into a 422."""
        url = self._config.get("url")
        if not url:
            raise ValueError("no webhook URL is set")
        body = {
            "work_item_id": None,
            "title": "Send a test",
            "type": "test",
            "gate": None,
            "url": f"{self._base_url()}",
        }
        start = time.monotonic()
        status: int | None = None
        error: str | None = None
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout, transport=self._transport
            ) as client:
                res = await client.post(url, json=body)
                status = res.status_code
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 -- same class of failure `_send` already reports
            error = type(exc).__name__
        ms = int((time.monotonic() - start) * 1000)
        self._last_test = {
            "at": datetime.now(UTC).isoformat(),
            "status": status,
            "ms": ms,
            "error": error,
        }
        return self._last_test
