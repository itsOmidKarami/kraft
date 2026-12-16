"""The desk: where a driver's `ask` frame is read, recorded, timed and answered
(`kraft.asks`). The link is a stand-in that records what it was sent and can fail."""

from __future__ import annotations

import pytest
from support.asks import (  # noqa: F401 -- asks_desk is the fixture
    ask_frame,
    asked,
    asks_desk,
    decisions,
    person_turn,
)
from support.remote import until
from support.sessions import _session
from support.store_fixtures import mk_item

from kraft import asks as asks_mod
from kraft import events
from kraft.acp import asks as driver
from kraft.remote import protocol
from kraft.remote.local_link import SendResult


class Link:
    """What the desk sends through: frames kept in order, a send that can fail, and what the
    database held at the moment of each send (an answer must be committed before it is sent)."""

    def __init__(self, database) -> None:
        self.database, self.sent, self.fail, self.states = database, [], None, []
        self.control = True

    def has_control(self, ref: str) -> bool:
        return self.control

    async def send(self, ref: str, body: dict) -> SendResult:
        self.states.append(
            [r[0] for r in self.database.read(lambda c: c.execute("SELECT state FROM agent_asks"))]
        )
        if self.fail == "closed":
            raise protocol.Closed("gone")
        if self.fail == "refused":
            return SendResult(False, "queue full")
        self.sent.append(body)
        return SendResult(True)


@pytest.fixture
async def desk(database, request):
    request.getfixturevalue("asks_desk")
    await mk_item(database)
    await _session(database, "s1", node_id="verify", hook_point="escalation")
    await person_turn(database)
    made = asks_mod.open_desk(database, Link(database), "w1", "s1")
    yield made
    made.close()


async def test_an_older_launch_ending_leaves_the_newer_launchs_desk(database, desk):
    # An open agent launched as s0 finishing after the item's next launch (s1) opened its desk.
    asks_mod.close_desk("w1", "s0")
    assert asks_mod._desks.get("w1") is desk and not desk.closed
    asks_mod.close_desk("w1", "s1")
    assert "w1" not in asks_mod._desks and desk.closed


async def test_a_frame_is_recorded_once_announced_and_timed(database, desk):
    await desk.feed(ask_frame(ask_s=0.1))
    await desk.feed(ask_frame(ask_s=0.1))  # the driver re-sends until answered
    [row] = asked(database)
    assert (row["state"], row["call_id"], row["input"], row["tools"]) == (
        "pending",
        "c1",
        '{"command":"ls"}',
        '["Bash"]',
    )
    types = [e["type"] for e in database.read(lambda c: events.read_after(c, 0, "w1"))]
    assert types.count("agent_asking") == 1

    await until(lambda: desk.link.sent)  # nobody answered: the clock does
    [out] = desk.link.sent
    assert out == {
        "t": "answer",
        "id": "ask-1",
        "allow": False,
        "sha": row["input_sha"],
        "by": "timeout",
    }
    [row] = asked(database)
    assert (row["state"], row["decided_by"]) == ("expired", "timeout")
    assert [d["decided_by"] for d in decisions(database)] == ["timeout"]


@pytest.mark.parametrize(
    "over",
    [
        pytest.param({"sha": "0" * 64}, id="the-digest-is-not-the-arguments"),
        pytest.param(
            {"input": '{"command": "ls"}', "sha": driver.digest('{"command": "ls"}')},
            id="not-the-canonical-text",
        ),
        pytest.param({"input": "[1]", "sha": driver.digest("[1]")}, id="not-an-object"),
        pytest.param({"input": "{}", "sha": driver.digest("{}")}, id="empty-arguments"),
        pytest.param({"input": "nope", "sha": driver.digest("nope")}, id="not-json"),
    ],
)
async def test_a_frame_that_does_not_hold_up_is_refused_by_policy(database, desk, over):
    f = ask_frame(**over)
    await desk.feed(f)
    assert asked(database) == []  # nothing recorded, so nothing for a person to see
    [out] = desk.link.sent
    assert (out["allow"], out["by"], out["id"], out["sha"]) == (False, "policy", "ask-1", f["sha"])
    [d] = decisions(database)
    assert (d["decision"], d["decided_by"], d["tool"]) == ("deny", "policy", "Bash")


async def test_the_desk_asks_the_policy_again_whatever_the_driver_says(database, desk):
    async def never(*_):
        return False

    asks_mod.install(never)
    await desk.feed(ask_frame())
    assert asked(database) == [] and desk.link.sent[0]["by"] == "policy"
    asks_mod.install(None)  # no policy to ask is no ask
    await desk.feed(ask_frame(call="c2"))
    assert asked(database) == []


async def test_a_frame_for_a_turn_that_is_not_running_is_refused(database, desk):
    await database.write(lambda c: c.execute("UPDATE worker_sessions SET status = 'done'"))
    await desk.feed(ask_frame())
    assert asked(database) == [] and desk.link.sent[0]["by"] == "policy"


def _idle_open_agent(c):
    c.execute(
        "INSERT INTO open_agents (work_item_id, thread, job_ref, launch_session_id, launch_key, "
        "policy_hash, harness, created_at) VALUES ('w1', 1, 'j', 's1', '{}', 'h', 'fake', 'now')"
    )


def _automatic(c):
    c.execute("UPDATE events SET payload = json_set(payload, '$.auto', json('true'))")


@pytest.mark.parametrize(
    "setup",
    [
        pytest.param(_idle_open_agent, id="an-idle-open-agent-has-no-turn"),
        pytest.param(_automatic, id="an-automatic-turn-is-not-a-persons"),
    ],
)
async def test_a_frame_with_no_person_turn_to_ask_in_is_refused(database, desk, setup):
    await database.write(setup)
    await desk.feed(ask_frame())
    assert asked(database) == [] and desk.link.sent[0]["by"] == "policy"


async def test_the_turn_is_the_launch_only_while_no_open_agent_holds_it(database, desk):
    assert desk.turn() == "s1"  # a one-shot turn is its own
    await database.write(_idle_open_agent)
    assert desk.turn() is None
    await database.write(lambda c: c.execute("UPDATE open_agents SET current_turn_sid = 's2'"))
    assert desk.turn() == "s2"


async def test_a_desk_closed_after_the_row_was_written_starts_no_clock(database, desk):
    class Closing:
        """The database, but the launch ends right after the ask's write."""

        read = staticmethod(database.read)

        async def write(self, fn):
            got = await database.write(fn)
            desk.close()
            return got

    desk.db = Closing()
    await desk.feed(ask_frame())
    assert len(asked(database)) == 1 and desk._timers == {}


async def test_an_answer_that_lost_to_the_clock_tells_the_driver_it_timed_out(database, desk):
    await desk.feed(ask_frame())  # its own clock is 300 s away
    [row] = asked(database)
    await database.write(lambda c: c.execute("UPDATE agent_asks SET expires_at = '2000-01-01'"))
    got = await desk.answer(row["id"], allow=True, device_id="dev-12345", device_agent=None)
    assert got == asks_mod.Answered(False, "expired")
    assert desk.link.sent == [
        {"t": "answer", "id": "ask-1", "allow": False, "sha": row["input_sha"], "by": "timeout"}
    ]
    assert desk._timers == {}
    [row] = asked(database)
    assert (row["state"], row["decided_by"]) == ("expired", "timeout")


async def test_while_asking_is_off_a_frame_records_and_answers_nothing(database, desk, monkeypatch):
    monkeypatch.setattr(driver, "ENABLED", False)
    await desk.feed(ask_frame())
    await asks_mod.feed("w1", ask_frame(call="c2"))
    assert asked(database) == [] and desk.link.sent == []


async def test_nothing_that_is_not_an_ask_frame_records_or_answers(database, desk):
    await desk.feed({"t": "ask"})
    await desk.feed({"t": "ask", "id": 1, "call": "c", "input": "{}", "sha": "x", "names": []})
    await desk.feed({"t": "other"})
    assert asked(database) == [] and desk.link.sent == []


async def test_a_person_answers_once_and_the_driver_is_told_after_the_commit(database, desk):
    await desk.feed(ask_frame())
    [row] = asked(database)
    won = await desk.answer(row["id"], allow=True, device_id="dev-12345", device_agent="UA")
    assert won == asks_mod.Answered(True, "allowed")
    assert desk.link.states == [["allowed"]]  # the row was written before the frame went
    assert desk.link.sent == [
        {"t": "answer", "id": "ask-1", "allow": True, "sha": row["input_sha"], "by": "person"}
    ]
    lost = await desk.answer(row["id"], allow=False, device_id="dev-67890", device_agent="UA")
    assert lost == asks_mod.Answered(False, "allowed")
    assert len(desk.link.sent) == 1  # the loser told the driver nothing


@pytest.mark.parametrize("failure", ["closed", "refused"])
async def test_an_answer_the_driver_never_got_is_rewritten_as_lost(database, desk, failure):
    await desk.feed(ask_frame())
    [row] = asked(database)
    desk.link.fail = failure
    got = await desk.answer(row["id"], allow=True, device_id="dev-12345", device_agent=None)
    assert got.won is False and got.state == "expired" and "could not reach" in got.why
    [row] = asked(database)
    assert (row["state"], row["decided_by"]) == ("expired", "lost")
    assert [(d["decision"], d["decided_by"]) for d in decisions(database)] == [
        ("allow", "person"),
        ("deny", "lost"),
    ]


@pytest.mark.parametrize(
    ("why", "by"),
    [("withdrawn", "withdrawn"), ("cancelled", "stop"), ("timeout", "timeout"), ("ended", "turn")],
)
async def test_the_drivers_ask_end_ends_the_ask_and_says_why(database, desk, why, by):
    await desk.feed(ask_frame(ask_s=60))
    await desk.feed({"t": "ask_end", "id": "ask-1", "why": why})
    [row] = asked(database)
    assert (row["state"], row["decided_by"]) == ("expired", by)
    assert desk.link.sent == []  # the driver ended it; there is nobody to tell
    assert desk._timers == {}  # and no clock left to run


async def test_with_no_desk_an_ask_is_ended_not_answered(database, desk):
    await desk.feed(ask_frame())
    [row] = asked(database)
    asks_mod.drop_all()  # the launch is over
    got = await asks_mod.answer(
        database, "w1", row["id"], allow=True, device_id="dev-12345", device_agent=None
    )
    assert got == asks_mod.Answered(False, "expired")
    assert [r["decided_by"] for r in asked(database)] == ["turn"]
    unknown = await asks_mod.answer(
        database, "w1", "nope", allow=True, device_id="dev-12345", device_agent=None
    )
    assert unknown == asks_mod.Answered(False, "unknown")


async def test_a_frame_for_an_item_with_no_desk_is_dropped(database, desk):
    asks_mod.drop_all()
    await asks_mod.feed("w1", ask_frame())
    assert asked(database) == []


async def test_a_desk_whose_driver_lost_its_control_pipes_is_not_found(database, desk):
    assert asks_mod.desk_for("w1") is desk
    desk.link.control = False
    assert asks_mod.desk_for("w1") is None


def test_the_one_switch_is_the_drivers():
    assert asks_mod.enabled() is driver.ENABLED is False
