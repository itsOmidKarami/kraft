"""The Herdr desktop app's panel reads these fields through `kraft view list` and
`kraft view show`; both must keep them."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from support.api import _in_state, _seed_session

from kraft.client.reads import trim_work_items
from kraft.vocab import DisplayStatus, StopKind

CONTRACT = json.loads(
    (Path(__file__).resolve().parents[2] / "plugins" / "herdr-app" / "contract.json").read_text()
)
DOORS = json.loads((Path(__file__).parent / "lifecycle_doors.json").read_text())


def _row(client, wid: str) -> dict:
    """`wid` as `kraft view list --all --json` prints it."""
    items = client.get("/api/work-items?include_abandoned=true").json()["items"]
    return next(row for row in trim_work_items(items) if row["id"] == wid)


def test_the_panel_knows_every_status_kraft_can_show():
    assert sorted(CONTRACT["statuses"]) == sorted(DisplayStatus)
    assert {"cap", "takeover", "question"} <= set(StopKind)


@pytest.mark.parametrize(
    ("state", "display"),
    [("gate", "needs_you"), ("queued_at_gate", "queued")],
    ids=["waiting-for-a-person", "queued-at-a-gate"],
)
def test_a_list_row_carries_what_the_panel_draws(client, repo, state, display):
    row = _row(client, _in_state(client, repo, DOORS["states"][state]))
    assert set(CONTRACT["list"]) <= set(row), sorted(set(CONTRACT["list"]) - set(row))
    assert (row["display_status"], row["pending_gate"]) == (display, "spec_approval")


def test_a_parents_row_carries_its_slices(client, repo):
    """A slice row has no gate, which is why the panel reads the slice itself."""
    row = _row(client, _in_state(client, repo, DOORS["states"]["slices_waiting"]))
    [child] = row["children"]
    assert set(CONTRACT["children"]) <= set(child), sorted(set(CONTRACT["children"]) - set(child))
    assert "pending_gate" not in child
    assert "needs_you" in row["slices"]


def test_a_gates_detail_says_what_it_decides_and_who_is_on_it(client, repo):
    wid = _in_state(client, repo, DOORS["states"]["gate"])
    _seed_session(
        client,
        wid,
        session_id="reviewer",
        hook_point="spec_approval.auto_review",
        node_id="spec_approval",
    )
    detail = client.get(f"/api/work-items/{wid}").json()
    assert set(CONTRACT["show"]) <= set(detail), sorted(set(CONTRACT["show"]) - set(detail))
    assert {"approve", "reject"} <= set(detail["actions"])
    nodes = {n["id"]: n for n in detail["chain_definition"]["nodes"]}
    assert [nodes[g]["artifact"] for g in ("spec_approval", "final_review")] == [
        "spec",
        "review_brief",
    ]
    assert [nodes[n]["kind"] for n in ("spec_approval", "spec")] == ["gate", "exec"]
    assert nodes["spec"]["tasks"] == ["spec.main.author"]
    session = next(s for s in detail["worker_sessions"] if s["id"] == "reviewer")
    assert (session["node_id"], session["hook_point"]) == (
        "spec_approval",
        "spec_approval.auto_review",
    )
    assert session["status"] in ("pending", "running")
    assert "harness" in session


def test_a_question_reaches_the_panel_whole(client, repo):
    wid = _in_state(client, repo, DOORS["states"]["question"])
    detail = client.get(f"/api/work-items/{wid}").json()
    assert detail["stop"]["kind"] == "question"
    assert detail["stop_reason"].startswith("needs_context: ")
    assert "resume" in detail["actions"]
