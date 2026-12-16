"""`agent_asks.tick`: every timer of an ask, and of a held page, at a `now`
the test passes."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from support.agent_asks import GATE, HOLDER, Clock, fixture_open_ask

from kraft import agent_asks, events, store
from kraft.agent_asks import Listening

T0 = "T0"
ANSWER_BY = "ANSWER_BY"
BOOT = "BOOT"


class Notifier:
    def __init__(self) -> None:
        self.held: dict[int, dict] = {}
        self.released: list[int] = []

    def release(self, seq: int) -> None:
        self.held.pop(seq, None)
        self.released.append(seq)


async def _take(st, ask, clock, database):
    await database.write(lambda c: agent_asks.take_ask(c, ask["ask_id"]))


async def taken_and_listening(st, ask, clock, database):
    await _take(st, ask, clock, database)
    st.listening.heard(HOLDER, stream=True)


async def taken_last_heard_at_120(st, ask, clock, database):
    await _take(st, ask, clock, database)
    clock.at = st.t0 + 120
    st.listening.heard(HOLDER)


async def restart_after_take(st, ask, clock, database):
    await _take(st, ask, clock, database)
    clock.at = st.boot
    st.listening = Listening(clock=clock)


async def restart_untaken(st, ask, clock, database):
    clock.at = st.boot
    st.listening = Listening(clock=clock)


async def deadline_handed(st, ask, clock, database):
    await taken_and_listening(st, ask, clock, database)
    await database.write(lambda c: agent_asks.hand_back(c, ask["ask_id"], "deadline"))


async def deadline_handed_then_revoked(st, ask, clock, database):
    await deadline_handed(st, ask, clock, database)
    await revoke_grant(st, ask, clock, database)


async def revoke_grant(st, ask, clock, database):
    await database.write(lambda c: store.revoke_grant(c, ask["grant_id"]))


async def person_approves(st, ask, clock, database):
    await database.write(lambda c: store.approve_gate(c, "w1", GATE))


async def abandon_item(st, ask, clock, database):
    await database.write(lambda c: store.abandon_work_item(c, "w1", "no longer needed"))


async def cancel_item(st, ask, clock, database):
    await database.write(lambda c: store.end_work_item(c, "w1", "cancel", "no longer needed"))


async def request_again(st, ask, clock, database):
    await database.write(lambda c: store.request_gate(c, "w1", GATE, GATE))


async def agent_verdict_landed(st, ask, clock, database):
    await database.write(
        lambda c: store.approve_gate(
            c, "w1", GATE, by="agent", agent=ask["agent"], ask_id=ask["ask_id"]
        )
    )


def _reasons(database):
    return [
        e["payload"]["reason"]
        for e in database.read(lambda c: events.read_after(c, 0, "w1"))
        if e["type"] == "agent_ask_handed_to_person"
    ]


@pytest.mark.parametrize(
    ("arrange", "at", "outcome", "handed"),
    [
        pytest.param(None, (T0, 299), None, None, id="untaken-inside-five-minutes"),
        pytest.param(None, (T0, 300), "not_taken", "not_taken", id="not-taken"),
        pytest.param(taken_and_listening, (T0, 3000), None, None, id="taken-and-listening"),
        pytest.param(
            taken_last_heard_at_120,
            (T0, 120 + 299),
            None,
            None,
            id="silent-under-five-minutes-keeps-it",
        ),
        pytest.param(
            taken_last_heard_at_120,
            (T0, 120 + 300),
            "stopped_listening",
            "stopped_listening",
            id="stopped-listening",
        ),
        pytest.param(
            restart_after_take,
            (BOOT, 300),
            "stopped_listening",
            "stopped_listening",
            id="restart-five-minutes-after-boot",
        ),
        pytest.param(
            restart_untaken, (BOOT, 299), None, None, id="restart-untaken-waits-for-boot-plus-five"
        ),
        pytest.param(
            taken_and_listening,
            (ANSWER_BY, 0),
            None,
            "deadline",
            id="deadline-hands-back-and-stays-open",
        ),
        pytest.param(deadline_handed, (ANSWER_BY, 3600), None, None, id="deadline-pages-once"),
        pytest.param(
            deadline_handed, (ANSWER_BY, 86400), "undecided", None, id="closes-a-day-after"
        ),
        pytest.param(revoke_grant, (T0, 1), "revoked", "revoked", id="revoked"),
        pytest.param(
            deadline_handed_then_revoked,
            (ANSWER_BY, 60),
            "revoked",
            None,
            id="no-second-page-after-the-deadline",
        ),
        pytest.param(person_approves, (T0, 1), "person_decided", None, id="person-decided"),
        pytest.param(abandon_item, (T0, 1), "stopped", None, id="abandoned"),
        pytest.param(cancel_item, (T0, 1), "stopped", None, id="cancelled"),
        pytest.param(request_again, (T0, 1), "stale", None, id="asked-again"),
        pytest.param(
            agent_verdict_landed, (T0, 1), "approved", None, id="its-own-verdict-closes-approved"
        ),
    ],
)
async def test_tick_hands_back(database, run_dirs, arrange, at, outcome, handed):
    clock = Clock()
    lst, ask = await fixture_open_ask(database, run_dirs, clock)
    t0 = agent_asks._epoch(ask["started_at"])
    marks = {T0: t0, BOOT: t0 + 1000, ANSWER_BY: agent_asks._epoch(ask["answer_by"])}
    st = SimpleNamespace(db=database, listening=lst, notifier=Notifier(), t0=t0, boot=marks[BOOT])
    clock.at = t0
    if arrange is not None:
        await arrange(st, ask, clock, database)
    before = _reasons(database)
    now = marks[at[0]] + at[1]
    clock.at = now
    await agent_asks.tick(st, now)
    assert database.read(lambda c: agent_asks.ask_of(c, ask["ask_id"]))["outcome"] == outcome
    assert _reasons(database)[len(before) :] == ([handed] if handed else [])


def _requested(database):
    (ev,) = [
        e
        for e in database.read(lambda c: events.read_after(c, 0, "w1"))
        if e["type"] == "gate_requested"
    ]
    return ev


async def test_held_without_an_ask_is_released(database, run_dirs):
    """A takeover held, a checkout stop, a queued item, or listening that
    lapsed before `review_gates`: whatever kept the ask from opening, the
    page goes out once `HELD_GRACE_S` has passed."""
    from support.agent_asks import seed_gate

    await seed_gate(database, run_dirs)
    ev = _requested(database)
    st = SimpleNamespace(db=database, listening=Listening(), notifier=Notifier())
    st.notifier.held = {ev["seq"]: ev}
    created = agent_asks._epoch(ev["created_at"])
    await agent_asks.tick(st, created + 59)
    assert st.notifier.released == []
    await agent_asks.tick(st, created + 60)
    assert (st.notifier.released, st.notifier.held) == ([ev["seq"]], {})


@pytest.mark.parametrize("then", ["ask-opened", "person-decided"])
async def test_a_held_page_with_an_ask_or_a_decision_is_dropped_not_sent(database, run_dirs, then):
    clock = Clock()
    lst, ask = await fixture_open_ask(database, run_dirs, clock)
    if then == "person-decided":
        await person_approves(None, ask, clock, database)
    ev = _requested(database)
    st = SimpleNamespace(db=database, listening=lst, notifier=Notifier())
    st.notifier.held = {ev["seq"]: ev}
    await agent_asks.tick(st, agent_asks._epoch(ev["created_at"]) + 61)
    assert (st.notifier.released, st.notifier.held) == ([], {})


async def test_one_bad_ask_stops_no_other_timer_nor_a_held_page(database, run_dirs, monkeypatch):
    clock = Clock()
    lst, ask = await fixture_open_ask(database, run_dirs, clock)
    from support.agent_asks import seed_gate

    await seed_gate(database, run_dirs, "w2")
    (other,) = [
        e
        for e in database.read(lambda c: events.read_after(c, 0, "w2"))
        if e["type"] == "gate_requested"
    ]
    st = SimpleNamespace(db=database, listening=lst, notifier=Notifier())
    st.notifier.held = {other["seq"]: other}

    def broken(*a, **k):
        raise RuntimeError("a payload Kraft can't read")

    monkeypatch.setattr(agent_asks, "_due", broken)
    await agent_asks.tick(st, agent_asks._epoch(other["created_at"]) + 61)
    assert st.notifier.released == [other["seq"]]
