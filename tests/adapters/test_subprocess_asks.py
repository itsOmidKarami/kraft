"""A person's escalation turn (`run_task(asks=True)`): its driver's `ask` frames reach a desk
through a subscription made before the spawn, and the desk goes with the launch."""

from __future__ import annotations

import asyncio
import json
import shlex

import pytest
from support.asks import asked, asks_desk, person_turn  # noqa: F401 -- asks_desk is the fixture
from support.local_worker import driver_argv
from support.remote import until
from support.worktree import make_item

from kraft import asks as asks_mod
from kraft.acp import asks as driver
from kraft.adapters import subprocess as sp

_TEXT = driver.canonical({"command": "ls"})
_FRAME = {
    "t": "ask",
    "id": "ask-1",
    "call": "c1",
    "tool": "Bash",
    "names": ["Bash"],
    "title": "ls",
    "input": _TEXT,
    "sha": driver.digest(_TEXT),
    "why": "Bash is not in the allowed tools",
    "ask_s": 300.0,
}


pytestmark = pytest.mark.usefixtures("asks_desk")


def _launch(database, run_dirs, tmp_path, script, **kw):
    return asyncio.ensure_future(
        sp.run_task(
            database,
            run_dirs,
            session_id="s1",
            work_item_id="w1",
            node_id="verify",
            hook_point="escalation",
            cwd=tmp_path,
            cmd=driver_argv(script),
            driver=True,
            poll_s=0.02,
            flush_grace=0,
            group_kill_grace=2.0,
            **kw,
        )
    )


def _say(frame: dict) -> str:
    return f"say {shlex.quote(json.dumps(frame))}; "


async def test_a_one_shot_turn_has_its_ask_recorded_and_its_answer_delivered(
    database, run_dirs, tmp_path
):
    await make_item(database, "/r")
    await person_turn(database)
    run = _launch(
        database, run_dirs, tmp_path, _say(_FRAME) + 'read x <&$IN; echo "got $x"', asks=True
    )
    await until(lambda: asked(database))
    [row] = asked(database)
    assert (row["state"], row["session_id"], row["input"]) == ("pending", "s1", _TEXT)

    got = await asks_mod.answer(
        database, "w1", row["id"], allow=True, device_id="dev-12345", device_agent=None
    )
    assert got.won
    assert await asyncio.wait_for(run, 10) == "done"
    log = database.read(
        lambda c: c.execute("SELECT log_path FROM worker_sessions WHERE id = 's1'").fetchone()[0]
    )
    answer = next(
        json.loads(line.removeprefix("got "))
        for line in open(log).read().splitlines()
        if line.startswith("got ")
    )
    assert answer == {
        "t": "answer",
        "id": "ask-1",
        "allow": True,
        "sha": _FRAME["sha"],
        "by": "person",
    }


async def test_a_turn_not_marked_for_asks_has_no_desk_and_records_none(
    database, run_dirs, tmp_path
):
    await make_item(database, "/r")
    run = _launch(database, run_dirs, tmp_path, _say(_FRAME) + "sleep 0.3")
    await asyncio.sleep(0.15)
    assert asks_mod.desk_for("w1") is None and asked(database) == []
    await asyncio.wait_for(run, 10)
    assert asked(database) == []


async def test_the_desk_and_the_asks_of_a_launch_end_with_it(database, run_dirs, tmp_path):
    await make_item(database, "/r")
    await person_turn(database)
    run = _launch(database, run_dirs, tmp_path, _say(_FRAME) + "sleep 0.3", asks=True)
    await until(lambda: asked(database))
    assert asks_mod.desk_for("w1") is not None
    await asyncio.wait_for(run, 10)
    assert "w1" not in asks_mod._desks  # closed, not left for the next launch to replace
    [row] = asked(database)
    assert (row["state"], row["decided_by"]) == ("expired", "turn")  # nobody can answer it now


async def test_while_asking_is_off_a_turn_gets_no_desk_whatever_its_driver_says(
    database, run_dirs, tmp_path, monkeypatch
):
    monkeypatch.setattr(driver, "ENABLED", False)
    await make_item(database, "/r")
    run = _launch(database, run_dirs, tmp_path, _say(_FRAME) + "sleep 0.3", asks=True)
    await asyncio.sleep(0.15)
    assert asks_mod.desk_for("w1") is None and asked(database) == []
    await asyncio.wait_for(run, 10)
    assert asked(database) == []


async def test_an_open_agents_desk_has_no_reader_to_wait_for(database, run_dirs):
    desk = asks_mod.open_desk(database, None, "w1", "s1")
    await sp._end_desk(desk, None)
    assert desk.closed and "w1" not in asks_mod._desks
