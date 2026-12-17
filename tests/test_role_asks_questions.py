"""Questions to agents (Kraft asks agents, part 5): a question stop opens an
ask for a listening `questions` grantee, its page waits, and three agent
answers per node per run is the most that apply."""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest
from support.role_asks import HOLDER, Clock, listening_to
from support.roles import grant

from kraft import events, role_asks, store
from kraft.role_asks import Listening
from kraft.vocab import AgentEvent, GateEvent, StopKind, WorkItemEvent

QUESTION = "which db?"


class Notifier:
    def __init__(self) -> None:
        self.held: dict[int, dict] = {}
        self.released: list[int] = []
        self.config = {"events": [AgentEvent.ROLE_ASK_HANDED_TO_PERSON]}

    def release(self, seq: int) -> None:
        self.held.pop(seq, None)
        self.released.append(seq)


async def seed_question(database, wid="w1", *, auto_gate=1, kind=StopKind.QUESTION):
    """`wid` stopped on `QUESTION` at `implementation`: the stop's seq."""

    def seed(c):
        if c.execute("SELECT 1 FROM work_items WHERE id = ?", (wid,)).fetchone() is None:
            c.execute(
                "INSERT INTO work_items (id, title, repo, chain_template, chain_definition,"
                " status, auto_gate, created_at, updated_at)"
                " VALUES (?, 't', '/r', 'default', '{}', 'active', ?, 'now', 'now')",
                (wid, auto_gate),
            )
        reason = f"needs_context: {QUESTION}" if kind == StopKind.QUESTION else "capped 3/3"
        store.mark_needs_human(c, wid, "implementation", reason, kind=kind)
        return c.execute("SELECT MAX(seq) FROM events").fetchone()[0]

    return await database.write(seed)


async def grant_questions(database, **cols):
    return await grant(database, kind="questions", gates=None, **cols)


def state(database, listening=None):
    return SimpleNamespace(db=database, listening=listening or listening_to(), notifier=Notifier())


def payloads(database, type_=AgentEvent.ROLE_ASK_STARTED, wid="w1"):
    return [
        e["payload"]
        for e in database.read(lambda c: events.read_after(c, 0, wid))
        if e["type"] == type_
    ]


def event_at(database, seq):
    (ev,) = [e for e in database.read(lambda c: events.read_after(c, 0, "w1")) if e["seq"] == seq]
    return ev


async def _listening_questions_grant(database):
    await grant_questions(database)


async def _grant_not_listening(database):
    await grant_questions(database, name="other", session="s9")


async def _gate_review_grant_only(database):
    await grant(database, gates=["*"])


async def _ask_already_open(database):
    await grant_questions(database)
    await role_asks.tick(state(database), time.time())


async def _once_grant_already_used(database):
    await grant_questions(database, scope="once", uses=1, work_item_id="w0")


@pytest.mark.parametrize(
    ("setup", "seed", "count"),
    [
        (_listening_questions_grant, {}, 1),
        (_grant_not_listening, {}, 0),
        (_gate_review_grant_only, {}, 0),
        (_listening_questions_grant, {"kind": StopKind.CAP}, 0),
        (_listening_questions_grant, {"auto_gate": 0}, 0),
        (_ask_already_open, {}, 1),
        (_once_grant_already_used, {}, 0),
    ],
    ids=[
        "listening-questions-grant",
        "grant-not-listening",
        "gate-review-grant-only",
        "cap-stop-not-question",
        "no-auto-gate",
        "ask-already-open",
        "once-grant-already-used",
    ],
)
async def test_a_question_stop_opens_an_ask_only_for_a_listening_questions_grantee(
    database, setup, seed, count
):
    seq = await seed_question(database, **seed)
    await setup(database)
    now = time.time()
    await role_asks.tick(state(database), now)
    opened = payloads(database)
    assert len(opened) == count
    if count:
        (ask,) = opened
        assert (ask["kind"], ask["question_seq"], ask["node"]) == (
            "questions",
            seq,
            "implementation",
        )
        due = role_asks._epoch(ask["answer_by"]) - now
        assert abs(due - role_asks.QUESTIONS_WITHIN_S) < 5


def _started(ask_id, node):
    return {
        "type": AgentEvent.ROLE_ASK_STARTED,
        "payload": {"ask_id": ask_id, "kind": "questions", "node": node},
    }


def _resumed(by, ask_id=None):
    return {
        "type": WorkItemEvent.RESUMED,
        "payload": {"by": by, **({"ask_id": ask_id} if ask_id else {})},
    }


def _answered(n, node="implementation", start=0):
    out = []
    for i in range(start, start + n):
        out += [_started(f"a{i}", node), _resumed("agent", f"a{i}")]
    return out


_TIMELINES = {
    "three-agent-answers-on-implementation": _answered(3),
    "three-on-another-node": _answered(3, node="review"),
    "two-agent-then-person-resume-then-one-agent": [
        *_answered(2),
        _resumed("human"),
        *_answered(1, start=2),
    ],
    "agent-resume-is-not-a-boundary": [{"type": GateEvent.REQUESTED, "payload": {}}, *_answered(2)],
}


@pytest.mark.parametrize(
    ("timeline", "count"),
    [
        ("three-agent-answers-on-implementation", 3),
        ("three-on-another-node", 0),
        ("two-agent-then-person-resume-then-one-agent", 1),
        ("agent-resume-is-not-a-boundary", 2),
    ],
    ids=list(_TIMELINES),
)
def test_agent_answers_count_per_node_per_run(timeline, count):
    assert role_asks.agent_answers_this_run(_TIMELINES[timeline], "implementation") == count


async def _answer_through_an_ask(database, st):
    """The current question asked, then answered by the agent's resume."""
    await role_asks.tick(st, time.time())
    (ask,) = database.read(lambda c: role_asks.open_asks(c, "w1"))

    def answered(c):
        c.execute("UPDATE work_items SET status = 'active' WHERE id = 'w1'")
        store.resume_work_item(c, "w1", "x", by="agent", agent=ask["agent"], ask_id=ask["ask_id"])
        role_asks.close_ask(c, ask["ask_id"], "answered")

    await database.write(answered)


async def test_the_fourth_question_on_a_node_goes_to_the_person(database):
    await grant_questions(database)
    st = state(database)
    for _ in range(3):
        await seed_question(database)
        await _answer_through_an_ask(database, st)
    seq = await seed_question(database)
    # At the cap no ask holds the page: it goes out as today.
    assert role_asks.holds_page(st, event_at(database, seq)) is False
    await role_asks.tick(st, time.time())
    (fourth,) = [a for a in payloads(database) if a["question_seq"] == seq]
    closed = payloads(database, AgentEvent.ROLE_ASK_CLOSED)
    assert closed[-1] == {"ask_id": fourth["ask_id"], "outcome": "question_cap"}
    handed = payloads(database, AgentEvent.ROLE_ASK_HANDED_TO_PERSON)
    assert [h["reason"] for h in handed] == ["question_cap"]
    assert (await database.write(lambda c: role_asks.inbox(c, HOLDER)))["asks"] == []


async def test_a_held_page_opens_its_ask_even_if_the_grantee_left(database):
    """The hold and the ask come from one predicate, and the hold opens the
    ask itself: a grantee gone before the tick still has its ask, which the
    not-taken timer hands back, paging the person."""
    await grant_questions(database)
    clock = Clock(time.time())
    st = state(database, listening=listening_to(clock=clock))
    seq = await seed_question(database)
    assert role_asks.holds_page(st, event_at(database, seq)) is True
    await asyncio.gather(*role_asks._opening)
    st.listening = Listening(clock=lambda: 0)
    await role_asks.tick(st, clock.at)
    (ask,) = payloads(database)
    assert payloads(database, AgentEvent.ROLE_ASK_HANDED_TO_PERSON) == []
    await role_asks.tick(st, clock.at + role_asks.NOT_TAKEN_S + 5)
    handed = payloads(database, AgentEvent.ROLE_ASK_HANDED_TO_PERSON)
    assert [(h["ask_id"], h["reason"]) for h in handed] == [(ask["ask_id"], "not_taken")]


async def test_a_held_question_page_is_dropped_once_its_ask_opens(database):
    await grant_questions(database)
    st = state(database)
    seq = await seed_question(database)
    st.notifier.held = {seq: event_at(database, seq)}
    await role_asks.tick(st, time.time())
    assert (st.notifier.held, st.notifier.released) == ({}, [])


def _set_status(status):
    async def act(database):
        await database.write(
            lambda c: c.execute("UPDATE work_items SET status = ? WHERE id = 'w1'", (status,))
        )

    return act


async def _escalation_resumed(database):
    def act(c):
        c.execute("UPDATE work_items SET status = 'active' WHERE id = 'w1'")
        events.append(c, "w1", WorkItemEvent.RESUMED, {"steer": None, "by": "human"})

    await database.write(act)


async def _new_question(database):
    await seed_question(database)


@pytest.mark.parametrize(
    ("act", "outcome"),
    [
        (_set_status("paused"), "stopped"),
        (_set_status("abandoned"), "stopped"),
        (_escalation_resumed, "stopped"),
        (_new_question, "stopped"),
        (_set_status("queued"), None),
        (_set_status("blocked"), None),
    ],
    ids=["paused", "abandoned", "escalation-resumed", "a-new-question", "queued", "blocked"],
)
async def test_a_question_ask_closes_stopped_once_its_question_is_gone(database, act, outcome):
    await seed_question(database)
    await grant_questions(database)
    st = state(database)
    await role_asks.tick(st, time.time())
    (ask,) = payloads(database)
    await act(database)
    await role_asks.tick(st, time.time())
    assert database.read(lambda c: role_asks.ask_of(c, ask["ask_id"]))["outcome"] == outcome
    assert payloads(database, AgentEvent.ROLE_ASK_HANDED_TO_PERSON) == []


@pytest.mark.parametrize(
    ("type_", "payload", "line"),
    [
        (
            AgentEvent.ROLE_ASK_STARTED,
            {"ask_id": "ask_1", "kind": "questions", "answer_by": "2026-12-16T14:05:00+00:00"},
            "ask ask_1 questions w1 until ",
        ),
        (
            AgentEvent.ROLE_ASK_CLOSED,
            {"ask_id": "ask_1", "outcome": "answered"},
            "closed ask_1 w1 answered",
        ),
    ],
    ids=["asked", "answered"],
)
def test_a_question_ask_reads_as_one_line_in_the_inbox(type_, payload, line):
    frame = {"type": type_, "work_item_id": "w1", "payload": payload}
    assert role_asks.inbox_line(frame).startswith(line)


@pytest.mark.parametrize("decides", [0, 1], ids=["advises", "decides"])
async def test_get_ask_on_a_question_fences_the_question(database, decides):
    await seed_question(database)
    await grant_questions(database, decides=decides)
    st = state(database)
    await role_asks.tick(st, time.time())
    (ask,) = database.read(lambda c: role_asks.open_asks(c, "w1"))
    view = role_asks.ask_view(st, ask)
    fence = view.pop("fence")
    assert view == {
        "ask_id": ask["ask_id"],
        "kind": "questions",
        "work_item": "w1",
        "node": "implementation",
        "answer_by": ask["answer_by"],
        "decides": bool(decides),
        "instructions": role_asks.QUESTION_INSTRUCTIONS,
        "reply": "answer_question with ask_id, or decline_ask",
        "question": {"text": f"<{fence}>{QUESTION}</{fence}>"},
    }


async def test_declining_a_question_hands_it_to_the_person(database):
    await seed_question(database)
    await grant_questions(database)
    await role_asks.tick(state(database), time.time())
    (ask,) = payloads(database)
    assert await database.write(lambda c: role_asks.decline(c, ask["ask_id"], "no idea")) == (
        "declined"
    )
    handed = payloads(database, AgentEvent.ROLE_ASK_HANDED_TO_PERSON)
    assert [(h["ask_id"], h["reason"]) for h in handed] == [(ask["ask_id"], "declined")]
