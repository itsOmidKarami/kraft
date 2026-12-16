"""`/api/agents`: asking for a role, a person deciding it, listing and revoking grants."""

from __future__ import annotations

import pytest
from support.harness import connect_repo

AGENT = {"X-Kraft-Client": "mcp", "X-Kraft-Agent": "harness=claude-code"}
WORKER = {"X-Kraft-Session-Id": "w1/abc123"}
ASK = {"name": "reviewer", "kind": "gate_review", "reason": "review plans", "gates": ["*"]}


def _ask(client, **over):
    r = client.post("/api/agents/role-requests", json=ASK | over, headers=AGENT)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.parametrize(
    ("headers", "status"),
    [(WORKER | AGENT, 403), ({"X-Kraft-Client": "mcp"}, 400), ({}, 400)],
    ids=["worker", "no-harness", "person"],
)
def test_only_an_agent_asks_for_a_role(client, headers, status):
    r = client.post("/api/agents/role-requests", json=ASK, headers=headers)
    assert r.status_code == status


@pytest.mark.parametrize("verdict", ["approve", "reject"])
def test_an_agent_reads_the_decision_a_person_made(client, verdict):
    rid = _ask(client, session="s1")["request_id"]
    assert client.post(f"/api/agents/role-requests/{rid}/{verdict}", json={}).status_code == 200
    seen = client.get(f"/api/agents/role-requests/{rid}", headers=AGENT).json()
    assert seen["status"] == ("approved" if verdict == "approve" else "rejected")
    assert (seen["grant"] is not None) is (verdict == "approve")


@pytest.mark.parametrize(
    ("headers", "verb"),
    [
        ({"X-Kraft-Client": "mcp"}, "approve"),
        (AGENT, "approve"),
        (WORKER, "approve"),
        ({"X-Kraft-Client": "agent-shell"}, "reject"),
    ],
    ids=["assistant-approve", "agent-header-approve", "worker-approve", "assistant-reject"],
)
def test_only_a_person_decides_a_role_request(client, headers, verb):
    rid = _ask(client)["request_id"]
    r = client.post(f"/api/agents/role-requests/{rid}/{verb}", json={}, headers=headers)
    assert r.status_code == 403
    assert "KRAFT_CLIENT" not in r.json()["detail"]


@pytest.mark.parametrize(
    "pattern", ["default:final_review", "*:final_review"], ids=["chain-gate", "star-gate"]
)
def test_a_final_review_gate_is_never_granted(client, pattern):
    r = client.post("/api/agents/role-requests", json=ASK | {"gates": [pattern]}, headers=AGENT)
    assert r.status_code == 422
    assert "final review" in r.json()["detail"]


def test_the_dialog_shows_what_each_pattern_matches(client):
    rid = _ask(client)["request_id"]
    (star,) = client.get(f"/api/agents/role-requests/{rid}").json()["gate_matches"]
    found = {(m["chain"], m["gate"]): m["decides_effective"] for m in star["chains"]}
    assert found[("default", "plan_approval")] is False
    assert not any(gate == "final_review" for _, gate in found)


def test_the_dialog_warns_of_unsandboxed_repos_per_scope(client, repo):
    connect_repo(repo)
    rid = _ask(client, repo=str(repo))["request_id"]
    seen = client.get(f"/api/agents/role-requests/{rid}").json()
    assert seen["scopes"] == ["once", "repo"]
    assert seen["unsandboxed"] == {"once": [str(repo.resolve())], "repo": [str(repo.resolve())]}


@pytest.mark.parametrize("case", ["new-pages-once", "repeat-pages-nothing", "reason-never-paged"])
def test_a_new_request_pages_with_harness_and_kind(client, monkeypatch, case):
    sent: list[tuple] = []
    notifier = client.app.state.notifier
    monkeypatch.setattr(
        notifier, "send_notice", lambda kind, text, **kw: sent.append((kind, text, kw))
    )
    reason = "<b>secret</b>" if case == "reason-never-paged" else "review plans"
    _ask(client, reason=reason, session="s1")
    if case == "repeat-pages-nothing":
        _ask(client, reason=reason, session="s1")
    assert len(sent) == 1
    kind, text, kw = sent[0]
    assert kind == "agent_role_requested"
    assert kw == {"path": "/settings/agents"}
    assert "claude-code" in text and "gate_review" in text
    assert "secret" not in text and "review plans" not in text


def test_grants_are_listed_and_revoked(client):
    rid = _ask(client)["request_id"]
    grant = client.post(f"/api/agents/role-requests/{rid}/approve", json={}).json()["grant"]
    listed = client.get("/api/agents/grants").json()["grants"]
    assert [g["id"] for g in listed] == [grant["id"]]
    assert listed[0]["unsandboxed"] is False
    assert (
        client.post(f"/api/agents/grants/{grant['id']}/revoke", headers=WORKER).status_code == 403
    )
    assert client.post(f"/api/agents/grants/{grant['id']}/revoke").json()["revoked_at"]
    assert client.get("/api/agents/grants").json()["grants"] == []
    assert len(client.get("/api/agents/grants?include_revoked=true").json()["grants"]) == 1
