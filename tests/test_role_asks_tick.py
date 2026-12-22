"""`role_asks.tick`: every timer of an ask, and of a held page, at a `now`
the test passes."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import pytest
from support.gate_review import POLICY
from support.role_asks import GATE, HOLDER, Clock, fixture_open_ask

from kraft import events, role_asks, store
from kraft.role_asks import Listening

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
    await database.write(lambda c: role_asks.take_ask(c, ask["ask_id"]))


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
    await database.write(lambda c: role_asks.hand_back(c, ask["ask_id"], "deadline"))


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
        if e["type"] == "agent_role_ask_handed_to_person"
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
    t0 = role_asks._epoch(ask["started_at"])
    marks = {T0: t0, BOOT: t0 + 1000, ANSWER_BY: role_asks._epoch(ask["answer_by"])}
    st = SimpleNamespace(db=database, listening=lst, notifier=Notifier(), t0=t0, boot=marks[BOOT])
    clock.at = t0
    if arrange is not None:
        await arrange(st, ask, clock, database)
    before = _reasons(database)
    now = marks[at[0]] + at[1]
    clock.at = now
    await role_asks.tick(st, now)
    assert database.read(lambda c: role_asks.ask_of(c, ask["ask_id"]))["outcome"] == outcome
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
    from support.role_asks import seed_gate

    await seed_gate(database, run_dirs)
    ev = _requested(database)
    st = SimpleNamespace(db=database, listening=Listening(), notifier=Notifier())
    st.notifier.held = {ev["seq"]: ev}
    created = role_asks._epoch(ev["created_at"])
    await role_asks.tick(st, created + 59)
    assert st.notifier.released == []
    await role_asks.tick(st, created + 60)
    assert (st.notifier.released, st.notifier.held) == ([ev["seq"]], {})


@pytest.mark.parametrize(
    ("mode", "auto_gate", "delay", "held"),
    [
        pytest.param("decides", True, 0, True, id="it-decides"),
        pytest.param("checks_first", True, 0, False, id="it-checks-first"),
        pytest.param("decides", False, 0, False, id="auto-gate-off"),
        pytest.param("decides", True, 600, False, id="the-person-goes-first"),
    ],
)
async def test_a_page_waits_for_a_reviewer_that_decides(
    database, run_dirs, mode, auto_gate, delay, held
):
    """The person was paged at every gate a reviewer then cleared."""
    from support.role_asks import seed_gate

    await seed_gate(database, run_dirs, auto_review=True, auto_review_mode=mode)
    await database.write(
        lambda c: c.execute("UPDATE work_items SET auto_gate = ?", (int(auto_gate),))
    )
    # Long ago, so the delay is over: the person was told at the request.
    await database.write(lambda c: c.execute("UPDATE events SET created_at = '2020-01-01T00:00Z'"))
    ev = _requested(database)
    st = SimpleNamespace(
        db=database,
        listening=Listening(),
        policy=replace(POLICY, auto_escalate_delay_s=delay),
        # A list of its own: the reviewer's hold needs no other subscription.
        notifier=SimpleNamespace(config={"events": ["gate_requested"]}),
    )

    assert role_asks.holds_page(st, ev) is held
    # After a restart, which forgets what was held, with the review under way.
    await database.write(
        lambda c: events.append(c, "w1", "gate_auto_review_started", {"gate": GATE})
    )
    assert role_asks.pages_under_review(st) == ({ev["seq"]: ev} if held else {})
    # And once it has left the gate to the person, who was told then.
    await database.write(
        lambda c: events.append(
            c, "w1", "gate_auto_review_skipped", {"gate": GATE, "reason": "undecided"}
        )
    )
    assert role_asks.pages_under_review(st) == {}


@pytest.mark.parametrize(
    ("ended", "running", "released"),
    [
        pytest.param(None, "session", False, id="still-reviewing"),
        # Its session is over and the approval isn't written yet.
        pytest.param(None, "task", False, id="applying-its-verdict"),
        pytest.param({"reason": "undecided"}, "task", True, id="undecided"),
        pytest.param({"reason": "budget"}, None, True, id="over-budget"),
        pytest.param(None, None, True, id="no-reviewer-running"),
    ],
)
async def test_a_page_held_for_a_reviewer_goes_out_when_the_gate_is_left_to_the_person(
    database, run_dirs, ended, running, released
):
    from support.role_asks import seed_gate

    await seed_gate(database, run_dirs, auto_review=True)
    ev = _requested(database)

    def reviewed(c):
        events.append(c, "w1", "gate_auto_review_started", {"gate": GATE})
        if running == "session":
            store.create_session(
                c, id="rev", work_item_id="w1", node_id=GATE, hook_point="r",
                log_path="l", result_path="r",
            )  # fmt: skip
        if ended:
            events.append(c, "w1", "gate_auto_review_skipped", {"gate": GATE, **ended})

    await database.write(reviewed)
    st = SimpleNamespace(db=database, listening=Listening(), notifier=Notifier(), policy=POLICY)
    st.tasks = {"w1": object()} if running == "task" else {}
    st.notifier.held = {ev["seq"]: ev}
    # At once when it ended; with no word from it, once the grace is up.
    await role_asks.tick(st, role_asks._epoch(ev["created_at"]) + (1 if ended else 3600))

    assert st.notifier.released == ([ev["seq"]] if released else [])
    assert (ev["seq"] in st.notifier.held) is not released


@pytest.mark.parametrize("then", ["ask-opened", "person-decided"])
async def test_a_held_page_with_an_ask_or_a_decision_is_dropped_not_sent(database, run_dirs, then):
    clock = Clock()
    lst, ask = await fixture_open_ask(database, run_dirs, clock)
    if then == "person-decided":
        await person_approves(None, ask, clock, database)
    ev = _requested(database)
    st = SimpleNamespace(db=database, listening=lst, notifier=Notifier())
    st.notifier.held = {ev["seq"]: ev}
    await role_asks.tick(st, role_asks._epoch(ev["created_at"]) + 61)
    assert (st.notifier.released, st.notifier.held) == ([], {})


async def test_one_bad_ask_stops_no_other_timer_nor_a_held_page(database, run_dirs, monkeypatch):
    clock = Clock()
    lst, ask = await fixture_open_ask(database, run_dirs, clock)
    from support.role_asks import seed_gate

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

    monkeypatch.setattr(role_asks, "_due", broken)
    await role_asks.tick(st, role_asks._epoch(other["created_at"]) + 61)
    assert st.notifier.released == [other["seq"]]
