"""Who is calling, from `X-Kraft-Session-Id`: `<wid>/<sid>` names one
session of one item, matched whole; a bare id is a session from before
per-item ids (spec "Item files and IDs", part 3)."""

from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from support import permissions
from support.permissions import templates_dir  # noqa: F401 -- the fixture

from kraft import store

W1, W2 = "k7m2x9qa", "b4t1z8re"
#: A session id minted before per-item ids.
OLD = "8cbfe6e27c1044b3e445c0f0d726357d"
#: Another, which two items' rows are seeded to share: no draw makes that
#: happen, but the guard does not rely on it.
SHARED = "0f9e8d7c6b5a49382716051f2e3d4c5b"


@pytest.mark.parametrize(
    ("header", "target", "status"),
    [
        (f"{W1}/p3n8w2", W1, 403),
        (f"{W2}/p3n8w2", W1, 200),
        (f"{W2}/s-y", W1, 200),
        (f"{W1}/p3n8w2", W1[:4], 403),
        (OLD, W1, 403),
        (f"{W1}/{OLD}", W1, 403),
        (SHARED, W1, 403),
        ("p3n8w2", W1, 400),
        (OLD[:8], W1, 400),
        (f"{W1[:4]}/p3n8w2", W1, 200),
        (f"{W1.upper()}/p3n8w2", W1, 200),
        (None, W1, 200),
        (f"{W1}/", W1, 400),
        ("/p3n8w2", W1, 400),
        (f"{W1}/p3n8w2/x", W1, 400),
    ],
    ids=[
        "own-item-s-session",
        "same-id-other-item",
        "other-item-s-session",
        "own-item-named-by-its-start",
        "pre-upgrade-bare",
        "pre-upgrade-qualified",
        "bare-id-two-items-share",
        "bare-per-item-id",
        "bare-start-of-a-pre-upgrade-id",
        "header-item-by-its-start-names-no-session",
        "header-item-in-another-case-names-no-session",
        "no-header",
        "malformed-no-session",
        "malformed-no-item",
        "malformed-a-second-slash",
    ],
)
def test_the_calling_session_is_read_with_its_item(client, header, target, status):
    """Both items have a session `p3n8w2`: only the qualified reference says
    whose, and only `W1`'s acting on `W1` is refused. A bare id is taken only
    at the 32 characters of a pre-upgrade one, and one two items share is
    refused if either is the target's; a bare per-item id is a 400, since
    it says nothing of whose it is. The header's item is matched whole,
    never as a start (a prefix in the path is the middleware's,
    `api.item_ids`), and a value that is no reference is a 400, never split
    some way that finds a session."""
    permissions.seed_session(sid="s-x", wid=W1)
    permissions.seed_session(sid="s-y", wid=W2)
    # W2's first: a lookup that took the first row of a bare id would find it.
    permissions.add_session("p3n8w2", W2)
    permissions.add_session("p3n8w2", W1)
    permissions.add_session(OLD, W1)
    permissions.add_session(SHARED, W2)
    permissions.add_session(SHARED, W1)
    headers = {"X-Kraft-Session-Id": header} if header else {}

    r = client.patch(f"/api/work-items/{target}", json={"budget_usd": 5}, headers=headers)

    assert r.status_code == status, r.text
    if status == 403:
        assert f"cannot act on its own work item ({W1})" in r.json()["detail"]
    elif status == 400:
        detail = r.json()["detail"]
        assert "neither <work item id>/<session id> nor a 32-character session id" in detail


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "/api/work-items/w1/gates/review/approve", {}),
        ("POST", "/api/work-items/w1/gates/review/reject", {"note": "no"}),
        ("POST", "/api/work-items/w1/pause", None),
        ("POST", "/api/work-items/w1/resume", {}),
        ("POST", "/api/work-items/w1/skip", {}),
        ("POST", "/api/work-items/w1/abandon", {"reason": "no"}),
        ("POST", "/api/work-items/w1/retry", {}),
        ("POST", "/api/work-items/w1/complete", {"reason": "done"}),
        ("POST", "/api/work-items/w1/cancel", {"reason": "no"}),
        ("POST", "/api/work-items/w1/escalate", {"message": "help"}),
        ("POST", "/api/work-items/w1/escalate/stop", None),
        ("DELETE", "/api/work-items/w1/chat/messages/1", None),
        ("PATCH", "/api/work-items/w1", {"attachments": {"spec": None}}),
        ("PATCH", "/api/work-items/w1", {"agent_overrides": {}}),
        ("PATCH", "/api/work-items/w1", {"node_overrides": {"implementation": {}}}),
        ("PATCH", "/api/work-items/w1", {"policy": {}}),
        ("PATCH", "/api/work-items/w1", {"budget_usd": 100}),
        ("POST", "/api/work-items/w1/budget/raise", {"budget_usd": 50.0}),
        ("GET", "/api/work-items/w1/draft", None),
        ("PUT", "/api/work-items/w1/draft", {"ops": []}),
        ("DELETE", "/api/work-items/w1/draft", None),
        ("POST", "/api/work-items/w1/draft/apply", None),
    ],
    ids=[
        "approve",
        "reject",
        "pause",
        "resume",
        "skip",
        "abandon",
        "retry",
        "complete",
        "cancel",
        "escalate",
        "stop-escalation",
        "dismiss-message",
        "set-attachments",
        "agent-overrides",
        "node-overrides",
        "policy",
        "budget",
        "raise-budget",
        "get-draft",
        "put-draft",
        "discard-draft",
        "apply-draft",
    ],
)
@pytest.mark.parametrize(
    ("caller", "refused"),
    [("w1/s-own", True), ("w1/s-escalation", False), ("w2/s-other", False), (None, False)],
    ids=["own-worker", "own-escalation", "other-items-worker", "no-header"],
)
def test_a_worker_session_cannot_act_on_its_own_item(client, method, path, body, caller, refused):
    """`deps.forbid_self_action`, the server's twin of the CLI's guard (design
    §6 rule 2): a consistency check, not a boundary, as a caller can omit the
    header. An escalation turn may retry, pause and resume, but nothing that is
    the person's: a gate, a cap, a message (sending, stopping, withdrawing or
    dismissing one), a skip, an ending, a PATCH."""
    permissions.seed_session(sid="s-escalation", wid="w1", hook_point="escalation")
    permissions.seed_session(sid="s-other", wid="w2")
    db = Path(os.environ["KRAFT_RUN_DIR"]) / "orchestrator.db"
    with closing(sqlite3.connect(db)) as conn, conn:
        store.create_session(
            conn,
            id="s-own",
            work_item_id="w1",
            node_id="implementation",
            hook_point=permissions.PATH,
            log_path="/tmp/kraft-test.log",
            result_path="/tmp/kraft-test.json",
        )
    headers = {"X-Kraft-Session-Id": caller} if caller else {}
    persons_own = ("/approve", "/reject", "/budget/raise", "/escalate", "/skip", "/abandon")
    persons_own += ("/complete", "/cancel", "/escalate/stop", "/chat/messages/1")
    if caller == "w1/s-escalation" and (path.endswith(persons_own) or method == "PATCH"):
        refused = True
    persons = caller not in (None, "w1/s-own") and method in ("PUT", "POST") and "/draft" in path
    r = client.request(method, path, json=body, headers=headers)
    assert (r.status_code == 403) is (refused or persons), r.text
    if refused or persons:
        assert ("person's to write" if persons else "own work item (w1)") in r.text


@pytest.mark.parametrize("record", [True, False], ids=["open-agent", "no-record"])
def test_an_open_agents_launch_id_has_no_row_yet_is_still_the_escalation_hook(client, record):
    """The agent's calls carry its launch id, which has no session row: it is read as an
    escalation turn, so a gate decision (a person's call) is refused. With no record the id
    names nothing and the guard has no one to refuse."""
    from support.escalate_api import _sql

    permissions.seed_session(sid="s-x", wid=W1)
    if record:
        _sql(
            "INSERT INTO open_agents (work_item_id, thread, job_ref, launch_session_id, "
            "launch_key, policy_hash, harness, created_at) "
            "VALUES (?, 1, 'j', 'launch1', '{}', 'h', 'claude', 't')",
            W1,
        )

    r = client.post(
        f"/api/work-items/{W1}/gates/review/approve",
        json={},
        headers={"X-Kraft-Session-Id": f"{W1}/launch1"},
    )

    # With no record the guard lets it through, to the gate lookup (an unknown gate here).
    assert r.status_code == (403 if record else 404), r.text
