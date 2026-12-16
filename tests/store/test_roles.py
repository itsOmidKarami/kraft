from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta

import pytest

from kraft import store
from kraft.identity import AgentIdentity
from kraft.store import roles

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
ME = AgentIdentity("claude-code", "reviewer", "s1")


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    monkeypatch.setattr(roles, "_now", lambda: NOW.isoformat())


def ask(database, **over):
    args = {
        "identity": ME,
        "kind": "gate_review",
        "gates": ["default:plan_approval"],
        "repo": None,
        "work_item_id": None,
        "reason": "review plans",
    } | over
    return database.write(lambda c: store.create_role_request(c, **args))


def grant(database, **cols):
    row = {
        "id": "gr_seeded",
        "name": "reviewer",
        "harness": "claude-code",
        "session": None,
        "kind": "gate_review",
        "gates": json.dumps(["default:plan_approval"]),
        "scope": "all",
        "decides": 0,
        "granted_at": NOW.isoformat(),
        "uses": 0,
    } | cols
    if isinstance(row["gates"], list):
        row["gates"] = json.dumps(row["gates"])
    keys = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    return database.write(
        lambda c: c.execute(
            f"INSERT INTO agent_grants ({keys}) VALUES ({marks})", tuple(row.values())
        )
    )


def rejected(database, minutes_ago: int):
    at = (NOW - timedelta(minutes=minutes_ago)).isoformat()
    return database.write(
        lambda c: c.execute(
            "INSERT INTO agent_role_requests (id, name, harness, session, kind, gates, reason,"
            " status, created_at, decided_at) VALUES ('rr_old', 'reviewer', 'claude-code', 's0',"
            " 'gate_review', '[\"*\"]', 'r', 'rejected', ?, ?)",
            (at, at),
        )
    )


async def _seed(database, seed):
    match seed:
        case ("grant", cols):
            await grant(database, **cols)
        case ("rejected", minutes):
            await rejected(database, minutes)
        case ("pending", n):
            for i in range(n):
                await ask(database, identity=AgentIdentity("claude-code", f"other-{i}", "s1"))
        case "first":
            return (await ask(database))["request_id"]
    return None


CASES = [
    ("bad-name", {"identity": AgentIdentity("claude-code", "Bad Name", "s1")}, None, 422),
    ("reason-281", {"reason": "x" * 281}, None, 422),
    ("reason-empty", {"reason": ""}, None, 422),
    ("gates-for-questions", {"kind": "questions", "gates": ["*"]}, None, 422),
    ("no-gates-for-gate-review", {"gates": None}, None, 422),
    ("bad-pattern", {"gates": ["default:"]}, None, 422),
    ("bad-session", {"identity": AgentIdentity("claude-code", "reviewer", "a b")}, None, 422),
    ("name-under-another-harness", {}, ("grant", {"harness": "codex"}), 409),
    ("asked-within-an-hour-of-rejection", {}, ("rejected", 59), 429),
    ("asked-an-hour-after-rejection", {}, ("rejected", 61), {"status": "pending", "new": True}),
    ("fourth-pending", {}, ("pending", 3), 429),
    ("duplicate-returns-first", {}, "first", {"status": "pending", "new": False}),
    ("held-agent-grant", {}, ("grant", {}), {"status": "granted", "request_id": None}),
    ("held-session-grant", {}, ("grant", {"session": "s1"}), {"status": "granted"}),
    ("old-session-grant-not-held", {}, ("grant", {"session": "s-old"}), {"status": "pending"}),
    ("spent-once-not-held", {}, ("grant", {"scope": "once", "uses": 1}), {"status": "pending"}),
    ("held-grant-covers-by-star", {}, ("grant", {"gates": ["*"]}), {"status": "granted"}),
    (
        "held-grant-misses-a-gate",
        {"gates": ["default:plan_approval", "default:spec_approval"]},
        ("grant", {}),
        {"status": "pending"},
    ),
]


@pytest.mark.parametrize(
    ("given", "seed", "expect"), [c[1:] for c in CASES], ids=[c[0] for c in CASES]
)
async def test_a_role_request_answers_by_its_rules(database, given, seed, expect):
    first = await _seed(database, seed)
    if isinstance(expect, int):
        with pytest.raises(store.RoleRefused) as refused:
            await ask(database, **given)
        assert refused.value.status == expect
        return
    answer = await ask(database, **given)
    assert answer.items() >= expect.items()
    if first:
        assert answer["request_id"] == first


async def test_a_pending_request_reads_withdrawn_after_a_day(database, monkeypatch):
    rid = (await ask(database))["request_id"]
    later = (NOW + timedelta(hours=24, seconds=1)).isoformat()
    monkeypatch.setattr(roles, "_now", lambda: later)
    assert database.read(lambda c: store.get_role_request(c, rid))["status"] == "withdrawn"
    assert database.read(store.list_role_requests) == []
    await ask(database, identity=AgentIdentity("claude-code", "other", "s1"))
    stored = database.read(
        lambda c: c.execute(
            "SELECT status FROM agent_role_requests WHERE id = ?", (rid,)
        ).fetchone()
    )
    assert stored[0] == "withdrawn"


async def test_kraft_issues_a_session_when_the_harness_gives_none(database):
    answer = await ask(database, identity=AgentIdentity("codex", "reviewer", None))
    assert re.fullmatch(r"kraft-[0-9a-f]{12}", answer["identity"]["session"])


async def test_the_answer_says_a_session_grant_ended(database):
    await grant(database, session="s-old")
    assert "was for another session" in (await ask(database))["note"]


@pytest.mark.parametrize(
    ("work_item_id", "repo", "kind", "scopes"),
    [
        ("w1", "/r", "gate_review", ["once", "item"]),
        (None, "/r", "gate_review", ["once", "repo"]),
        (None, None, "questions", ["once", "all"]),
        ("w1", "/r", "coordinator", ["item"]),
        (None, None, "coordinator", ["all"]),
    ],
    ids=["item", "repo", "neither", "coordinator-item", "coordinator-neither"],
)
def test_allowed_scopes_follow_what_was_asked(work_item_id, repo, kind, scopes):
    assert (
        store.allowed_scopes({"work_item_id": work_item_id, "repo": repo, "kind": kind}) == scopes
    )


def decide(database, rid, **over):
    args = {
        "approve": True,
        "scope": "once",
        "who": "session",
        "decides": False,
        "gates": None,
        "note": None,
    } | over
    return database.write(lambda c: store.decide_role_request(c, rid, **args))


TWO = ["default:plan_approval", "*:design_signoff"]
DECISIONS = [
    ("scope-wider-than-asked", {"work_item_id": "w1"}, {"scope": "all"}, 422),
    ("decides-not-asked", {}, {"decides": True}, 422),
    ("gate-not-asked", {}, {"gates": ["*"]}, 422),
    ("no-gates-left", {}, {"gates": []}, 422),
    ("gates-for-questions", {"kind": "questions", "gates": None}, {"gates": ["*"]}, 422),
    ("coordinator-once", {"kind": "coordinator", "gates": None}, {"scope": "once"}, 422),
    ("not-pending", "decided", {}, 409),
    ("expired", "expired", {}, 409),
    ("unknown-request", "unknown", {}, 404),
    (
        "narrowed-gates",
        {"gates": TWO},
        {"gates": ["*:design_signoff"]},
        {"gates": ["*:design_signoff"]},
    ),
    ("agent-grant-has-no-session", {}, {"who": "agent"}, {"session": None}),
    ("session-grant-keeps-session", {}, {}, {"session": "s1"}),
    ("decides-when-asked", {"decides": True}, {"decides": True}, {"decides": True}),
    ("reject-with-note", {}, {"approve": False, "note": "not now"}, None),
]


@pytest.mark.parametrize(
    ("asked", "decision", "expect"), [d[1:] for d in DECISIONS], ids=[d[0] for d in DECISIONS]
)
async def test_a_decision_narrows_never_widens(database, monkeypatch, asked, decision, expect):
    rid = "rr_unknown"
    if isinstance(asked, dict):
        rid = (await ask(database, **asked))["request_id"]
    elif asked == "decided":
        rid = (await ask(database))["request_id"]
        await decide(database, rid)
    elif asked == "expired":
        rid = (await ask(database))["request_id"]
        later = (NOW + timedelta(hours=25)).isoformat()
        monkeypatch.setattr(roles, "_now", lambda: later)
    if isinstance(expect, int):
        with pytest.raises(store.RoleRefused) as refused:
            await decide(database, rid, **decision)
        assert refused.value.status == expect
        return
    out = await decide(database, rid, **decision)
    if expect is None:
        assert out["request"]["status"] == "rejected"
        assert out["request"]["note"] == "not now"
        assert out["grant"] is None
        assert database.read(lambda c: store.get_role_request(c, rid))["grant"] is None
        return
    assert out["request"]["status"] == "approved"
    assert out["grant"].items() >= expect.items()
    assert out["grant"]["request_id"] == rid


@pytest.mark.parametrize("case", ["ok", "unknown", "twice"])
async def test_revoking_a_grant(database, case):
    await grant(database)
    if case == "unknown":
        with pytest.raises(store.RoleRefused) as refused:
            await database.write(lambda c: store.revoke_grant(c, "gr_nope"))
        assert refused.value.status == 404
        return
    revoked = await database.write(lambda c: store.revoke_grant(c, "gr_seeded"))
    assert revoked["revoked_at"]
    assert database.read(store.list_grants) == []
    if case == "twice":
        with pytest.raises(store.RoleRefused) as refused:
            await database.write(lambda c: store.revoke_grant(c, "gr_seeded"))
        assert refused.value.status == 409


async def test_list_grants_leaves_out_revoked_unless_asked(database):
    await grant(database)
    await grant(database, id="gr_gone", revoked_at=NOW.isoformat())
    assert [g["id"] for g in database.read(store.list_grants)] == ["gr_seeded"]
    both = database.read(lambda c: store.list_grants(c, include_revoked=True))
    assert {g["id"] for g in both} == {"gr_seeded", "gr_gone"}
