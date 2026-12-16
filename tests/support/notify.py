"""Helpers from `tests/test_notify.py`, shared with the
test files that import them."""

from __future__ import annotations

import asyncio
import json

import httpx

from kraft import config, notify


def _notifier(tmp_path, database, sends, *, answer=200, base_url=None, events=None, **kw):
    """A Notifier whose transport is a recording stub. `sends` collects
    (url, body) tuples; `answer` is what the endpoint does: a status code to
    answer with, or an exception to raise. `events` is the subscription;
    `None` saves the model's default."""
    cfg = tmp_path / "notify.yaml"
    fields = {"enabled": True, "url": "https://hook.invalid/t0ken", "base_url": base_url}
    if events is not None:
        fields["events"] = events
    config.Notify(**fields).save(cfg)

    async def transport(request: httpx.Request) -> httpx.Response:
        sends.append((str(request.url), json.loads(request.content)))
        if isinstance(answer, Exception):
            raise answer
        return httpx.Response(answer)

    n = notify.Notifier(database, cfg, fallback_base_url="http://127.0.0.1:8765", **kw)
    n._transport = httpx.MockTransport(transport)
    return n


async def _settle(n):
    """Wait out a notifier's detached sends."""
    await asyncio.gather(*list(n._inflight))


async def _seed_item(database, wid="w1", title="Ship the thing", parent_id=None):
    await database.write(
        lambda c: c.execute(
            "INSERT INTO work_items (id, title, repo, chain_template, chain_definition, "
            "status, created_at, updated_at, parent_id) VALUES (?, ?, '/r', 'quick-task', "
            "'{}', 'active', 'now', 'now', ?)",
            (wid, title, parent_id),
        )
    )


async def _drain(database, n: notify.Notifier) -> None:
    """Wake the notifier, wait for the drain to reach the tail, then wait out any
    detached send.

    Both halves are needed. `not n._inflight` is true *before* the drain task has
    even been scheduled, so waiting on that alone passes vacuously — and when
    notifications are disabled nothing is ever put in flight, so the cursor is
    the only signal there is."""
    tail = database.read(
        lambda c: c.execute("SELECT COALESCE(MAX(seq), 0) FROM events").fetchone()[0]
    )
    n.notify()
    for _ in range(200):
        await asyncio.sleep(0.01)
        if n.cursor >= tail and not n._inflight:
            return
    raise AssertionError(f"notifier never settled (cursor={n.cursor}, tail={tail})")
