"""An outside agent answers its ask through the gate routes with `ask_id`:
recorded `by: agent`, every guard inside the write, a refusal the answer."""

from __future__ import annotations

import pytest
from support.api import _orchestrator_db, _status_of
from support.role_asks import AGENT, OTHER, WORKER, at_gate, decides_gate, read_db, seat_agent

from kraft import events, role_asks, store


def _write(fn):
    with _orchestrator_db() as c, c:
        import sqlite3

        c.row_factory = sqlite3.Row
        fn(c)


@pytest.fixture(autouse=True)
def _no_walk(monkeypatch):
    """The walk an applied verdict starts: recorded, never run."""
    runs = []

    async def run(*args, **kw):
        runs.append(kw)
        return "completed"

    monkeypatch.setattr("kraft.executor.run", run)
    return runs


def deciding_grant_decides_gate(client, wid):
    decides_gate(wid)
    return seat_agent(client, wid, decides=1)


def advising_grant(client, wid):
    return seat_agent(client, wid)


def deciding_grant_checks_first_gate(client, wid):
    return seat_agent(client, wid, decides=1)


def person_decided_first(client, wid):
    ask_id = deciding_grant_decides_gate(client, wid)
    _write(lambda c: store.approve_gate(c, wid, "plan_approval"))
    return ask_id


def run_boundary_meanwhile(client, wid):
    ask_id = deciding_grant_decides_gate(client, wid)

    def boundary(c):
        events.append(c, wid, "work_item_resumed", {"steer": None, "by": "human"})
        store.mark_needs_human(c, wid, "plan_approval", "stopped again", kind="failed")

    _write(boundary)
    return ask_id


def revoked_meanwhile(client, wid):
    ask_id = deciding_grant_decides_gate(client, wid)
    _write(lambda c: store.revoke_grant(c, "gr_seeded"))
    return ask_id


def plan_edited_meanwhile(client, wid):
    from kraft import item_paths

    ask_id = deciding_grant_decides_gate(client, wid)
    run_dirs = client.app.state.run_dirs
    item_paths.path_of(run_dirs, wid, item_paths.document_name(wid, "plan")).write_text("edited")
    return ask_id


def closed_ask(client, wid):
    ask_id = deciding_grant_decides_gate(client, wid)
    _write(lambda c: role_asks.close_ask(c, ask_id, "not_taken", hand_back="not_taken"))
    return ask_id


def deadline_handed(client, wid):
    ask_id = deciding_grant_decides_gate(client, wid)
    _write(lambda c: role_asks.hand_back(c, ask_id, "deadline"))
    return ask_id


def invalid_policy(client, wid):
    client.app.state.invalid_policy = ["policy.yaml: broken"]
    return advising_grant(client, wid)


def reject_cap_spent(client, wid):
    ask_id = advising_grant(client, wid)
    st = client.app.state
    from kraft import policy as _policy

    st.policy = _policy.Policy(loops={}, default=_policy.Cap(attempts=1, wall_clock_s=3600))
    return ask_id


def approve(client, wid, ask_id):
    return client.post(
        f"/api/work-items/{wid}/gates/plan_approval/approve", json={"ask_id": ask_id}, headers=AGENT
    )


def reject_with_note(client, wid, ask_id):
    return client.post(
        f"/api/work-items/{wid}/gates/plan_approval/reject",
        json={"ask_id": ask_id, "note": "the migration is missing"},
        headers=AGENT,
    )


def reject_blank(client, wid, ask_id):
    return client.post(
        f"/api/work-items/{wid}/gates/plan_approval/reject",
        json={"ask_id": ask_id, "note": "  "},
        headers=AGENT,
    )


def open_must_fix_then_approve(client, wid, ask_id):
    _write(
        lambda c: store.create_thread(
            c, wid=wid, gate="plan_approval", anchor_sha="0" * 40, body="fix it", label="must_fix"
        )
    )
    return approve(client, wid, ask_id)


def approve_as_other_agent(client, wid, ask_id):
    return client.post(
        f"/api/work-items/{wid}/gates/plan_approval/approve", json={"ask_id": ask_id}, headers=OTHER
    )


def approve_as_worker(client, wid, ask_id):
    return client.post(
        f"/api/work-items/{wid}/gates/plan_approval/approve",
        json={"ask_id": ask_id},
        headers={**AGENT, **WORKER},
    )


def approve_other_gate(client, wid, ask_id):
    return client.post(
        f"/api/work-items/{wid}/gates/spec_approval/approve", json={"ask_id": ask_id}, headers=AGENT
    )


@pytest.mark.parametrize(
    ("arrange", "call", "status", "outcome", "handed"),
    [
        pytest.param(
            deciding_grant_decides_gate,
            approve,
            200,
            "approved",
            None,
            id="deciding-approve-clears",
        ),
        pytest.param(
            advising_grant,
            approve,
            200,
            "recommended",
            "recommended",
            id="advising-approve-recommends",
        ),
        pytest.param(
            deciding_grant_checks_first_gate,
            approve,
            200,
            "recommended",
            "recommended",
            id="checks-first-approve-recommends",
        ),
        pytest.param(
            deciding_grant_decides_gate,
            open_must_fix_then_approve,
            200,
            "recommended",
            "recommended",
            id="must-fix-open-recommends",
        ),
        pytest.param(
            advising_grant, reject_with_note, 200, "rejected", None, id="reject-sends-it-back"
        ),
        pytest.param(advising_grant, reject_blank, 422, None, None, id="reject-needs-a-note"),
        pytest.param(
            deciding_grant_decides_gate, approve_as_other_agent, 403, None, None, id="not-its-ask"
        ),
        pytest.param(
            deciding_grant_decides_gate, approve_as_worker, 403, None, None, id="worker-refused"
        ),
        pytest.param(
            deciding_grant_decides_gate,
            approve_other_gate,
            409,
            None,
            None,
            id="ask-is-about-another-gate",
        ),
        pytest.param(
            person_decided_first,
            approve,
            409,
            "person_decided",
            None,
            id="a-person-decided-first",
        ),
        pytest.param(
            run_boundary_meanwhile, approve, 409, "stopped", None, id="moved-since-the-request"
        ),
        pytest.param(revoked_meanwhile, approve, 409, "revoked", "revoked", id="revoked"),
        pytest.param(plan_edited_meanwhile, approve, 409, "stale", "stale", id="document-changed"),
        pytest.param(closed_ask, approve, 409, "not_taken", None, id="closed-ask"),
        pytest.param(
            deadline_handed, approve, 200, "approved", None, id="after-the-deadline-still-applies"
        ),
        pytest.param(invalid_policy, reject_with_note, 503, None, None, id="invalid-policy-reject"),
        pytest.param(
            reject_cap_spent,
            reject_with_note,
            200,
            "rejected",
            None,
            id="reject-past-the-cap-parks",
        ),
    ],
)
def test_an_ask_verdict(client, repo, _no_walk, arrange, call, status, outcome, handed):
    wid = at_gate(client, repo)
    ask_id = arrange(client, wid)
    handed_before = _handed(client, wid)
    r = call(client, wid, ask_id)
    assert r.status_code == status, r.text
    ask = read_db(client, lambda c: role_asks.ask_of(c, ask_id))
    assert ask["outcome"] == outcome
    new = _handed(client, wid)[len(handed_before) :]
    assert new == (
        [{"ask_id": ask_id, "reason": handed, "gate": "plan_approval"}] if handed else []
    )
    evts = read_db(client, lambda c: events.read_after(c, 0, wid))
    decided = [e["payload"] for e in evts if e["type"] in ("gate_approved", "gate_rejected")]
    by_agent = [p for p in decided if p.get("ask_id") == ask_id]
    if outcome in ("approved", "rejected"):
        (p,) = by_agent
        assert (p["by"], p["agent"]["name"], p["ask_id"]) == ("agent", "reviewer", ask_id)
    else:
        assert by_agent == []
    if outcome == "approved":
        assert _no_walk and _no_walk[-1]["start_index"] is not None
    if outcome == "recommended":
        skipped = [
            e["payload"]
            for e in evts
            if e["type"] == "gate_auto_review_skipped" and e["payload"].get("ask_id") == ask_id
        ]
        assert [(p["reason"], p["agent"]["name"]) for p in skipped] == [("passed", "reviewer")]
        assert _status_of(client, wid) == "needs_human"
    if status == 409 and outcome is not None:
        assert ask_id in r.json()["detail"]


def test_a_takeover_refuses_an_ask_verdict(client, repo, monkeypatch):
    from kraft.api import deps

    wid = at_gate(client, repo)
    ask_id = deciding_grant_decides_gate(client, wid)

    async def taken(st, wid):
        from fastapi import HTTPException

        raise HTTPException(409, "a person has the session open")

    monkeypatch.setattr(deps, "refuse_if_taken_over", taken)
    assert approve(client, wid, ask_id).status_code == 409
    assert read_db(client, lambda c: role_asks.ask_of(c, ask_id))["outcome"] is None


def _handed(client, wid):
    return [
        e["payload"]
        for e in read_db(client, lambda c: events.read_after(c, 0, wid))
        if e["type"] == "agent_role_ask_handed_to_person"
    ]


def test_without_ask_id_the_gate_routes_act_as_today(client, repo):
    wid = at_gate(client, repo)
    r = client.post(f"/api/work-items/{wid}/gates/plan_approval/approve", json={}, headers=AGENT)
    assert r.status_code == 200, r.text
    (p,) = [
        e["payload"]
        for e in read_db(client, lambda c: events.read_after(c, 0, wid))
        if e["type"] == "gate_approved"
    ]
    assert p["by"] == "assistant"
    assert "ask_id" not in p


def test_an_outside_agents_rejection_steers_as_outside_review(client, repo, _no_walk):
    """The direct door: the re-run carries the note as the agent's opinion
    (the held door and a person's resume are `tests/store/test_gates.py`'s)."""
    wid = at_gate(client, repo)
    ask_id = advising_grant(client, wid)
    assert reject_with_note(client, wid, ask_id).status_code == 200
    (run,) = _no_walk
    assert (run["steer"], run["steer_source"], run["steer_agent"]) == (
        "the migration is missing",
        "outside_review",
        "reviewer",
    )


def test_a_refused_verdict_never_stops_an_item_another_door_claimed(client, repo):
    """A person's approval set the item active and its walk hasn't started yet:
    the agent's late approve is refused and claims nothing, so it never stops
    the item the person's door owns."""
    wid = at_gate(client, repo)
    ask_id = person_decided_first(client, wid)
    assert approve(client, wid, ask_id).status_code == 409
    assert _status_of(client, wid) == "active"


def test_a_verdict_while_kraft_works_at_the_gate_is_refused_and_leaves_the_ask(
    client, repo, monkeypatch
):
    """A reply at the gate is running (a person's comment): the agent is told
    to try again, nothing is written, and its ask stays open."""
    from kraft.api import deps

    wid = at_gate(client, repo)
    ask_id = deciding_grant_decides_gate(client, wid)
    monkeypatch.setattr(deps, "task_is_live", lambda app, w: w == wid)
    r = approve(client, wid, ask_id)
    assert r.status_code == 409 and "try again" in r.json()["detail"]
    assert read_db(client, lambda c: role_asks.ask_of(c, ask_id))["outcome"] is None
    decided = [
        e
        for e in read_db(client, lambda c: events.read_after(c, 0, wid))
        if e["type"] in ("gate_approved", "gate_rejected")
    ]
    assert decided == []


def test_an_ask_verdict_on_a_final_review_is_refused(client, repo):
    """However an ask came to sit on a final review, an agent's verdict never
    clears it: the merge stays a person's, and the gate goes back to them."""
    from support.role_asks import HOLDER

    wid = at_gate(client, repo, "final_review")
    decides_gate(wid, "final_review")
    seat_agent(client, at_gate(client, repo), decides=1, gates='["*"]')
    st = client.app.state

    def plant(c):
        grant = store.get_grant(c, "gr_seeded")
        rnd, seq = store.gate_request(c, wid, "final_review")
        return role_asks.open_ask(
            c,
            wid,
            kind="gate_review",
            grant=grant,
            holder=HOLDER,
            answer_by="2099-01-01T00:00:00+00:00",
            gate="final_review",
            round=rnd,
            requested_seq=seq,
            document_sha256=None,
        )

    ask_id = client.portal.call(lambda: st.db.write(plant))
    r = client.post(
        f"/api/work-items/{wid}/gates/final_review/approve", json={"ask_id": ask_id}, headers=AGENT
    )
    assert r.status_code == 409 and "final review" in r.json()["detail"]
    evts = read_db(client, lambda c: events.read_after(c, 0, wid))
    assert [e for e in evts if e["type"] == "gate_approved"] == []
    assert read_db(client, lambda c: role_asks.ask_of(c, ask_id))["outcome"] == "refused"
    assert [
        e["payload"]["reason"] for e in evts if e["type"] == "agent_role_ask_handed_to_person"
    ] == ["refused"]


@pytest.mark.parametrize(
    ("verdict", "meanwhile"),
    [
        pytest.param("approve", "revoke", id="approve-revoked-inside-the-write"),
        pytest.param("approve", "edit-document", id="approve-document-edited-inside-the-write"),
        pytest.param("reject", "revoke", id="reject-revoked-inside-the-write"),
    ],
)
def test_the_guard_runs_inside_the_verdicts_write(client, repo, monkeypatch, verdict, meanwhile):
    """The grant is revoked, or the document edited, after the verdict's first
    read and before its write: the write itself refuses it."""
    from kraft import item_paths
    from kraft.api.routes import gates as gates_route
    from kraft.executor import gates as executor_gates

    wid = at_gate(client, repo)
    ask_id = (
        deciding_grant_decides_gate(client, wid)
        if verdict == "approve"
        else advising_grant(client, wid)
    )

    def change():
        if meanwhile == "revoke":
            _write(lambda c: c.execute("UPDATE agent_grants SET revoked_at = 'now'"))
        else:
            run_dirs = client.app.state.run_dirs
            path = item_paths.path_of(run_dirs, wid, item_paths.document_name(wid, "plan"))
            path.write_text("edited meanwhile")

    if verdict == "approve":
        real = gates_route.apply_approval

        async def approval(*a, **kw):
            change()
            return await real(*a, **kw)

        monkeypatch.setattr(gates_route, "apply_approval", approval)
        r = approve(client, wid, ask_id)
    else:
        real_reject = executor_gates.apply_rejection

        async def rejection(*a, **kw):
            change()
            return await real_reject(*a, **kw)

        monkeypatch.setattr(executor_gates, "apply_rejection", rejection)
        r = reject_with_note(client, wid, ask_id)
    assert r.status_code == 409, r.text
    evts = read_db(client, lambda c: events.read_after(c, 0, wid))
    assert [e for e in evts if e["type"] in ("gate_approved", "gate_rejected")] == []
    reason = "revoked" if meanwhile == "revoke" else "stale"
    assert [
        e["payload"]["reason"] for e in evts if e["type"] == "agent_role_ask_handed_to_person"
    ] == [reason]
