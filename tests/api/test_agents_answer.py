"""`answer_question` through `POST /api/agents/asks/{id}/answer`: an agent's
answer resumes the item as the agent under a deciding grant, waits for the
person under an advising one, and is refused unless every guard holds."""

from __future__ import annotations

import sqlite3
import time

import pytest
from support.api import _orchestrator_db, _paused, _status_of
from support.role_asks import (
    AGENT,
    HOLDER,
    OTHER,
    WORKER,
    ask_question,
    question_item,
    read_db,
)
from support.role_asks import seat_questions as seat

from kraft import events, role_asks, store
from kraft.executor import gates
from kraft.vocab import AgentEvent

AGENT_PAYLOAD = {"harness": "claude-code", "name": "reviewer", "session": "s1"}


def _write(fn):
    with _orchestrator_db() as c, c:
        c.row_factory = sqlite3.Row
        return fn(c)


pytestmark = pytest.mark.usefixtures("no_walk")


def full_board(client, repo, monkeypatch) -> str:
    """One slot, taken, and the app's own queue poller stopped, so only a
    test's own ticks start what waits: the busy item's id."""
    import dataclasses

    st = client.app.state
    client.portal.call(st.queue_task.cancel)
    monkeypatch.setattr(st, "policy", dataclasses.replace(st.policy, max_concurrent=1))
    busy = _paused(client, repo, chain_template="quick-task")
    _write(lambda c: c.execute("UPDATE work_items SET status = 'active' WHERE id = ?", (busy,)))
    return busy


def answer(client, ask_id, text="use postgres", headers=AGENT):
    return client.post(f"/api/agents/asks/{ask_id}/answer", json={"answer": text}, headers=headers)


def of_type(client, wid, type_):
    return [
        e["payload"]
        for e in read_db(client, lambda c: events.read_after(c, 0, wid))
        if e["type"] == type_
    ]


def outcome_of(client, ask_id):
    return read_db(client, lambda c: role_asks.ask_of(c, ask_id))["outcome"]


def test_a_deciding_answer_resumes_the_item_as_the_agent(client, repo, no_walk):
    wid = question_item(client, repo)
    ask = seat(client, wid)
    r = answer(client, ask)
    assert r.status_code == 200, r.text
    assert r.json()["outcome"] == "answered"
    (resumed,) = of_type(client, wid, "work_item_resumed")
    assert resumed == {
        "steer": "use postgres",
        "by": "agent",
        "agent": AGENT_PAYLOAD,
        "ask_id": ask,
    }
    (steered,) = of_type(client, wid, "steer_context_set")
    assert steered == {"steer": "use postgres", "source": "outside_answer", "agent": AGENT_PAYLOAD}
    assert of_type(client, wid, AgentEvent.ROLE_ASK_CLOSED) == [
        {"ask_id": ask, "outcome": "answered"}
    ]
    (run,) = no_walk
    assert (run["steer_source"], run["steer_agent"]) == ("outside_answer", "reviewer")
    # The agent's resume is no run boundary: an auto escalation before it still counts.
    evts = read_db(client, lambda c: events.read_after(c, 0, wid))
    auto = {"type": "escalation_message", "payload": {"auto": True}}
    assert gates._auto_dispatch_count([*evts[:-3], auto, *evts[-3:]]) == 1


def _blank(client, wid, ask):
    return answer(client, ask, "   ")


def _worker(client, wid, ask):
    return answer(client, ask, headers=WORKER)


def _unknown(client, wid, ask):
    return answer(client, "ask_000000000000")


def _closed(client, wid, ask):
    _write(lambda c: role_asks.close_ask(c, ask, "declined"))
    return answer(client, ask)


def _gate_ask(client, wid, ask):
    def gate_ask(c):
        grant = store.get_grant(c, "gr_seeded")
        return role_asks.open_ask(
            c,
            wid,
            kind="gate_review",
            grant=grant,
            holder=HOLDER,
            answer_by="x",
            gate="g",
            round=1,
            requested_seq=1,
        )

    return answer(client, _write(gate_ask))


def _another_agent(client, wid, ask):
    return answer(
        client, ask, headers={"X-Kraft-Agent": "harness=claude-code; name=other; session=s1"}
    )


def _revoked(client, wid, ask):
    _write(lambda c: store.revoke_grant(c, "gr_seeded"))
    return answer(client, ask)


def _other_session(client, wid, ask):
    return answer(client, ask, headers=OTHER)


def _pending_rewind(client, wid, ask):
    _write(
        lambda c: events.append(
            c, wid, "rewind_requested", {"target": "implementation", "note": "redo it"}
        )
    )
    return answer(client, ask)


def _advising_through_resume(client, wid, ask):
    return client.post(
        f"/api/work-items/{wid}/resume", json={"steer": "x" * 40_000, "ask_id": ask}, headers=AGENT
    )


def _paused_item(client, wid, ask):
    _write(lambda c: c.execute("UPDATE work_items SET status = 'paused' WHERE id = ?", (wid,)))
    return answer(client, ask)


def _new_question(client, wid, ask):
    ask_question(wid, "and which version?")
    return answer(client, ask)


def _once(client, wid, ask):
    return answer(client, ask)


@pytest.mark.parametrize(
    ("make", "grant_cols", "status", "outcome", "handed"),
    [
        (_blank, {}, 400, None, False),
        (_worker, {}, 403, None, False),
        (_unknown, {}, 404, None, False),
        (_closed, {}, 409, "declined", False),
        (_gate_ask, {}, 409, None, False),
        (_another_agent, {}, 403, None, False),
        (_revoked, {}, 409, "revoked", True),
        (_other_session, {"session": "s1"}, 403, None, False),
        (_other_session, {}, 403, None, False),
        (_pending_rewind, {}, 409, "stale", True),
        (_advising_through_resume, {"decides": 0}, 403, None, False),
        (_paused_item, {}, 409, "stale", False),
        (_new_question, {}, 409, "stale", False),
        (_once, {"scope": "once"}, 200, "answered", False),
    ],
    ids=[
        "blank-answer",
        "worker-header",
        "unknown-ask",
        "ask-closed",
        "gate-ask",
        "another-agent",
        "grant-revoked",
        "session-grant-other-session",
        "agent-grant-other-session",
        "pending-rewind",
        "advising-grant-through-resume",
        "item-paused",
        "stopped-on-a-new-question",
        "once-grant-answers-its-own-ask",
    ],
)
def test_an_answer_is_refused_unless_every_guard_holds(
    client, repo, make, grant_cols, status, outcome, handed
):
    wid = question_item(client, repo)
    ask = seat(client, wid, **grant_cols)
    r = make(client, wid, ask)
    assert r.status_code == status, r.text
    assert outcome_of(client, ask) == outcome
    reasons = [h["reason"] for h in of_type(client, wid, AgentEvent.ROLE_ASK_HANDED_TO_PERSON)]
    assert reasons == ([outcome] if handed else [])
    if status != 200:
        assert of_type(client, wid, "work_item_resumed") == []
        assert _status_of(client, wid) in ("needs_human", "paused")


def test_an_advising_answer_waits_for_the_person(client, repo):
    wid = question_item(client, repo)
    ask = seat(client, wid, decides=0)
    r = answer(client, ask)
    assert (r.status_code, r.json()) == (200, {"ask_id": ask, "outcome": "advised"})
    assert _status_of(client, wid) == "needs_human"
    assert of_type(client, wid, "work_item_resumed") == []
    assert of_type(client, wid, AgentEvent.ROLE_ASK_HANDED_TO_PERSON) == [
        {"ask_id": ask, "reason": "advised", "answer": "use postgres"}
    ]
    assert outcome_of(client, ask) == "answered"


def test_an_answer_over_16kb_is_cut_on_a_character(client, repo):
    wid = question_item(client, repo)
    ask = seat(client, wid, decides=0)
    assert answer(client, ask, "é" * 10_000).status_code == 200
    (handed,) = of_type(client, wid, AgentEvent.ROLE_ASK_HANDED_TO_PERSON)
    assert handed["answer"] == "é" * 8192


def _asked_again(wid):
    ask_question(wid, "and which version?")


def _person_steers(wid):
    _write(
        lambda c: (
            store.set_steer(c, wid, "use sqlite"),
            role_asks.close_open_question_asks(c, wid),
        )
    )


def _grant_revoked(wid):
    _write(lambda c: (store.revoke_grant(c, "gr_seeded"), role_asks.revoke_asks(c, "gr_seeded")))


@pytest.mark.parametrize(
    ("meanwhile", "outcome"),
    [(_asked_again, "stale"), (_person_steers, "person_decided"), (_grant_revoked, "revoked")],
    ids=["a-new-question", "a-person-steers", "the-grant-is-revoked"],
)
def test_an_answer_whose_question_changed_during_the_wait_is_refused_not_queued(
    client, repo, monkeypatch, meanwhile, outcome
):
    """The route awaits between its guards and its claim. What happens
    meanwhile (a new question, a person's steer, a revoke) is checked again
    inside the claim's write: the answer is refused, never queued, and a
    person's steer stays theirs."""
    from kraft.api.routes import lifecycle

    if meanwhile is _asked_again:
        # A slot free would let the claim's own question check pass for another reason.
        full_board(client, repo, monkeypatch)
    wid = question_item(client, repo)
    ask = seat(client, wid)
    real = lifecycle._close_agent_unless_queued

    async def meanwhile_first(*args, **kw):
        meanwhile(wid)
        return await real(*args, **kw)

    monkeypatch.setattr(lifecycle, "_close_agent_unless_queued", meanwhile_first)
    r = answer(client, ask)
    assert r.status_code == 409, r.text
    assert _status_of(client, wid) == "needs_human"
    assert of_type(client, wid, "work_item_queued") == []
    assert of_type(client, wid, "work_item_resumed") == []
    assert outcome_of(client, ask) == outcome
    steers = [p["steer"] for p in of_type(client, wid, "steer_context_set")]
    assert steers == (["use sqlite"] if meanwhile is _person_steers else [])


def test_a_resume_through_an_ask_is_cut_like_an_answer(client, repo, no_walk):
    wid = question_item(client, repo)
    ask = seat(client, wid)
    r = client.post(
        f"/api/work-items/{wid}/resume", json={"steer": "é" * 10_000, "ask_id": ask}, headers=AGENT
    )
    assert r.status_code == 200, r.text
    (resumed,) = of_type(client, wid, "work_item_resumed")
    assert resumed["steer"] == "é" * 8192


def test_an_advising_answer_after_the_deadline_still_reaches_the_person(client, repo):
    wid = question_item(client, repo)
    ask = seat(client, wid, decides=0)
    _write(lambda c: role_asks.hand_back(c, ask, "deadline"))
    assert answer(client, ask).json()["outcome"] == "advised"
    reasons = [h["reason"] for h in of_type(client, wid, AgentEvent.ROLE_ASK_HANDED_TO_PERSON)]
    assert reasons == ["deadline", "advised"]
    shown = client.get(f"/api/work-items/{wid}").json()["agent_answer"]
    assert shown["text"] == "use postgres"


@pytest.mark.parametrize("act", ["steer", "resume", "retry"])
def test_a_person_acting_first_closes_the_question_ask(client, repo, act):
    wid = question_item(client, repo)
    ask = seat(client, wid)
    path, body = {
        "steer": ("steer", {"text": "use sqlite"}),
        "resume": ("resume", {"steer": "use sqlite"}),
        "retry": ("retry", {}),
    }[act]
    r = client.post(f"/api/work-items/{wid}/{path}", json=body)
    assert r.status_code == 200, r.text
    assert outcome_of(client, ask) == "person_decided"
    assert of_type(client, wid, AgentEvent.ROLE_ASK_HANDED_TO_PERSON) == []
    assert answer(client, ask).status_code == 409


#: An answer whose 16 KB cut lands just after a space.
_PADDED = "x" * 16_383 + " yy"


@pytest.mark.parametrize(
    ("said", "steer", "source", "spawned"),
    [
        ("use postgres", "use postgres", "outside_answer", "outside_answer"),
        ("use postgres", "use postgres, v16", None, "human"),
        (_PADDED, None, "outside_answer", "outside_answer"),
        ("use\r\npostgres", "use\r\npostgres", "outside_answer", "outside_answer"),
    ],
    ids=[
        "sent-as-advised",
        "edited-before-sending",
        "cut-ending-in-whitespace",
        "carriage-returns",
    ],
)
def test_a_person_sending_an_advised_answer_keeps_it_the_agents(
    client, repo, no_walk, said, steer, source, spawned
):
    wid = question_item(client, repo)
    ask = seat(client, wid, decides=0)
    assert answer(client, ask, said).status_code == 200
    if steer is None:  # what the item page shows, sent back byte for byte
        steer = client.get(f"/api/work-items/{wid}").json()["agent_answer"]["text"]
    r = client.post(f"/api/work-items/{wid}/resume", json={"steer": steer, "advised": ask})
    assert r.status_code == 200, r.text
    (resumed,) = of_type(client, wid, "work_item_resumed")
    assert resumed["by"] == "human" and "ask_id" not in resumed
    (steered,) = of_type(client, wid, "steer_context_set")
    assert steered.get("source") == source
    assert steered.get("agent") == (AGENT_PAYLOAD if source else None)
    (run,) = no_walk
    assert run["steer_source"] == spawned


def _person_resumed(client, wid, ask):
    assert client.post(f"/api/work-items/{wid}/resume", json={"steer": "no"}).status_code == 200


@pytest.mark.parametrize(
    "then",
    [None, lambda client, wid, ask: ask_question(wid, "and which version?"), _person_resumed],
    ids=["advised-current", "advised-then-new-question", "advised-then-person-resumed"],
)
def test_the_detail_carries_an_advised_answer_for_the_current_question_only(client, repo, then):
    wid = question_item(client, repo)
    ask = seat(client, wid, decides=0)
    assert answer(client, ask).status_code == 200
    if then is not None:
        then(client, wid, ask)
    shown = client.get(f"/api/work-items/{wid}").json()["agent_answer"]
    if then is None:
        assert shown == {"ask_id": ask, "text": "use postgres", "agent": AGENT_PAYLOAD}
    else:
        assert shown is None


def _revoke_grant(wid, monkeypatch):
    _write(lambda c: store.revoke_grant(c, "gr_seeded"))


def _taken_over(wid, monkeypatch):
    from fastapi import HTTPException

    from kraft.api import deps

    async def taken(st, w):
        raise HTTPException(409, "a person took this item over")

    monkeypatch.setattr(deps, "refuse_if_taken_over", taken)


@pytest.mark.parametrize(
    ("meanwhile", "outcome", "handed"),
    [
        (None, "answered", []),
        (_revoke_grant, "revoked", ["revoked"]),
        (_taken_over, "stale", ["replay_refused"]),
    ],
    ids=["slots-then-free", "grant-revoked-while-queued", "door-refuses-on-replay"],
)
def test_a_queued_answer_replays_through_the_question_guards(
    client, repo, monkeypatch, meanwhile, outcome, handed
):
    """An agent's answer queued for a slot carries its ask and the agent's
    header; the replay runs the question guards again, and a door that
    refuses it hands the question to the person."""
    from support.api import _queue_tick, _set_status

    busy = full_board(client, repo, monkeypatch)
    wid = question_item(client, repo)
    ask = seat(client, wid)
    r = answer(client, ask)
    assert r.json()["outcome"] == "queued", r.text
    if meanwhile is not None:
        meanwhile(wid, monkeypatch)
    # The ask timers leave an answer the item holds to its replay.
    st = client.app.state
    client.portal.call(lambda: role_asks.tick(st, time.time() + role_asks.NOT_TAKEN_S * 4))

    _set_status(busy, "paused")
    _queue_tick(client)

    evts = read_db(client, lambda c: events.read_after(c, 0, wid))
    assert read_db(client, lambda c: role_asks.ask_of(c, ask))["outcome"] == outcome
    assert [
        e["payload"]["reason"] for e in evts if e["type"] == "agent_role_ask_handed_to_person"
    ] == handed
    resumed = [e["payload"] for e in evts if e["type"] == "work_item_resumed"]
    assert [(p["by"], p.get("ask_id")) for p in resumed] == (
        [("agent", ask)] if outcome == "answered" else []
    )
