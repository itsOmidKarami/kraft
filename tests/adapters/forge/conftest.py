"""Shared setup for the forge adapter tests: stub CLIs on PATH, and one forge
node run against a fake through `forge.run_task`."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from support.forge_over_http import fixture_cli  # noqa: F401
from support.harness import own_files

from kraft import events
from kraft.adapters import forge

from .nodes import back_half


class ForgeRun:
    """`await run(fake, handler, sid, **run_task_kwargs)`: one forge node for
    work item `w1`, with `forge.run.resolve` answering `fake`.

    Returns `(returned status, recorded session status)`. Defaults are the
    `mr_checks` node on branch `kraft/w1` in `tmp_path`, against the fake
    backend; `merge_watch` gets its own node and `orig_repo` unless given.
    """

    def __init__(self, database, run_dirs, item_on, tmp_path, monkeypatch):
        self.database, self.run_dirs = database, run_dirs
        self._item_on, self._tmp_path, self._monkeypatch = item_on, tmp_path, monkeypatch
        self.item = None

    async def __call__(self, fake, handler: str, sid: str = "s1", *, repo=None, **kw):
        repo = Path(repo or self._tmp_path)
        self._monkeypatch.setattr(forge.run, "resolve", lambda name: fake)
        if self.item is None:
            self.item = await self._item_on(back_half(), repo=repo)
        if handler == "merge_watch":
            kw = {
                "node_id": "post_merge_watch",
                "hook_point": "on.merge.watch",
                "orig_repo": repo,
                **kw,
            }
        kw = {"node_id": "mr_checks", "hook_point": "on.ci.poll", "backend": "fake", **kw}
        returned = await forge.run_task(
            self.database,
            self.run_dirs,
            session_id=sid,
            work_item_id="w1",
            handler=handler,
            repo=repo,
            **{"branch": "kraft/w1", "title": "t", **kw},
        )
        row = self.database.read(
            lambda c: c.execute(
                "SELECT status FROM worker_sessions WHERE id = ?", (sid,)
            ).fetchone()
        )
        return returned, row["status"] if row else None

    def log(self, sid: str) -> str:
        return own_files(self.run_dirs, sid).log.read_text()

    def events(self, type: str) -> list[dict]:
        evts = self.database.read(lambda c: events.read_after(c, 0, "w1"))
        return [e["payload"] for e in evts if e["type"] == type]

    def sessions(self) -> list[dict]:
        return self.item.sessions()


@pytest.fixture
def run_forge(database, run_dirs, item_on, tmp_path, monkeypatch) -> ForgeRun:
    return ForgeRun(database, run_dirs, item_on, tmp_path, monkeypatch)


class MockHttp:
    """`httpx.MockTransport` over a route table or a handler, listing each request.

    `routes` maps `(method, url without query)` to an answer or a list of answers used in
    turn. An answer is a status, `(status, json[, headers])`, an `httpx.Response`, or an
    exception to raise. `handler(request)` replaces the table. An unrouted request fails the
    test."""

    def __init__(self, routes=None, handler=None):
        self.requests: list[httpx.Request] = []
        self._routes, self._handler = {k: v for k, v in (routes or {}).items()}, handler
        self.transport = httpx.MockTransport(self._answer)

    def _answer(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self._handler:
            return self._handler(request)
        key = (request.method, str(request.url.copy_with(query=None)))
        assert key in self._routes, f"unrouted {key}"
        out = self._routes[key]
        if isinstance(out, list):
            out = out.pop(0) if len(out) > 1 else out[0]
        if isinstance(out, BaseException):
            raise out
        if isinstance(out, httpx.Response):
            return out
        status, *rest = (out,) if isinstance(out, int) else out
        body, headers = (rest + [None, None])[:2]
        return httpx.Response(status, json=body, headers=headers)


@pytest.fixture
def mock_http() -> type[MockHttp]:
    return MockHttp
