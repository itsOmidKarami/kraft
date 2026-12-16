"""The desk: where a driver's `ask` frame is read, recorded, timed and answered
(`kraft.asks`). The link is a stand-in that records what it was sent and can fail."""

from __future__ import annotations

import pytest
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
async def desk(database):
    await mk_item(database)
    await _session(database, "s1", node_id="verify", hook_point="escalation")
    link = Link(database)

    async def classify(wid, sid, tool, also, raw):
        return True

    asks_mod.install(classify)
    made = asks_mod.open_desk(database, link, "w1", "s1")
    yield made
    made.close()
    asks_mod.install(None)
    asks_mod.drop_all()


def frame(call="c1", raw=None, **over):
    text = driver.canonical(raw or {"command": "ls"})
    return {
        "t": "ask",
        "id": "ask-1",
        "call": call,
        "tool": "Bash",
        "names": ["Bash"],
        "title": "ls",
        "input": text,
        "sha": driver.digest(text),
        "why": "Bash is not in verify's allowed_tools",
        "ask_s": 300.0,
        **over,
    }


def rows(database):
    return [dict(r) for r in database.read(lambda c: c.execute("SELECT * FROM agent_asks"))]


def decisions(database):
    return [
        e["payload"]
        for e in database.read(lambda c: events.read_after(c, 0, "w1"))
        if e["type"] == "permission_decision"
    ]


async def test_a_frame_is_recorded_once_announced_and_timed(database, desk):
    await desk.feed(frame(ask_s=0.1))
    await desk.feed(frame(ask_s=0.1))  # the driver re-sends until answered
    [row] = rows(database)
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
    [row] = rows(database)
    assert (row["state"], row["decided_by"]) == ("expired", "timeout")
    assert [d["decided_by"] for d in decisions(database)] == ["timeout"]


@pytest.mark.parametrize(
    "over",
    [
        pytest.param({"sha": "0" * 64}, id="the-digest-is-not-the-arguments"),
        pytest.param({"input": '{"command": "ls"}'}, id="not-the-canonical-text"),
        pytest.param({"input": "[1]", "sha": driver.digest("[1]")}, id="not-an-object"),
        pytest.param({"input": "{}", "sha": driver.digest("{}")}, id="empty-arguments"),
        pytest.param({"input": "nope", "sha": driver.digest("nope")}, id="not-json"),
    ],
)
async def test_a_frame_that_does_not_hold_up_is_refused_by_policy(database, desk, over):
    f = frame(**over)
    await desk.feed(f)
    assert rows(database) == []  # nothing recorded, so nothing for a person to see
    [out] = desk.link.sent
    assert (out["allow"], out["by"], out["id"], out["sha"]) == (False, "policy", "ask-1", f["sha"])
    [d] = decisions(database)
    assert (d["decision"], d["decided_by"], d["tool"]) == ("deny", "policy", "Bash")


async def test_the_desk_asks_the_policy_again_whatever_the_driver_says(database, desk):
    async def never(*_):
        return False

    asks_mod.install(never)
    await desk.feed(frame())
    assert rows(database) == [] and desk.link.sent[0]["by"] == "policy"
    asks_mod.install(None)  # no policy to ask is no ask
    await desk.feed(frame(call="c2"))
    assert rows(database) == []


async def test_a_frame_for_a_turn_that_is_not_running_is_refused(database, desk):
    await database.write(lambda c: c.execute("UPDATE worker_sessions SET status = 'done'"))
    await desk.feed(frame())
    assert rows(database) == [] and desk.link.sent[0]["by"] == "policy"


async def test_nothing_that_is_not_an_ask_frame_records_or_answers(database, desk):
    await desk.feed({"t": "ask"})
    await desk.feed({"t": "ask", "id": 1, "call": "c", "input": "{}", "sha": "x", "names": []})
    await desk.feed({"t": "other"})
    assert rows(database) == [] and desk.link.sent == []


async def test_a_person_answers_once_and_the_driver_is_told_after_the_commit(database, desk):
    await desk.feed(frame())
    [row] = rows(database)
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
    await desk.feed(frame())
    [row] = rows(database)
    desk.link.fail = failure
    got = await desk.answer(row["id"], allow=True, device_id="dev-12345", device_agent=None)
    assert got.won is False and got.state == "expired" and "could not reach" in got.why
    [row] = rows(database)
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
    await desk.feed(frame(ask_s=60))
    await desk.feed({"t": "ask_end", "id": "ask-1", "why": why})
    [row] = rows(database)
    assert (row["state"], row["decided_by"]) == ("expired", by)
    assert desk.link.sent == []  # the driver ended it; there is nobody to tell
    assert desk._timers == {}  # and no clock left to run


async def test_with_no_desk_an_ask_is_ended_not_answered(database, desk):
    await desk.feed(frame())
    [row] = rows(database)
    asks_mod.drop_all()  # the launch is over
    got = await asks_mod.answer(
        database, "w1", row["id"], allow=True, device_id="dev-12345", device_agent=None
    )
    assert got == asks_mod.Answered(False, "expired")
    assert [r["decided_by"] for r in rows(database)] == ["turn"]
    unknown = await asks_mod.answer(
        database, "w1", "nope", allow=True, device_id="dev-12345", device_agent=None
    )
    assert unknown == asks_mod.Answered(False, "unknown")


async def test_a_frame_for_an_item_with_no_desk_is_dropped(database, desk):
    asks_mod.drop_all()
    await asks_mod.feed("w1", frame())
    assert rows(database) == []


async def test_a_desk_whose_driver_lost_its_control_pipes_is_not_found(database, desk):
    assert asks_mod.desk_for("w1") is desk
    desk.link.control = False
    assert asks_mod.desk_for("w1") is None


def test_the_one_switch_is_the_drivers():
    assert asks_mod.enabled() is driver.ENABLED is False
