"""`dev/replay_timeline.py`: the replay is read-only over a copy, in a scratch folder that is
never the live run directory. Only its guards and helpers run here, on `tmp_path`; `main` is
never run from a test (it refuses under pytest, which is pinned below)."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[1] / "dev" / "replay_timeline.py"


@pytest.fixture(scope="module")
def rt():
    spec = importlib.util.spec_from_file_location("_dev_replay_timeline", _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A stand-in home with a `.kraft/run` in it: the 'real' run directory of the test."""
    (tmp_path / "home" / ".kraft" / "run").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("KRAFT_HOME", raising=False)
    monkeypatch.delenv("KRAFT_RUN_DIR", raising=False)
    return tmp_path / "home"


def _db(path: Path) -> Path:
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE t (x INTEGER)")
    conn.execute("INSERT INTO t VALUES (1), (2)")
    conn.commit()
    conn.close()
    return path


@pytest.mark.parametrize(
    "where",
    ["run", "run/deep/er", "link-into-run"],
    ids=["the-run-directory", "below-it", "a-symlink-into-it"],
)
def test_a_scratch_path_under_the_live_run_directory_is_refused(rt, home, where):
    (home / "link-into-run").symlink_to(home / ".kraft" / "run")
    target = home / ".kraft" / where if not where.startswith("link") else home / where
    with pytest.raises(rt.Refused):
        rt.refuse_if_protected(target)


@pytest.mark.parametrize("env", ["KRAFT_HOME", "KRAFT_RUN_DIR"])
def test_the_run_directory_an_instance_is_told_to_use_is_protected_too(
    rt, home, tmp_path, monkeypatch, env
):
    live = tmp_path / "elsewhere"
    monkeypatch.setenv(env, str(live if env == "KRAFT_HOME" else live / "run"))
    with pytest.raises(rt.Refused):
        rt.refuse_if_protected(live / "run" / "x")


def test_a_path_outside_the_run_directory_is_allowed(rt, home, tmp_path):
    assert rt.refuse_if_protected(tmp_path / "scratch") == (tmp_path / "scratch").resolve()


def test_a_write_still_in_the_write_ahead_log_is_in_the_copy_and_the_source_is_untouched(
    rt, home, tmp_path
):
    """The backup API reads through the WAL. `shutil.copyfile` of the main file would miss the
    write (it has no checkpoint yet: autocheckpoint is off and the writer is still open), so
    this fails if the copy is made by copying the file."""
    path = tmp_path / "orchestrator.db"
    live = sqlite3.connect(path)
    try:
        live.execute("PRAGMA journal_mode=WAL")
        live.execute("PRAGMA wal_autocheckpoint=0")
        live.execute("CREATE TABLE t (x INTEGER)")
        live.execute("INSERT INTO t VALUES (1), (2)")
        live.commit()
        # the write is in the log, not in the main file
        assert (tmp_path / "orchestrator.db-wal").stat().st_size > 0
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        copy = rt.copy_database(path, tmp_path / "scratch")
        assert copy.parent == (tmp_path / "scratch").resolve()
        assert sqlite3.connect(copy).execute("SELECT SUM(x) FROM t").fetchone() == (3,)
        assert hashlib.sha256(path.read_bytes()).hexdigest() == before
    finally:
        live.close()


def test_the_source_is_opened_read_only(rt, home, tmp_path, monkeypatch):
    """Dropping `?mode=ro` leaves every other test green (a read-write open of a quiet file
    reads the same), so the open itself is pinned: the one place the flag shows."""
    source = _db(tmp_path / "orchestrator.db")
    opened = []
    real = sqlite3.connect
    monkeypatch.setattr(
        rt.sqlite3,
        "connect",
        lambda target, **kw: opened.append((str(target), kw)) or real(target, **kw),
    )
    rt.copy_database(source, tmp_path / "scratch")
    (read,) = [o for o in opened if o[0].startswith("file:") and "scratch" not in o[0]]
    assert read[0].endswith("?mode=ro") and read[1].get("uri") is True


def test_a_copy_is_refused_into_the_live_run_directory_and_over_an_existing_copy(
    rt, home, tmp_path
):
    source = _db(tmp_path / "orchestrator.db")
    with pytest.raises(rt.Refused):
        rt.copy_database(source, home / ".kraft" / "run" / "scratch")
    assert not (home / ".kraft" / "run" / "scratch").exists()  # refused before anything was made
    rt.copy_database(source, tmp_path / "scratch")
    with pytest.raises(rt.Refused):
        rt.copy_database(source, tmp_path / "scratch")


def test_the_copy_is_opened_read_only(rt, home, tmp_path):
    copy = rt.copy_database(_db(tmp_path / "orchestrator.db"), tmp_path / "scratch")
    conn = rt.open_readonly(copy)
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("INSERT INTO t VALUES (3)")


def test_a_database_under_the_live_run_directory_is_not_opened_even_read_only(rt, home):
    with pytest.raises(rt.Refused):
        rt.open_readonly(home / ".kraft" / "run" / "orchestrator.db")


@pytest.mark.parametrize("kind", ["missing", "not-a-database"])
def test_a_source_that_cannot_be_read_exits_two_and_leaves_no_scratch_folder(
    rt, home, tmp_path, capsys, kind
):
    """Exit 1 means "mismatches found", so a source that cannot be opened is 2, with one line
    and nothing made in the scratch folder."""
    source = tmp_path / "orchestrator.db"
    if kind == "not-a-database":
        source.write_bytes(b"this is not a sqlite file" * 100)
    scratch = tmp_path / "scratch"
    assert rt.run(source, scratch, keep=False) == 2
    err = capsys.readouterr().err
    assert err.startswith("cannot read ") and len(err.splitlines()) == 1
    assert not scratch.exists()


def test_main_refuses_to_run_from_a_test(rt, capsys):
    assert rt.main([]) == 2
    assert "never run from a test" in capsys.readouterr().err


_ROW = {
    "status": "active",
    "stop_kind": None,
    "current_node_id": "a",
    "retry_at": None,
    "archived_at": None,
}


@pytest.mark.parametrize(
    ("row", "frame", "expected"),
    [
        (_ROW, _ROW, []),
        (
            {**_ROW, "status": "needs_human", "stop_kind": "failed"},
            _ROW,
            [("status", "needs_human", "active"), ("stop_kind", "failed", None)],
        ),
        (
            {**_ROW, "status": "completed", "archived_at": "2026-01-01"},
            {**_ROW, "status": "completed", "archived_at": "2026-01-02"},
            [],
        ),
    ],
    ids=["same", "status-and-stop-differ", "an-archive-timestamp-is-not-compared"],
)
def test_a_frame_is_compared_with_the_stored_row_on_what_the_row_holds(rt, row, frame, expected):
    assert rt.mismatches(row, frame) == expected


@pytest.mark.parametrize(
    ("stored", "folded", "expected"),
    [
        ([{"id": "c1", "status": "active"}], [{"id": "c1", "status": "active"}], []),
        (
            [{"id": "c1", "status": "active"}],
            [{"id": "c1", "status": "paused"}],
            [("child status", "active", "paused")],
        ),
        (
            [{"id": "c1", "status": "active"}, {"id": "c2", "status": "paused"}],
            [{"id": "c1", "status": "active"}],
            [("children", 2, 1)],
        ),
        ([], None, []),
    ],
    ids=["same", "a-child-differs-in-status", "a-child-is-missing", "no-group"],
)
def test_the_last_frames_children_are_compared_with_the_stored_child_rows(
    rt, stored, folded, expected
):
    assert rt.child_mismatches(stored, folded) == expected


@pytest.mark.parametrize(
    ("group_state", "expected"),
    [
        (json.dumps({"group": "slices", "generation": 2}), ["c3"]),
        (json.dumps({"group": "slices", "generation": 1}), ["c1", "c2"]),
        (None, ["c3"]),
    ],
    ids=["the-second-generation", "the-first-generation", "no-group-state-takes-the-newest"],
)
def test_only_the_parents_current_generation_is_compared(rt, group_state, expected):
    """Every generation of a parent's children are rows, but the parent's last frame lists only
    the newest fork's: comparing it with all of them would report the replaced ones as missing."""
    kids = [
        {"id": "c1", "slice_generation": 1},
        {"id": "c2", "slice_generation": 1},
        {"id": "c3", "slice_generation": 2},
    ]
    kept = rt.current_children(kids, {"group_state": group_state})
    assert [k["id"] for k in kept] == expected


def test_the_slowest_items_come_first(rt):
    timings = [(0.1, "a", 10), (0.5, "b", 20), (0.3, "c", 30)]
    assert rt.slowest(timings, 2) == [(0.5, "b", 20), (0.3, "c", 30)]
