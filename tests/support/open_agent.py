"""A real open agent over the fake driver: `_run_task(open_agent=...)` through the local link
(`DirectLink`, installed by `support.local_worker`), the supervisor it hands the launch to, and the
closer a running server installs. The driver is `support/open_driver.py`, scripted per message."""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
from pathlib import Path

import pytest

from kraft import ids, item_paths, open_agents, store, supervisor
from kraft.adapters import subprocess as sp
from support.local_worker import open_driver_argv
from support.worktree import make_item


def agent_record(database):
    """The item `w1`'s open-agent record, or None."""
    return database.read(lambda c: store.agents.get(c, "w1"))


class OpenRig:
    """`await rig(script)` starts an open agent for item `w1` and returns its `Supervisor`, its
    first turn running; `sup.first` is the `run_task` call, which ends with that turn.
    `await rig.turn(sup, sid, prompt)` starts a later turn on a row of its own, as delivery will."""

    def __init__(self, database, run_dirs, tmp_path: Path) -> None:
        self.database, self.run_dirs, self.tmp_path = database, run_dirs, tmp_path
        self.started: list[supervisor.Supervisor] = []

    async def __call__(
        self,
        script: list[dict],
        *,
        sid: str = "s1",
        reader: str = "claude-stream-json",
        prompt: str = "go",
        policy_hash: str = "h",
        harness: str = "fake",
        **kw,
    ) -> supervisor.Supervisor:
        before = len(self.started)
        spec = supervisor.OpenSpec(
            thread=1,
            job_ref=ids.session_ref("w1", sid),
            policy_hash=policy_hash,
            harness=harness,
            prompt=prompt,
        )
        first = asyncio.ensure_future(
            sp.run_task(
                self.database,
                self.run_dirs,
                session_id=sid,
                work_item_id="w1",
                node_id="escalate",
                hook_point="escalate",
                cwd=self.tmp_path,
                cmd=kw.pop("cmd", None) or open_driver_argv(script),
                reader=reader,
                require_result_file=True,
                open_agent=spec,
                flush_grace=0,
                group_kill_grace=2.0,
                **kw,
            )
        )
        async with asyncio.timeout(10):
            # An agent that dies at once is still here, its first turn begun.
            while len(self.started) <= before or self.started[-1].turns == 0:
                if first.done():
                    first.result()
                    raise AssertionError("the launch ended before its agent opened")
                await asyncio.sleep(0.02)
        sup = self.started[-1]
        sup.first = first
        return sup

    async def stuck(self) -> None:
        """Item `w1` as a stopped item with a chain, the shape an escalation turn (and so a
        delivered one) needs: a node to stand on and a policy to run under."""
        from support.escalate import _CHAIN

        def make(c):
            c.execute(
                "UPDATE work_items SET materialized_chain = ? WHERE id = 'w1'", (_CHAIN.to_json(),)
            )
            store.enter_node(c, "w1", "implementation")
            store.mark_needs_human(c, "w1", "implementation", "stuck", kind="failed")

        await self.database.write(make)

    async def turn(self, sup: supervisor.Supervisor, sid: str, prompt: str = "next", **kw):
        files = item_paths.session_files(self.run_dirs, "w1", sid)
        files.folder.mkdir(parents=True, exist_ok=True)
        launch = sup.launch

        def make(c):
            store.create_session(
                c,
                id=sid,
                work_item_id="w1",
                node_id="escalate",
                hook_point="escalate",
                log_path=str(files.log),
                result_path=str(launch.result_path),
            )
            store.session_running(c, sid, launch.proc.pid, None, work_item_id="w1")

        await self.database.write(make)
        await self.database.write(lambda c: store.agents.set_turn(c, "w1", sid))
        return await sup.begin_turn(sid, files.log, prompt, **kw)

    async def end(self) -> None:
        # An agent a test launched some other way (`escalate.dispatch`) has no `first`.
        firsts = [s.first for s in self.started if hasattr(s, "first")]
        for sup in self.started:
            with contextlib.suppress(OSError):
                os.killpg(sup.launch.pgid, signal.SIGKILL)
        for first in firsts:
            first.cancel()
        await supervisor.stop_all()
        for task in list(open_agents._closing.values()):
            task.cancel()
        await asyncio.gather(*firsts, *open_agents._closing.values(), return_exceptions=True)
        supervisor._registry.clear()
        open_agents.install(None)


@pytest.fixture(name="open_agent")
async def fixture_open_agent(database, run_dirs, tmp_path, monkeypatch):
    await make_item(database, "/r")
    open_agents.install(supervisor.SupervisorCloser(database, run_dirs))
    rig = OpenRig(database, run_dirs, tmp_path)
    start = supervisor.Supervisor.start

    def started(self):
        rig.started.append(self)
        start(self)

    monkeypatch.setattr(supervisor.Supervisor, "start", started)
    yield rig
    await rig.end()
