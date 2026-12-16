"""An ask's record (`agent_asks`): written once, decided once, ended wherever its turn ends."""

from __future__ import annotations

import pytest
from support.asks import decisions
from support.sessions import _exit, _session
from support.store_fixtures import mk_item

from kraft import events, store
from kraft.store import asks


@pytest.fixture
async def database(database):
    await mk_item(database)
    await _session(database, "s1", node_id="verify", hook_point="escalation")
    return database


def _make(database, call="c1", sid="s1", ask_s=300.0, frame=None):
    return database.write(
        lambda c: asks.create(
            c,
            "w1",
            session_id=sid,
            node_id="verify",
            frame_id=frame or f"ask-{call}",
            call_id=call,
            tools=["Bash"],
            title="run",
            text='{"cmd":"ls"}',
            sha="sha",
            why="Bash is not in verify's allowed_tools",
            ask_s=ask_s,
        )
    )


def _row(database, ask_id):
    return database.read(
        lambda c: c.execute("SELECT * FROM agent_asks WHERE id = ?", (ask_id,)).fetchone()
    )


def _answer(database, ask_id, allow=True, device="d1"):
    return database.write(
        lambda c: asks.answer(c, "w1", ask_id, allow=allow, device_id=device, device_agent="UA")
    )


async def test_an_ask_is_recorded_once_with_agent_asking_and_no_arguments(database):
    first = await _make(database)
    assert await _make(database) is None  # a re-sent frame changes nothing
    assert await _make(database, call="c2") is not None
    evs = [e for e in database.read(lambda c: events.read_after(c, 0, "w1"))]
    asking = [e for e in evs if e["type"] == "agent_asking"]
    assert len(asking) == 2
    assert asking[0]["payload"] == {"ask_id": first, "session_id": "s1", "node_id": "verify"}
    assert _row(database, first)["state"] == "pending"


async def test_an_agent_that_reuses_a_call_id_for_a_later_ask_gets_a_card_for_it(database):
    first = await _make(database, call="c1", frame="ask-1")
    again = await _make(database, call="c1", frame="ask-2")  # a continuation, the same call id
    assert again is not None and again != first
    assert await _make(database, call="c1", frame="ask-2") is None  # the re-sent frame


async def test_the_first_answer_wins_and_names_who_and_where(database):
    ask_id = await _make(database)
    won = await _answer(database, ask_id, allow=True, device="d1")
    assert won["state"] == "allowed" and won["device_id"] == "d1"
    assert await _answer(database, ask_id, allow=False, device="d2") == "allowed"  # the loser
    row = _row(database, ask_id)
    assert (row["state"], row["decided_by"], row["device_id"], row["device_agent"]) == (
        "allowed",
        "person",
        "d1",
        "UA",
    )
    assert [(d["decision"], d["decided_by"]) for d in decisions(database)] == [("allow", "person")]


async def test_a_deny_is_recorded_as_denied(database):
    ask_id = await _make(database)
    await _answer(database, ask_id, allow=False)
    assert _row(database, ask_id)["state"] == "denied"
    assert decisions(database)[0]["decision"] == "deny"


async def test_an_answer_for_another_item_or_an_unknown_id_is_unknown(database):
    ask_id = await _make(database)
    other = await database.write(
        lambda c: asks.answer(c, "w2", ask_id, allow=True, device_id=None, device_agent=None)
    )
    assert other == "unknown"
    assert await _answer(database, "nope") == "unknown"
    assert _row(database, ask_id)["state"] == "pending"


async def test_a_late_answer_is_refused_and_ends_the_ask_as_a_timeout(database):
    ask_id = await _make(database, ask_s=-1.0)  # its time was up before anyone saw it
    assert await _answer(database, ask_id) == "expired"
    row = _row(database, ask_id)
    assert (row["state"], row["decided_by"]) == ("expired", "timeout")
    assert [d["decided_by"] for d in decisions(database)] == ["timeout"]


async def test_a_pending_ask_past_its_time_reads_as_expired_without_a_write(database):
    ask_id = await _make(database, ask_s=-1.0)
    shown = database.read(lambda c: asks.for_item(c, "w1"))
    assert [(a["state"], a["decided_by"]) for a in shown] == [("expired", "timeout")]
    assert not database.read(lambda c: asks.pending(c, "w1"))
    assert _row(database, ask_id)["state"] == "pending"  # a read changes nothing
    await database.write(lambda c: asks.expire_all(c))  # the next start writes it
    assert _row(database, ask_id)["decided_by"] == "restart"


async def test_an_allow_the_agent_never_got_is_rewritten_as_lost(database):
    ask_id = await _make(database)
    await _answer(database, ask_id, allow=True)
    assert await database.write(lambda c: asks.lose(c, "w1", ask_id))
    row = _row(database, ask_id)
    assert (row["state"], row["decided_by"]) == ("expired", "lost")
    assert [(d["decision"], d["decided_by"]) for d in decisions(database)] == [
        ("allow", "person"),
        ("deny", "lost"),
    ]
    assert not await database.write(lambda c: asks.lose(c, "w1", ask_id))  # once


def _ended_by(how):
    """Each road a turn's asks can leave by: (a write, who decided)."""
    return {
        "done": (lambda c: store.session_exited(c, "s1", "done", work_item_id="w1"), "turn"),
        "failed": (lambda c: store.session_exited(c, "s1", "failed", work_item_id="w1"), "turn"),
        "restart": (
            lambda c: store.session_exited(
                c, "s1", "failed", work_item_id="w1", reason="Kraft restarted"
            ),
            "restart",
        ),
        "stop": (lambda c: store.stop_escalation_session(c, "w1", "s1", by_person=True), "stop"),
        "pause": (lambda c: store.pause_work_item(c, "w1", ["s1"]), "stop"),
        "unknown": (lambda c: store.session_unknown(c, "s1", work_item_id="w1"), "restart"),
        "sweep": (lambda c: asks.expire_all(c), "restart"),
        "capped": (
            lambda c: store.mark_sessions_capped_out(c, "w1", "verify", ["escalation"]),
            "turn",
        ),
    }[how]


@pytest.mark.parametrize(
    "how", ["done", "failed", "restart", "stop", "pause", "unknown", "sweep", "capped"]
)
async def test_every_way_a_turn_ends_expires_its_asks_once(database, how):
    ask_id = await _make(database)
    write, by = _ended_by(how)
    await database.write(write)
    await database.write(write)  # a second exit changes nothing
    row = _row(database, ask_id)
    assert (row["state"], row["decided_by"]) == ("expired", by)
    assert [d["decided_by"] for d in decisions(database)] == [by]
    assert not database.read(lambda c: asks.pending(c, "w1"))


async def test_a_decided_ask_is_not_expired_by_its_turns_end(database):
    ask_id = await _make(database)
    await _answer(database, ask_id, allow=True)
    await _exit(database, "s1", "done")
    assert _row(database, ask_id)["state"] == "allowed"
    assert len(decisions(database)) == 1


async def test_a_decided_ask_shows_only_the_start_of_a_long_input(database):
    ask_id = await database.write(
        lambda c: asks.create(
            c,
            "w1",
            session_id="s1",
            node_id="verify",
            frame_id="ask-1",
            call_id="c9",
            tools=["Bash"],
            title="t",
            text="x" * 5000,
            sha="s",
            why="w",
            ask_s=300,
        )
    )
    full = database.read(lambda c: asks.for_item(c, "w1"))[0]["input"]
    assert len(full) == 5000  # pending: all of it
    await _answer(database, ask_id, allow=False)
    shown = database.read(lambda c: asks.for_item(c, "w1"))[0]["input"]
    assert len(shown) == asks.DECIDED_INPUT
