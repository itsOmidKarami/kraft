"""GET /work-items/{wid}/diff — the review surface at a human gate.

The pair that matters here is empty-vs-broken: a reviewer who cannot tell an
empty diff from a failed one approves unreviewed code.
"""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest
from support.api import _completed_item
from support.harness import commit_all, connected_repo, git, make_repo, v1_chain, v1_item, write

from kraft import store
from kraft.paths import RunDirs

#: No default repo entry for an unconnected repo, as before this used the shared client.
pytestmark = pytest.mark.api_client(default_setup=False)


@pytest.fixture
def seeded_item(client, tmp_path):
    """A completed quick-task work item with a real worktree and a stamped base_ref.

    The real chain leaves two artifacts behind that carry no review signal: the
    `verify` node's `python -m pytest` run drops a `.pytest_cache/`, and the
    agent adapter writes a `.engineering/sessions/*.md` summary per session (04
    §6). The cache dir is pure noise, so it is swept here; the session summary
    is left in place, for the endpoint to leave out (Kraft-tugdf.22).
    """
    wid = _completed_item(client, connected_repo(tmp_path))
    worktree = Path(client.get(f"/api/work-items/{wid}").json()["worktree_path"])
    shutil.rmtree(worktree / ".pytest_cache", ignore_errors=True)
    return wid


@pytest.fixture
def worktree(client, seeded_item):
    return Path(client.get(f"/api/work-items/{seeded_item}").json()["worktree_path"])


@pytest.fixture
def item_without_base_ref(client, seeded_item, tmp_path):
    """`seeded_item`, but with base_ref cleared: the null-base_ref state."""
    db_path = RunDirs(tmp_path / "run").db
    conn = sqlite3.connect(str(db_path))
    conn.execute("UPDATE work_items SET base_ref = NULL WHERE id = ?", (seeded_item,))
    conn.commit()
    conn.close()
    return seeded_item


def test_diff_splits_landed_commits_from_in_flight_work(client, seeded_item, worktree):
    """Kraft-nceo. The chain's own committed docs are not the change under
    review, and must not spend the viewer's open-line budget ahead of it."""
    write(worktree, "doc.md", "landed paperwork\n")
    commit_all(worktree, "land the doc")
    write(worktree, "calc.py", "in flight code\n")

    body = client.get(f"/api/work-items/{seeded_item}/diff").json()

    assert "in flight code" in body["diff"]
    assert "landed paperwork" not in body["diff"]
    assert "calc.py" in {f["path"] for f in body["files"]}
    assert "doc.md" not in {f["path"] for f in body["files"]}
    assert body["truncated"] is False

    assert "landed paperwork" in body["landed"]["diff"]
    assert "in flight code" not in body["landed"]["diff"]
    assert "doc.md" in {f["path"] for f in body["landed"]["files"]}
    assert any("land the doc" in c for c in body["landed"]["commits"])


def test_diff_landed_is_empty_when_nothing_is_committed(client, seeded_item, worktree):
    """A worktree whose HEAD is where the chain left it: `landed` is empty and
    the page reads exactly as it did before the split."""
    # roll the worktree back to base_ref so nothing at all is committed past it
    base = client.get(f"/api/work-items/{seeded_item}/diff").json()["base_ref"]
    git(worktree, "reset", "--hard", base)
    write(worktree, "calc.py", "in flight code\n")

    body = client.get(f"/api/work-items/{seeded_item}/diff").json()
    assert body["landed"]["files"] == []
    assert body["landed"]["diff"] == ""
    assert body["landed"]["commits"] == []
    assert body["landed"]["truncated"] is False
    assert "in flight code" in body["diff"]


def test_diff_landed_and_in_flight_truncate_independently(
    client, seeded_item, worktree, monkeypatch
):
    """Each side gets the whole DIFF_MAX_BYTES budget and its own flag: the
    in-flight change must not be squeezed by the size of the paperwork."""
    from kraft.api.routes import artifacts

    monkeypatch.setattr(artifacts, "DIFF_MAX_BYTES", 200)
    # One file that fits ahead of the big ones, so there is a boundary to cut at.
    write(worktree, "a.py", "a = 1\n")
    for i in range(20):
        write(worktree, f"landed{i}.py", "x = 1\n" * 100)
    commit_all(worktree, "bulk")
    for i in range(20):
        write(worktree, f"flight{i}.py", "y = 2\n" * 100)
    git(worktree, "add", "-A")

    body = client.get(f"/api/work-items/{seeded_item}/diff").json()
    assert body["truncated"] is True
    assert body["landed"]["truncated"] is True
    # Each side is cut against the cap on its own, not against a shared budget:
    # both still carry a diff, and neither carries the other's files. Under one
    # combined range the landed bulk consumed the cap and the in-flight change
    # arrived as nothing but a file list.
    assert body["diff"] and body["landed"]["diff"]
    assert "landed" not in body["diff"]
    assert "flight" not in body["landed"]["diff"]
    # the file lists are never truncated, on either side
    assert {f"flight{i}.py" for i in range(20)} <= {f["path"] for f in body["files"]}
    assert {f"landed{i}.py" for i in range(20)} <= {f["path"] for f in body["landed"]["files"]}


def test_diff_keeps_a_trailing_blank_context_line(client, seeded_item, worktree):
    """git_read strips, which is right for `rev-parse` and wrong for a diff: a
    hunk whose last line is blank would lose it to the strip, and the reviewer
    would read a change one line shorter than it is.

    Uncommitted end to end (nothing landed): the added line is new to HEAD, so
    it is a genuine `+`, not a context line the split would have re-labelled.
    """
    write(worktree, "calc.py", "changed\n\n")

    body = client.get(f"/api/work-items/{seeded_item}/diff").json()["diff"]
    # the blank line the agent added is the last line of the hunk: stripped, it
    # would arrive as a bare "+"
    assert body.endswith("+changed\n+\n"), repr(body[-40:])


def test_diff_lists_untracked_without_adding_them(client, seeded_item, worktree):
    write(worktree, "new_file.py", "x = 1\n")
    body = client.get(f"/api/work-items/{seeded_item}/diff").json()
    assert "new_file.py" in body["untracked"]
    assert "new_file.py" not in body["diff"]
    assert git(worktree, "diff", "--cached", "--name-only") == ""  # read-only: nothing was staged


def test_diff_leaves_out_krafts_own_untracked_notes(client, seeded_item, worktree):
    # The commit path never carries these into the merge request, so the
    # review diff must not show them as changed files (Kraft-tugdf.22).
    for note in (".engineering/sessions/note.md", "docs/superpowers/plan.md"):
        (worktree / note).parent.mkdir(parents=True, exist_ok=True)
        write(worktree, note, "notes\n")
    write(worktree, "new_file.py", "x = 1\n")
    body = client.get(f"/api/work-items/{seeded_item}/diff").json()
    assert body["untracked"] == ["new_file.py"]


def test_diff_lists_untracked_files_inside_a_new_directory(client, seeded_item, worktree):
    # `git status --porcelain` collapses an entirely-new directory to one
    # `?? sub/` line unless asked for `-uall`; a new module directory must
    # show every file it added, not one path standing in for both.
    (worktree / "sub").mkdir()
    write(worktree, "sub/a.py", "a = 1\n")
    write(worktree, "sub/b.py", "b = 1\n")
    body = client.get(f"/api/work-items/{seeded_item}/diff").json()
    assert "sub/a.py" in body["untracked"]
    assert "sub/b.py" in body["untracked"]
    assert "sub/" not in body["untracked"]


def test_diff_with_null_base_ref_is_empty_not_an_error(client, item_without_base_ref):
    r = client.get(f"/api/work-items/{item_without_base_ref}/diff")
    assert r.status_code == 200
    assert r.json()["base_ref"] is None
    assert r.json()["diff"] == ""


def test_diff_404s_on_unknown_work_item(client):
    assert client.get("/api/work-items/nope/diff").status_code == 404


def test_diff_404s_when_the_worktree_is_gone(client, seeded_item, worktree):
    shutil.rmtree(worktree)
    assert client.get(f"/api/work-items/{seeded_item}/diff").status_code == 404


def test_diff_500s_when_git_fails_rather_than_returning_empty(client, seeded_item, worktree):
    # A worktree whose git metadata is broken: present on disk, unusable to git.
    (worktree / ".git").unlink()
    (worktree / ".git").mkdir()
    r = client.get(f"/api/work-items/{seeded_item}/diff")
    assert r.status_code == 500
    assert r.json().get("detail")


def test_diff_truncates_at_a_file_boundary(client, seeded_item, worktree, monkeypatch):
    from kraft.api.routes import artifacts

    monkeypatch.setattr(artifacts, "DIFF_MAX_BYTES", 200)
    # One file that fits ahead of the big ones, so there is a boundary to cut at.
    write(worktree, "a.py", "a = 1\n")
    for i in range(20):
        write(worktree, f"f{i}.py", "x = 1\n" * 100)
    git(worktree, "add", "-A")

    body = client.get(f"/api/work-items/{seeded_item}/diff").json()
    assert body["truncated"] is True
    # the file list is never truncated: all 20 new files are accounted for,
    # alongside the real chain's own calc.py and .engineering changes.
    paths = {f["path"] for f in body["files"]}
    assert {f"f{i}.py" for i in range(20)} <= paths
    assert not body["diff"].rstrip().endswith("x = 1")  # cut between files, not mid-hunk


def test_truncate_bounds_a_single_file_bigger_than_the_cap():
    # `kept` is empty on the very first chunk regardless of its size, so a
    # lone oversized file must not be returned whole just because there was
    # no earlier chunk to compare it against.
    from kraft.api.routes.artifacts import _truncate_at_file_boundary

    diff = "diff --git a/big.bin b/big.bin\n" + ("x" * 50 + "\n") * 20
    assert len(diff.encode()) > 200

    result, truncated = _truncate_at_file_boundary(diff, 200)
    assert truncated is True
    assert len(result.encode()) <= 200


def test_diff_degrades_gracefully_when_base_ref_is_null_and_worktree_is_gone(
    client, item_without_base_ref, worktree
):
    # The null-base_ref population is exactly the pre-migration items, which
    # are also the likeliest to have had their worktree cleaned up: this must
    # still read as "no diff", not a 404.
    shutil.rmtree(worktree)
    r = client.get(f"/api/work-items/{item_without_base_ref}/diff")
    assert r.status_code == 200
    assert r.json()["base_ref"] is None


def test_a_joined_slice_with_no_worktree_reads_its_picks_on_the_parents_branch(
    client, seeded_item, worktree, tmp_path
):
    """A slice is archived, its worktree gone, while its parent is still in
    review: its diff and compare read only the commits the join picked onto the
    parent's branch for it, not another slice's, nor what the parent made after.
    A slice of an earlier generation has nothing there to read."""
    fork = git(worktree, "rev-parse", "HEAD")
    base = client.get(f"/api/work-items/{seeded_item}").json()["base_ref"]
    branch = git(worktree, "branch", "--show-current")
    made = {}
    for key in (1, 2):
        git(worktree, "switch", "-q", "-c", f"slice-{key}", fork)
        write(worktree, f"slice{key}.py", f"slice {key}\n")
        made[key] = commit_all(worktree, f"Task {key}: slice {key}")
    git(worktree, "switch", "-q", branch)
    for key in (1, 2):
        git(worktree, "cherry-pick", "-x", made[key])
    write(worktree, "after.py", "the parent's own\n")
    commit_all(worktree, "after the join")
    conn = sqlite3.connect(str(RunDirs(tmp_path / "run").db))
    for kid, key, generation in (("kid1", 1, 1), ("kid2", 2, 1), ("old2", 2, 0)):
        conn.executescript(
            f"CREATE TEMP TABLE kid AS SELECT * FROM work_items WHERE id = '{seeded_item}';"
            f"UPDATE kid SET id = '{kid}', bead_id = NULL, branch = '{kid}', "
            f"parent_id = '{seeded_item}', slice_generation = {generation}, slice_key = {key};"
            "INSERT INTO work_items SELECT * FROM kid; DROP TABLE kid;"
        )
    state = store.GroupState(
        group="slices",
        phase="joined",
        generation=1,
        fork_commit=fork,
        recorded={1: [made[1]], 2: [made[2]]},
    )
    store.set_group_state(conn, seeded_item, state)
    conn.commit()
    conn.close()

    for kid, key in (("kid1", 1), ("kid2", 2)):
        diff = client.get(f"/api/work-items/{kid}/diff").json()
        assert [f["path"] for f in diff["landed"]["files"]] == [f"slice{key}.py"]
        assert diff["base_ref"] == base
        compare = client.get(f"/api/work-items/{kid}/compare?from=base&to=latest").json()
        assert [f["path"] for f in compare["files"]] == [f"slice{key}.py"]
    assert client.get("/api/work-items/old2/diff").status_code == 404
    # Its own gate history went with its worktree; so does all of it with the parent's.
    assert client.get("/api/work-items/kid1/compare?from=attempt:1").status_code == 404
    shutil.rmtree(worktree)
    assert client.get("/api/work-items/kid1/diff").status_code == 404


def test_gate_artifact_is_none_without_a_pending_gate(client, seeded_item):
    assert client.get(f"/api/work-items/{seeded_item}").json()["gate_artifact"] is None


# -- Kraft-69rwp (a) at the endpoint: no host git while a sandboxed session runs --


def _item_with_a_live_session(client, tmp_path, sandboxed: bool, *, live: bool = True) -> str:
    """`w-live`: a paused item whose `implementation` session is still
    running, its worktree holding one edit past its base commit, in a docker
    sandbox when `sandboxed`."""
    wid = "w-live"
    st = client.app.state
    worktree = make_repo(st.run_dirs.worktrees, name=wid)
    write(worktree, "calc.py", "edited\n")
    policy = {"policy": {"sandbox": {"kind": "docker", "image": "img"}}} if sandboxed else {}
    task = {"id": "t", "kind": "subprocess", "command": "true"}
    chain = v1_chain(
        [{"id": "implementation", "kind": "exec", "tasks": [task], **policy}], repo=worktree
    )
    head = git(worktree, "rev-parse", "HEAD")

    async def seed():
        await v1_item(st.db, chain, repo=worktree, wid=wid, status="paused")
        await st.db.write(lambda c: store.set_base_ref(c, wid, head))
        if not live:
            return
        await st.db.write(
            lambda c: store.create_session(
                c,
                id="live",
                work_item_id=wid,
                node_id="implementation",
                hook_point="implementation.main.t",
                log_path=str(tmp_path / "live.log"),
                result_path=str(tmp_path / "live.json"),
            )
        )
        await st.db.write(lambda c: store.session_running(c, "live", 1, 0.0, work_item_id=wid))

    client.portal.call(seed)
    return wid


@pytest.mark.parametrize("sandboxed", [True, False], ids=["sandboxed", "unsandboxed"])
def test_diff_waits_for_a_live_sandboxed_session(client, tmp_path, sandboxed):
    """A sandboxed item with a session still running answers 409 naming the
    wait, and never reads the worktree; unsandboxed, the same item's diff is
    read. Kraft-pa1i8: `stops.refuse_live_sandboxed_session` at its call site."""
    wid = _item_with_a_live_session(client, tmp_path, sandboxed)

    r = client.get(f"/api/work-items/{wid}/diff")

    if sandboxed:
        assert r.status_code == 409
        assert "the diff is available once work item w-live" in r.json()["detail"]
    else:
        assert r.status_code == 200, r.text
        assert "calc.py" in r.json()["files"][0]["path"]


@pytest.mark.parametrize("sandboxed", [True, False], ids=["sandboxed", "unsandboxed"])
def test_compare_waits_for_a_live_sandboxed_session(client, tmp_path, sandboxed):
    """The review compare reads the same worktree with host git, so it waits
    the same way the diff does."""
    wid = _item_with_a_live_session(client, tmp_path, sandboxed)

    r = client.get(f"/api/work-items/{wid}/compare", params={"from": "base", "to": "latest"})

    if sandboxed:
        assert r.status_code == 409
        assert "the diff is available once work item w-live" in r.json()["detail"]
    else:
        assert r.status_code == 200, r.text
        assert [f["path"] for f in r.json()["files"]] == ["calc.py"]


@pytest.mark.parametrize("read", ["diff", "compare"])
@pytest.mark.parametrize(
    ("sandboxed", "turn", "closed", "status", "gone"),
    [
        (True, None, True, 200, False),
        (False, None, False, 200, False),
        (True, "live", False, 409, False),
        (False, "live", False, 200, False),
        (True, None, False, 404, True),
    ],
    ids=[
        "idle-sandboxed",
        "idle-unsandboxed",
        "mid-turn-sandboxed",
        "mid-turn-unsandboxed",
        "idle-sandboxed-worktree-gone",
    ],
)
def test_a_read_closes_an_idle_sandboxed_agent_first_and_never_a_working_one(
    client, tmp_path, read, sandboxed, turn, closed, status, gone
):
    """Owner decision 1: host git on a sandboxed worktree closes an idle open agent first and
    reads once its sandbox is empty; while its turn runs the read is refused. An unsandboxed
    agent is never closed for host git. A read that finds the worktree gone is refused first,
    with the agent left open."""
    import shutil

    from kraft import open_agents
    from kraft.store.agents import AgentRecord

    wid = _item_with_a_live_session(client, tmp_path, sandboxed, live=turn is not None)
    if gone:
        shutil.rmtree(client.app.state.run_dirs.worktrees / wid)
    calls: list[str] = []

    class _Closer:
        async def close(self, rec):
            calls.append(rec.work_item_id)

    async def arrange():
        rec = AgentRecord(
            work_item_id=wid,
            thread=1,
            job_ref="j",
            launch_session_id="launch-1",
            launch_key={"qualified": "x"},
            policy_hash="h",
            harness="claude",
            current_turn_sid=turn,
        )
        await client.app.state.db.write(lambda c: store.agents.create(c, rec))
        open_agents.install(_Closer())

    client.portal.call(arrange)
    try:
        path = "diff" if read == "diff" else "compare"
        params = {"from": "base", "to": "latest"} if read == "compare" else {}
        r = client.get(f"/api/work-items/{wid}/{path}", params=params)
    finally:
        open_agents.install(None)

    assert r.status_code == status, r.text
    assert calls == ([wid] if closed else [])
    if status == 409:
        assert "the diff is available once" in r.json()["detail"]


def test_diff_ignore_whitespace_drops_whitespace_only_files(client, seeded_item, worktree):
    write(worktree, "ws.txt", "a\nb\n")
    write(worktree, "doc.md", "a\nb\n")
    commit_all(worktree, "land")
    write(worktree, "ws.txt", "  a\n  b\n")
    write(worktree, "doc.md", "  a\n  b\n")
    commit_all(worktree, "indent")
    write(worktree, "calc.py", "x\n")
    write(worktree, "ws.txt", "    a\n    b\n")

    url = f"/api/work-items/{seeded_item}/diff"
    plain = client.get(url).json()
    quiet = client.get(url, params={"ignore_whitespace": "true"}).json()

    assert plain["ignore_whitespace"] is False and quiet["ignore_whitespace"] is True
    assert "ws.txt" in {f["path"] for f in plain["files"]}
    assert "ws.txt" not in {f["path"] for f in quiet["files"]}
    assert "ws.txt" not in quiet["diff"]
    assert "doc.md" in {f["path"] for f in plain["landed"]["files"]}
    assert "doc.md" in {f["path"] for f in quiet["landed"]["files"]}  # added, not whitespace-only


def test_diff_in_place_shows_only_the_branchs_commits(client, tmp_path):
    """An in-place item's folder is the person's own checkout: its diff is the
    branch's commits since base, read even while the checkout is on another
    branch, and never the person's uncommitted or untracked files."""
    from support.api import _paused

    repo = connected_repo(tmp_path)
    wid = _paused(client, repo, in_place=True)
    branch = client.get(f"/api/work-items/{wid}").json()["branch"]
    base = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "-b", branch)
    write(repo, "feature.py", "the item's work\n")
    commit_all(repo, "the item's commit")
    git(repo, "checkout", "-q", "main")
    write(repo, "calc.py", "the person's edit\n")
    write(repo, "scratch.txt", "the person's note\n")
    with sqlite3.connect(RunDirs(tmp_path / "run").db) as conn:
        conn.execute("UPDATE work_items SET base_ref = ? WHERE id = ?", (base, wid))

    diff = client.get(f"/api/work-items/{wid}/diff").json()
    compare = client.get(f"/api/work-items/{wid}/compare").json()

    assert (diff["files"], diff["diff"], diff["untracked"]) == ([], "", [])
    assert [f["path"] for f in diff["landed"]["files"]] == ["feature.py"]
    assert [f["path"] for f in compare["files"]] == ["feature.py"]
    assert compare["untracked"] == []
    assert "the person's" not in str(diff) + str(compare)
    # An abandon or archive deleted the branch: gone, not a git failure.
    git(repo, "branch", "-D", branch)
    gone = [client.get(f"/api/work-items/{wid}/{route}") for route in ("diff", "compare")]
    assert [(r.status_code, r.json()["detail"]) for r in gone] == [
        (404, "this work item's branch is gone")
    ] * 2
