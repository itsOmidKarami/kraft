"""The startup hook, the take-over action and the options file."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from herdr_fakes import Fakes, result

import kraft_herdr


@pytest.fixture
def fakes(tmp_path, monkeypatch):
    f = Fakes(tmp_path / "fakes").install(monkeypatch)
    # A person's own workspace: Herdr names one after its folder.
    f.reply(
        "herdr", "workspace list", result(workspaces=[{"label": "Kraft", "workspace_id": "w1"}])
    )
    f.reply(
        "herdr",
        "workspace create",
        result(workspace={"workspace_id": "w7"}, root_pane={"pane_id": "w7:p1"}),
    )
    f.reply("herdr", "pane list", result(panes=[]))
    f.reply(
        "herdr",
        "plugin pane open",
        result(plugin_pane={"pane": {"pane_id": "w1:p4", "tab_id": "w1:t4"}}),
    )
    return f


ITEMS = {"aaaaaaaa1": {"pane": "w1:p2", "label": "aaaaaaaa a title"}}


@pytest.mark.parametrize(
    ("present", "running", "close_fails"),
    [
        pytest.param(True, True, False, id="bridge-running"),
        # A live handoff runs the hook again while the bridge runs on.
        pytest.param(False, True, False, id="bridge-running-without-its-tab"),
        pytest.param(False, False, False, id="bridge-absent"),
        # Herdr's server restarted: the tab is back under its name, as a plain shell.
        pytest.param(True, False, False, id="bridge-tab-restored-without-it"),
        # The stale tab went away first: the new bridge still opens.
        pytest.param(True, False, True, id="stale-tab-will-not-close"),
    ],
)
def test_start_opens_the_bridge_once(fakes, tmp_path, present, running, close_fails):
    state = tmp_path / "state"
    state.mkdir()
    (state / "panes.json").write_text(json.dumps({"items": ITEMS, "workspace": "w1"}))
    panes = [{"pane_id": "w1:p2", "label": "aaaaaaaa a title", "workspace_id": "w1"}]
    if present:
        panes.append({"pane_id": "w1:p1", "label": "kraft bridge", "workspace_id": "w1"})
    fakes.reply("herdr", "pane list", result(panes=panes))
    if close_fails:
        fakes.reply("herdr", "pane close", {"exit": 1, "stderr": "pane_not_found"})
    herdr, lock_free = kraft_herdr.Herdr(), []
    opens = herdr.open_bridge_tab

    def open_bridge_tab(workspace):
        # The bridge this starts takes the lock at once: start must not hold it then.
        probe = kraft_herdr.acquire_lock(state)
        lock_free.append(probe is not None)
        if probe:
            probe.close()
        return opens(workspace)

    herdr.open_bridge_tab = open_bridge_tab
    held = kraft_herdr.acquire_lock(state) if running else None
    try:
        assert kraft_herdr.start(herdr, state_dir=state) == 0
    finally:
        if held:
            held.close()
    opened = fakes.calls("herdr", "plugin pane open")
    if running:
        assert opened == [] and fakes.calls("herdr", "pane close") == []
        return
    assert lock_free == [True]
    # the stale tab goes, so its name points at the new one only
    assert [a[2:] for a in fakes.calls("herdr", "pane close")] == ([["w1:p1"]] if present else [])
    if present:  # and only after the new one is open: closing it first could leave no bridge
        calls = [a[:3] for a in fakes.calls("herdr")]
        assert calls.index(["plugin", "pane", "open"]) < calls.index(["pane", "close", "w1:p1"])
    (call,) = opened
    assert call[call.index("--entrypoint") + 1] == "bridge"
    assert call[call.index("--placement") + 1] == "tab" and "--no-focus" in call
    # named, so the next start (a live handoff runs it again) finds it
    assert [a[2:] for a in fakes.calls("herdr", "pane rename")] == [["w1:p4", "kraft bridge"]]
    assert [a[2:] for a in fakes.calls("herdr", "tab rename")] == [["w1:t4", "kraft bridge"]]


@pytest.mark.parametrize(
    ("recorded", "label", "want"),
    [
        pytest.param(None, None, "w7", id="first-start"),
        pytest.param("w2", "kraft bridge", "w2", id="bridge-tab-restored"),
        pytest.param("w2", "aaaaaaaa a title", "w2", id="only-item-tabs-left"),
        pytest.param("w2", None, "w7", id="workspace-closed"),
        # Herdr's saved session was lost and its ids start over.
        pytest.param("w2", "notes", "w7", id="id-now-a-persons-own"),
        pytest.param("w2", "wip", "w7", id="a-name-a-person-gave-an-item"),
        pytest.param("w2", "", "w7", id="id-now-an-unnamed-pane"),
        # A bridge tab an older plugin put in a person's own workspace.
        pytest.param(None, "kraft bridge", "w7", id="never-recorded"),
    ],
)
def test_start_uses_only_a_workspace_it_made(fakes, tmp_path, recorded, label, want):
    state = tmp_path / "state"
    state.mkdir()
    # One whose naming failed has no label, and an older bridge kept a person's.
    items = {**ITEMS, "bbbbbbbb1": {"pane": "w2:p9"}, "cccccccc1": {"label": "wip"}}
    (state / "panes.json").write_text(json.dumps({"items": items, "workspace": recorded}))
    panes = [] if label is None else [{"pane_id": "w2:p1", "workspace_id": "w2"}]
    if label:
        panes[0]["label"] = label
    fakes.reply("herdr", "pane list", result(panes=panes))
    assert kraft_herdr.start(kraft_herdr.Herdr(), state_dir=state) == 0
    (call,) = fakes.calls("herdr", "plugin pane open")
    assert call[call.index("--workspace") + 1] == want
    # The shell Herdr starts a workspace with goes, once the bridge is in.
    made = want == "w7"
    assert (["pane", "close", "w7:p1"] in fakes.calls("herdr")) is made
    assert len(fakes.calls("herdr", "workspace create")) == made
    saved = json.loads((state / "panes.json").read_text())
    assert saved["workspace"] == want and saved["items"].keys() == items.keys()


def test_start_knows_an_item_pane_a_person_renamed(fakes, tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    items = {"aaaaaaaa1": {"pane": "w2:p1", "terminal": "term-1"}}
    (state / "panes.json").write_text(json.dumps({"items": items, "workspace": "w2"}))
    pane = {"pane_id": "w2:p1", "workspace_id": "w2", "terminal_id": "term-1", "label": "wip"}
    fakes.reply("herdr", "pane list", result(panes=[pane]))
    assert kraft_herdr.start(kraft_herdr.Herdr(), state_dir=state) == 0
    assert fakes.calls("herdr", "workspace create") == []


def test_a_bridge_that_does_not_open_leaves_no_workspace_behind(fakes, tmp_path):
    fakes.reply("herdr", "plugin pane open", {"exit": 1, "stderr": "no"})
    with pytest.raises(kraft_herdr.CommandFailed):
        kraft_herdr.start(kraft_herdr.Herdr(), state_dir=tmp_path / "state")
    assert fakes.calls("herdr", "pane close") == [["pane", "close", "w7:p1"]]


@pytest.fixture
def state_dir(tmp_path):
    directory = tmp_path / "state"
    directory.mkdir()
    record = {"pane": "w1:p3", "terminal": "term-3"}
    (directory / "panes.json").write_text(json.dumps({"items": {"aaaaaaaa1": record}}))
    return directory


@pytest.mark.parametrize("focused", ["w1:p3", "w5:p1"], ids=["in-place", "just-moved"])
def test_takeover_runs_kraft_item_takeover_for_the_focused_item(fakes, state_dir, focused):
    fakes.reply("herdr", "pane list", result(panes=[{"pane_id": focused, "terminal_id": "term-3"}]))
    fakes.reply("herdr", "pane split", result(pane={"pane_id": "w1:p8"}))
    code = kraft_herdr.takeover(
        kraft_herdr.Herdr(), {"focused_pane_id": focused}, state_dir=state_dir
    )
    assert code == 0
    (split,) = fakes.calls("herdr", "pane split")
    assert split[2] == focused  # beside the item's tab
    (run,) = fakes.calls("herdr", "pane run")
    assert run[2:] == ["w1:p8", "kraft item takeover aaaaaaaa1"]


# Herdr's ids start over when its saved session is lost, so the recorded one can be a person's.
@pytest.mark.parametrize("focused", ["w1:p99", "w1:p3"], ids=["another-id", "a-recorded-id"])
def test_takeover_refuses_a_non_kraft_pane(fakes, state_dir, capsys, focused):
    pane = {"pane_id": focused, "terminal_id": "term-9"}
    fakes.reply("herdr", "pane list", result(panes=[pane]))
    fakes.reply("herdr", "pane process-info", result(process_info={"foreground_processes": []}))
    code = kraft_herdr.takeover(
        kraft_herdr.Herdr(), {"focused_pane_id": focused}, state_dir=state_dir
    )
    assert code == 1
    assert "not a Kraft item tab" in capsys.readouterr().err
    # stderr ends in Herdr's plugin log, which nobody is looking at.
    (shown,) = fakes.calls("herdr", "notification show")
    assert "not a Kraft item tab" in shown[shown.index("--body") + 1]
    assert fakes.calls("herdr", "pane split") == [] and fakes.calls("herdr", "pane run") == []


def test_takeover_with_no_focused_pane_refuses_too(fakes, state_dir, monkeypatch):
    monkeypatch.delenv("HERDR_PANE_ID", raising=False)
    assert kraft_herdr.takeover(kraft_herdr.Herdr(), {}, state_dir=state_dir) == 1


def test_load_config_defaults(tmp_path):
    assert kraft_herdr.load_config(tmp_path) == {"notify": False, "kraft": "kraft"}
    (tmp_path / "config.json").write_text("not json")
    assert kraft_herdr.load_config(tmp_path) == {"notify": False, "kraft": "kraft"}
    (tmp_path / "config.json").write_text('{"kraft": null}')
    assert kraft_herdr.load_config(tmp_path) == {"notify": False, "kraft": "kraft"}
    (tmp_path / "config.json").write_text('{"notify": true, "kraft": "/opt/kraft", "other": 1}')
    assert kraft_herdr.load_config(tmp_path) == {"notify": True, "kraft": "/opt/kraft"}


def test_the_manifest_declares_every_entry_point_the_script_has():
    tomllib = pytest.importorskip("tomllib")  # 3.11+; the 3.9 floor skips it
    manifest = tomllib.loads((Path(kraft_herdr.__file__).parent / "herdr-plugin.toml").read_text())
    assert manifest["min_herdr_version"] == "0.9.2"
    assert [p["id"] for p in manifest["panes"]] == ["bridge", "item"]
    assert [a["id"] for a in manifest["actions"]] == ["start", "takeover"]
    assert manifest["startup"][0]["command"] == ["python3", "kraft_herdr.py", "start"]
    for entry in manifest["panes"] + manifest["actions"]:
        assert entry["command"] == ["python3", "kraft_herdr.py", entry["id"]]
