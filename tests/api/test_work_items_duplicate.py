"""Duplicating a work item (B3). A sibling of test_work_items.py."""

from __future__ import annotations

from pathlib import Path

import pytest
from support.addons import AGENT, accept_repo_library, chain, repo_library_files, with_origin
from support.api import _paused, _poll_events, _post_default, _set_status
from support.harness import make_repo_with_engineering

from kraft import item_paths
from kraft.api import deps

# --- B3: duplicate ----------------------------------------------------------


def _item_count(client) -> int:
    db = client.app.state.db
    return client.portal.call(
        db.read, lambda c: c.execute("SELECT COUNT(*) FROM work_items").fetchone()[0]
    )


def test_duplicate_is_refused_while_the_policy_is_invalid(client, repo, monkeypatch):
    """The same posture as `POST /work-items`: no item is filed under a
    policy that cannot bound it."""
    src_id = _paused(client, repo)
    monkeypatch.setattr(client.app.state, "invalid_policy", ["policy.yaml: attempts must be >= 1"])

    r = client.post(f"/api/work-items/{src_id}/duplicate")

    assert r.status_code == 503, r.text
    assert r.json()["detail"] == (
        "policy config invalid, refusing work: policy.yaml: attempts must be >= 1"
    )
    assert _item_count(client) == 1


def test_a_failed_intake_is_a_502_naming_why(client, repo, monkeypatch):
    from kraft.api.routes import work_items

    src_id = _paused(client, repo)

    async def failing_intake(*a, **kw):
        raise OSError("disk full")

    monkeypatch.setattr(work_items.executor, "intake", failing_intake)

    r = client.post(f"/api/work-items/{src_id}/duplicate")

    assert r.status_code == 502, r.text
    assert r.json()["detail"] == "intake failed: disk full"


@pytest.mark.parametrize("auto_gate", [True, False])
def test_a_duplicate_keeps_who_decides_its_gates(client, repo, auto_gate):
    """It turned automatic review back on, so a copy of an item filed with
    `--no-auto-gate` had its gates decided by an agent."""
    src_id = _paused(client, repo, auto_gate=auto_gate)

    r = client.post(f"/api/work-items/{src_id}/duplicate")

    assert bool(client.get(f"/api/work-items/{r.json()['id']}").json()["auto_gate"]) is auto_gate


def test_a_chain_the_policy_now_refuses_is_a_422(client, repo, templates_dir):
    """The chain is resolved again, under today's policy: a maximum lowered
    since the source was filed refuses the shipped implementer's own
    120-minute task cap."""
    src_id = _paused(client, repo)
    policy = templates_dir / "policy.yaml"
    policy.write_text(policy.read_text() + "\nmaxima:\n  tasks: { time_cap_minutes: 60 }\n")
    assert client.post("/api/apply/reload").status_code == 200

    r = client.post(f"/api/work-items/{src_id}/duplicate")

    assert r.status_code == 422, r.text
    assert "sets time_cap_minutes 120 > the administrator maximum 60" in r.json()["detail"]
    assert _item_count(client) == 1


@pytest.mark.parametrize(
    ("title", "description"),
    [("", ""), (" \t\n", " \t\n")],
    ids=["empty", "whitespace"],
)
def test_duplicate_without_a_title_or_description_is_refused(client, repo, title, description):
    """A legacy item with no text to fold into a title cannot be duplicated."""
    src_id = _paused(client, repo)
    db = client.app.state.db
    client.portal.call(
        db.write,
        lambda c: c.execute(
            "UPDATE work_items SET title = ?, description = ? WHERE id = ?",
            (title, description, src_id),
        ),
    )

    r = client.post(f"/api/work-items/{src_id}/duplicate")

    assert r.status_code == 422, r.text
    assert r.json()["detail"] == "title cannot be empty: give the item a title first"
    assert _item_count(client) == 1


@pytest.mark.parametrize(
    ("stored", "title", "description"),
    [("t", "t", "d"), ("t\nmore of it\n", "t", "more of it\n\nd"), (" ", "d", "d")],
    ids=["one-line", "stored-by-1.4-on-two-lines", "stored-by-1.4-blank"],
)
def test_duplicate_carries_the_listed_fields_and_nothing_else(
    client, tmp_path, stored, title, description
):
    """A title 1.4 stored with a line break is folded, as a cron trigger's is:
    its first line is the title, and the rest leads the description. A blank
    one, which 1.4 filed too, takes the description's first line (R11F-03)."""
    repo = make_repo_with_engineering(tmp_path, {".engineering/plans/p.md": "# plan\n"})
    r = client.post(
        "/api/work-items",
        json={
            "title": "t",
            "description": "d",
            "repo": str(repo),
            "chain_template": "default",
            "attachments": [{"kind": "plan", "path": ".engineering/plans/p.md"}],
            "budget_usd": 5.0,
            "autostart": False,
        },
    )
    assert r.status_code == 201, r.text
    src_id = r.json()["id"]
    db = client.app.state.db
    client.portal.call(
        db.write,
        lambda c: c.execute("UPDATE work_items SET title = ? WHERE id = ?", (stored, src_id)),
    )
    src = client.get(f"/api/work-items/{src_id}").json()

    dr = client.post(f"/api/work-items/{src_id}/duplicate")
    assert dr.status_code == 201, dr.text
    assert dr.json()["status"] == "paused"
    new_id = dr.json()["id"]
    assert new_id != src_id

    dup = client.get(f"/api/work-items/{new_id}").json()
    assert (dup["title"], dup["description"]) == (title, description)
    assert dup["repo"] == src["repo"]
    assert dup["chain_template"] == src["chain_template"]
    assert dup["status"] == "paused"
    # No run state and no budget carries over: the source's own explicit cap
    # is not the new item's.
    assert dup["budget_cap"]["cap_usd"] != 5.0

    expected = [{"kind": "plan", "path": ".engineering/plans/p.md"}]
    assert [{k: v for k, v in a.items() if k != "source"} for a in dup["attachments"]] == expected
    # Its own stored copy, not the source's -- re-snapshotted under the new id.
    assert dup["attachments"][0]["source"] != src["attachments"][0]["source"]
    assert Path(dup["attachments"][0]["source"]).is_relative_to(
        item_paths.filed_dir(client.app.state.run_dirs, new_id)
    )


def test_a_duplicate_keeps_the_chain_the_original_ran_not_the_repo_librarys(
    client, repo, templates_dir
):
    """A stored `None` is the instance's `default`; a repo library accepted
    since must not change what the copy runs."""
    before = _paused(client, repo)
    with_origin(repo)
    repo_library_files(repo, chains={"default": chain("base")}, library={"tasks": {"base": AGENT}})
    st = client.app.state
    accept_repo_library(templates_dir, st.run_dirs.addons, repo, "app")
    deps._reload_templates(st)
    assert client.get(f"/api/work-items/{_paused(client, repo)}").json()["chain_template"] == (
        "app:default"
    )

    r = client.post(f"/api/work-items/{before}/duplicate")

    assert r.status_code == 201, r.text
    assert client.get(f"/api/work-items/{r.json()['id']}").json()["chain_template"] is None


def test_duplicate_works_from_a_cancelled_source(client, repo):
    src_id = _post_default(client, repo)
    _poll_events(client, src_id, "gate_requested")
    _set_status(src_id, "active")
    cr = client.post(f"/api/work-items/{src_id}/cancel", json={"reason": "no longer needed"})
    assert cr.status_code == 200, cr.text

    dr = client.post(f"/api/work-items/{src_id}/duplicate")

    assert dr.status_code == 201, dr.text
    assert dr.json()["status"] == "paused"


def test_duplicate_works_from_an_archived_source(client, tmp_path):
    """Archive keeps the attachment copies, so an archived item with a plan
    duplicates, plan and all."""
    repo = make_repo_with_engineering(tmp_path, {".engineering/plans/p.md": "# plan\n"})
    r = client.post(
        "/api/work-items",
        json={
            "title": "t",
            "repo": str(repo),
            "autostart": False,
            "attachments": [{"kind": "plan", "path": ".engineering/plans/p.md"}],
        },
    )
    assert r.status_code == 201, r.text
    src_id = r.json()["id"]
    client.post(f"/api/work-items/{src_id}/cancel", json={"reason": "no longer needed"})
    ar = client.post(f"/api/work-items/{src_id}/archive")
    assert ar.status_code == 200, ar.text

    dr = client.post(f"/api/work-items/{src_id}/duplicate")

    assert dr.status_code == 201, dr.text
    assert dr.json()["status"] == "paused"
    dup = client.get(f"/api/work-items/{dr.json()['id']}").json()
    assert Path(dup["attachments"][0]["source"]).read_text() == "# plan\n"


def test_duplicate_with_a_missing_stored_attachment_answers_409(client, tmp_path):
    repo = make_repo_with_engineering(tmp_path, {".engineering/plans/p.md": "# plan\n"})
    r = client.post(
        "/api/work-items",
        json={
            "title": "t",
            "repo": str(repo),
            "autostart": False,
            "attachments": [{"kind": "plan", "path": ".engineering/plans/p.md"}],
        },
    )
    assert r.status_code == 201, r.text
    src_id = r.json()["id"]
    src = client.get(f"/api/work-items/{src_id}").json()
    Path(src["attachments"][0]["source"]).unlink()

    dr = client.post(f"/api/work-items/{src_id}/duplicate")

    assert dr.status_code == 409, dr.text
    detail = dr.json()["detail"]
    assert "no longer has this item's plan" in detail
    assert "attach the plan again" in detail
