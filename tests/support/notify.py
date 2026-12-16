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
