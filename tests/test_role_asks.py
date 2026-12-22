from __future__ import annotations

import asyncio
import hashlib
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from support.gate_review import POLICY, _chain2, _review_gates
from support.harness import entry_of
from support.role_asks import GATE, PLAN, Clock, grant_gate, listening_to, seed_gate
from support.roles import grant
from support.store_fixtures import events_of, mk_item

from kraft import events, gate_review, role_asks, store
from kraft.executor.gates import auto_check_due
from kraft.identity import AgentIdentity
from kraft.role_asks import Listening
from kraft.vocab import AgentEvent

ID = AgentIdentity("claude-code", "rev", "s1")


def _replay(lst: Listening, clock: Clock, calls) -> None:
    for kind, at in calls:
        clock.at = at
        if kind == "heard":
            lst.heard(ID)
        elif kind == "stream":
            lst.heard(ID, stream=True)
        else:
            lst.closed(ID)


@pytest.mark.parametrize(
    ("calls", "now", "expected", "seen"),
    [
        pytest.param([("heard", 0)], 119, 0, 0, id="inbox-call-listens-two-minutes"),
        pytest.param([("heard", 0)], 121, None, 0, id="then-stops"),
        pytest.param(
            [("stream", 0)], 10_000, 10_000, 10_000, id="an-open-stream-listens-until-closed"
        ),
        pytest.param(
            [("stream", 0), ("closed", 50)], 169, 50, 50, id="closing-the-stream-counts-as-heard"
        ),
        pytest.param(
            [("stream", 0), ("stream", 1), ("closed", 2)],
            10_000,
            10_000,
            10_000,
            id="two-streams-one-closed",
        ),
    ],
)
def test_listening(calls, now, expected, seen):
    clock = Clock()
    lst = Listening(clock=clock)
    _replay(lst, clock, calls)
    clock.at = now
    assert lst.last_heard(ID) == expected
    assert lst.last_seen(ID) == seen


@pytest.mark.parametrize(
    ("calls", "now", "heard", "session"),
    [
        pytest.param([("s1", 0, False), ("s2", 5, False)], 5, 5, "s2", id="latest-call-wins"),
        pytest.param(
            [("s1", 0, True), ("s2", 5, False)], 50, 50, "s2", id="a-caller-beats-a-bare-stream"
        ),
        pytest.param([("s1", 0, True)], 50, 50, "s1", id="a-bare-stream-alone"),
    ],
)
def test_an_agent_identity_without_a_session_hears_its_freshest_session(calls, now, heard, session):
    """Among a name's listening sessions, the one that called last; an open
    stream counts as listening but ranks below any call."""
    clock = Clock()
    lst = Listening(clock=clock)
    for sid, at, stream in calls:
        clock.at = at
        lst.heard(AgentIdentity("claude-code", "rev", sid), stream=stream)
    clock.at = now
    agent = AgentIdentity("claude-code", "rev")
    assert lst.last_heard(agent) == heard
    assert lst.freshest(agent) == AgentIdentity("claude-code", "rev", session)


@pytest.mark.parametrize(
    ("calls", "asked", "now", "expected"),
    [
        pytest.param(
            [("stream", None, "s1")],
            ("rev", "s1"),
            10_000,
            10_000,
            id="nameless-stream-listens-for-its-session",
        ),
        pytest.param(
            [("stream", None, "s1")],
            ("rev", None),
            10_000,
            None,
            id="nameless-stream-alone-has-no-name",
        ),
        pytest.param(
            [("goes_by", "rev", "s1"), ("stream", None, "s1")],
            ("rev", None),
            10_000,
            10_000,
            id="nameless-stream-found-by-a-name-it-went-by",
        ),
        pytest.param(
            [("heard", "rev", "s1")],
            ("other", "s1"),
            100,
            0,
            id="a-session-is-not-compared-by-name",
        ),
    ],
)
def test_a_session_listens_whatever_name_it_calls_with(calls, asked, now, expected):
    clock = Clock()
    lst = Listening(clock=clock)
    for kind, name, session in calls:
        who = AgentIdentity("claude-code", name, session)
        if kind == "goes_by":
            lst.goes_by(who)
        else:
            lst.heard(who, stream=kind == "stream")
    clock.at = now
    assert lst.last_heard(AgentIdentity("claude-code", *asked)) == expected


async def test_wait_returns_on_wake_and_on_timeout():
    lst = Listening()
    await lst.wait(ID, 0.05)
    waiting = asyncio.create_task(lst.wait(ID, 5))
    await asyncio.sleep(0)
    lst.wake(AgentIdentity("claude-code", "rev"))
    lst.goes_by(ID)
    lst.wake(ID)
    await asyncio.wait_for(waiting, 1)
    assert waiting.done() and not waiting.cancelled()


def _start(c, ask_id="ask_1", wid="w1"):
    events.append(
        c,
        wid,
        AgentEvent.ROLE_ASK_STARTED,
        {
            "ask_id": ask_id,
            "kind": "gate_review",
            "agent": {"harness": "claude-code", "name": "rev", "session": "s1"},
            "grant_id": "gr_1",
            "answer_by": "x",
            "gate": "plan_approval",
        },
    )


async def test_an_ask_closes_once(database):
    await mk_item(database)
    await database.write(_start)
    first = await database.write(
        lambda c: role_asks.close_ask(c, "ask_1", "declined", hand_back="declined")
    )
    again = await database.write(
        lambda c: role_asks.close_ask(c, "ask_1", "declined", hand_back="declined")
    )
    assert (first, again) == (True, False)
    kinds = database.read(
        lambda c: [
            e["type"] for e in events.read_after(c, 0, "w1") if e["type"].startswith("agent_")
        ]
    )
    assert kinds == [
        "agent_role_ask_started",
        "agent_role_ask_closed",
        "agent_role_ask_handed_to_person",
    ]
    assert database.read(role_asks.open_asks) == []
    assert database.read(lambda c: role_asks.ask_of(c, "ask_1"))["outcome"] == "declined"


async def _listening_grantee(database, run_dirs):
    await grant_gate(database)
    return listening_to()


async def _star_grantee(database, run_dirs):
    await grant(database, gates=["*"], decides=1)
    return listening_to()


async def _grantee_not_listening(database, run_dirs):
    await grant_gate(database)
    return Listening()


async def _grant_for_another_gate(database, run_dirs):
    await grant(database, gates=["t:spec_approval"])
    return listening_to()


async def _grant_for_another_chain(database, run_dirs):
    await grant(database, gates=[f"default:{GATE}"])
    return listening_to()


async def _revoked_grant(database, run_dirs):
    await grant_gate(database, revoked_at="2026-12-16T00:00:00+00:00")
    return listening_to()


async def _repo_grant_one_member_only(database, run_dirs):
    await grant_gate(database, scope="repo", repo=str(run_dirs.base))
    for rank, (path, role) in enumerate([("/sub", "submodule"), (str(run_dirs.base), "root")]):
        await database.write(
            lambda c, path=path, role=role, rank=rank: c.execute(
                "INSERT INTO work_item_repos (work_item_id, repo_path, role, merge_rank,"
                " created_at, updated_at)"
                " VALUES ('w1', ?, ?, ?, 'x', 'x')",
                (path, role, rank + 1),
            )
        )
    return listening_to()


@pytest.mark.parametrize(
    ("setup", "auto_review", "opens"),
    [
        pytest.param(_listening_grantee, True, True, id="listening-grantee-gets-it"),
        pytest.param(_grantee_not_listening, True, False, id="not-listening-todays-behaviour"),
        pytest.param(_grant_for_another_gate, True, False, id="grant-names-another-gate"),
        pytest.param(_grant_for_another_chain, True, False, id="chain-qualified-id-must-match"),
        pytest.param(_revoked_grant, True, False, id="revoked"),
        pytest.param(_repo_grant_one_member_only, True, False, id="multi-repo-needs-every-repo"),
        pytest.param(_listening_grantee, False, True, id="a-gate-with-no-reviewer-is-askable"),
        pytest.param(_star_grantee, "final", False, id="a-final-review-never-goes-to-an-agent"),
    ],
)
async def test_open_gate_ask(database, run_dirs, setup, auto_review, opens):
    if auto_review == "final":
        await seed_gate(database, run_dirs, chain_finalized=True)
    else:
        await seed_gate(database, run_dirs, auto_review=auto_review)
    lst = await setup(database, run_dirs)
    ask_id = await role_asks.open_gate_ask(database, run_dirs, "w1", GATE, listening=lst)
    started = [e for e in events_of(database) if e["type"] == AgentEvent.ROLE_ASK_STARTED]
    if not opens:
        assert (ask_id, started) == (None, [])
        return
    (ev,) = started
    asked = database.read(lambda c: store.gate_request(c, "w1", GATE))
    assert ev["payload"] | {"answer_by": None} == {
        "ask_id": ask_id,
        "kind": "gate_review",
        "agent": {"harness": "claude-code", "name": "reviewer", "session": "s1"},
        "grant_id": "gr_seeded",
        "answer_by": None,
        "gate": GATE,
        "round": asked[0],
        "requested_seq": asked[1],
        "document_sha256": hashlib.sha256(PLAN.encode()).hexdigest(),
    }


async def test_a_once_grant_is_one_gate_every_round(database, run_dirs):
    await seed_gate(database, run_dirs)
    await seed_gate(database, run_dirs, "w2")
    await grant_gate(database, scope="once")
    lst = listening_to()
    first = await role_asks.open_gate_ask(database, run_dirs, "w1", GATE, listening=lst)
    await database.write(lambda c: store.request_gate(c, "w1", GATE, GATE))
    second = await role_asks.open_gate_ask(database, run_dirs, "w1", GATE, listening=lst)
    other = await role_asks.open_gate_ask(database, run_dirs, "w2", GATE, listening=lst)
    assert first and second and first != second
    assert other is None


@pytest.mark.parametrize(
    ("gate_timeout", "expected_minutes"),
    [
        pytest.param(None, 60, id="review-within-default"),
        pytest.param("30m", 30, id="gate-timeout-is-earlier"),
        pytest.param("2h", 60, id="gate-timeout-is-later"),
    ],
)
def test_answer_by(run_dirs, gate_timeout, expected_minutes):
    keys = {"timeout": gate_timeout} if gate_timeout else {}
    chain = _chain2(run_dirs, auto_review=False, **keys)
    row = {"materialized_chain": chain.to_json()}
    at = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    assert role_asks.answer_by(row, GATE, at, at) == at + timedelta(minutes=expected_minutes)


async def _ask_opened(database, run_dirs):
    await seed_gate(database, run_dirs, auto_review=True)
    await grant_gate(database)
    lst = listening_to()
    role_asks.install(lst)
    return lst


def _no_review(monkeypatch):
    async def review(*a, **kw):
        raise AssertionError("Kraft's own reviewer ran")

    monkeypatch.setattr(gate_review, "review", review)


@pytest.mark.parametrize("caller", ["review-gates-again", "auto-check-due"])
async def test_second_call_reuses_the_ask(database, run_dirs, monkeypatch, caller):
    _no_review(monkeypatch)
    await _ask_opened(database, run_dirs)
    try:
        assert await _review_gates(database, run_dirs) == "awaiting_gate"
        if caller == "review-gates-again":
            assert await _review_gates(database, run_dirs) == "awaiting_gate"
        else:
            row = database.read(lambda c: c.execute("SELECT * FROM work_items").fetchone())
            assert auto_check_due(row, GATE, events_of(database), POLICY) is False
    finally:
        role_asks.install(None)
    kinds = [e["type"] for e in events_of(database)]
    assert kinds.count(AgentEvent.ROLE_ASK_STARTED) == 1


async def test_no_krafts_review_after_a_hand_back(database, run_dirs, monkeypatch):
    _no_review(monkeypatch)
    await _ask_opened(database, run_dirs)
    try:
        await _review_gates(database, run_dirs)
        (ask,) = database.read(role_asks.open_asks)
        await database.write(
            lambda c: role_asks.close_ask(c, ask["ask_id"], "not_taken", hand_back="not_taken")
        )
        assert await _review_gates(database, run_dirs) == "awaiting_gate"
    finally:
        role_asks.install(None)
    row = database.read(lambda c: c.execute("SELECT * FROM work_items").fetchone())
    assert auto_check_due(row, GATE, events_of(database), POLICY) is False


@pytest.mark.parametrize(
    ("auto_gate", "listening", "hands_back", "held"),
    [
        pytest.param(False, True, True, False, id="auto-gate-off-sends"),
        pytest.param(True, False, True, False, id="no-listening-grantee-sends"),
        pytest.param(True, True, True, True, id="listening-grantee-holds"),
        pytest.param(True, "final", True, False, id="a-final-review-is-never-held"),
        # The agent is asked before Kraft's own reviewer, which then never runs.
        pytest.param(True, "reviewed", False, False, id="a-grantee-before-a-reviewer-sends"),
    ],
)
async def test_holds_page(database, run_dirs, auto_gate, listening, hands_back, held):
    keys = {"final": {"chain_finalized": True}, "reviewed": {"auto_review": True}}
    await seed_gate(database, run_dirs, **keys.get(listening, {}))
    await database.write(
        lambda c: c.execute("UPDATE work_items SET auto_gate = ?", (int(auto_gate),))
    )
    await grant(database, gates=["*"]) if listening == "final" else await grant_gate(database)
    (ev,) = [e for e in events_of(database) if e["type"] == "gate_requested"]
    st = SimpleNamespace(
        db=database,
        listening=listening_to() if listening else Listening(),
        notifier=SimpleNamespace(
            config={"events": ["gate_requested", *["agent_role_ask_handed_to_person"] * hands_back]}
        ),
    )
    assert role_asks.holds_page(st, ev) is held


_DOCKER = {"kind": "docker", "image": "kraft/worker:1"}


@pytest.mark.parametrize(
    ("sandbox", "gap"),
    [
        pytest.param(None, "no sandbox", id="none"),
        pytest.param(
            {**_DOCKER, "unrestricted_network": True}, "unrestricted network", id="unrestricted"
        ),
        pytest.param(
            {**_DOCKER, "network": {"runtime": {"allow": ["localhost"]}}},
            "its network allows localhost, Kraft's own address",
            id="own-address",
        ),
        pytest.param(
            {**_DOCKER, "network": {"runtime": {"allow": ["pypi.org"]}}}, None, id="sandboxed"
        ),
    ],
)
def test_sandbox_gap(sandbox, gap):
    entry = entry_of({"sandbox": sandbox} if sandbox else {})
    assert role_asks.sandbox_gap(entry, role_asks.own_hosts(None)) == gap
