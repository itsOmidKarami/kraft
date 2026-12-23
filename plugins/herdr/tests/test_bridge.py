"""The bridge, against a fake `kraft` and a fake `herdr`."""

from __future__ import annotations

import json
import time

import pytest
from herdr_fakes import Fakes, result

import kraft_herdr

LIST = "view list"
EVENTS = "view events"


def row(item_id, status, title="a title", **extra):
    return {"id": item_id, "title": title, "display_status": status, **extra}


def opened(pane_id):
    """What `herdr plugin pane open` answers; pane `w1:p9` is in tab `w1:t9`."""
    tab = pane_id.replace("p", "t")
    return result(
        plugin_pane={"pane": {"pane_id": pane_id, "tab_id": tab, "terminal_id": f"term {pane_id}"}}
    )


def runs(*argv):
    """What `herdr pane process-info` answers for a pane running that."""
    processes = [{"argv": ["/bin/python3", *argv]}]
    return result(process_info={"foreground_processes": processes})


#: The same for a tab Herdr brought back that nobody has opened yet.
NOT_STARTED = {"exit": 1, "stderr": '{"error":{"code":"pane_not_found"}}'}


def save(state_dir, **records):
    state_dir.mkdir(exist_ok=True)
    (state_dir / "panes.json").write_text(json.dumps({"items": records}))


def saved(state_dir):
    return json.loads((state_dir / "panes.json").read_text())["items"]


@pytest.fixture
def fakes(tmp_path, monkeypatch):
    f = Fakes(tmp_path / "fakes").install(monkeypatch)
    # What Herdr tells the bridge's own pane about itself.
    monkeypatch.setenv("HERDR_PANE_ID", "w1:p0")
    monkeypatch.setenv("HERDR_WORKSPACE_ID", "w1")
    f.reply("herdr", "pane list", result(panes=[]))
    f.reply("herdr", "plugin pane open", opened("w1:p9"))
    f.reply("herdr", "pane process-info", runs())
    f.reply("kraft", EVENTS, {"stdout": ""})
    return f


@pytest.fixture
def state_dir(tmp_path):
    return tmp_path / "state"


def bridge(state_dir, *, notify=False):
    return kraft_herdr.Bridge(kraft_herdr.Herdr(), "kraft", state_dir, notify=notify)


def board(fakes, *rows):
    fakes.reply("kraft", LIST, {"stdout": list(rows)})


def reports(fakes):
    """(pane, state, message) for every report-agent call."""
    out = []
    for argv in fakes.calls("herdr", "pane report-agent"):
        out.append((argv[2], argv[argv.index("--state") + 1], argv[argv.index("--message") + 1]))
    return out


def labels(fakes):
    """(pane, state labels) for every report-metadata call: what the sidebar shows."""
    out = []
    for argv in fakes.calls("herdr", "pane report-metadata"):
        out.append((argv[2], [argv[i + 1] for i, a in enumerate(argv) if a == "--state-label"]))
    return out


def test_reconcile_opens_a_tab_per_live_item_and_reports_states(fakes, state_dir):
    """Three items, one of them finished and with a tab already: two live tabs
    are opened, and the finished one is told so."""
    state_dir.mkdir()
    (state_dir / "panes.json").write_text(
        json.dumps(
            {
                "items": {
                    "cccccccc1": {"pane": "w1:p3", "label": "cccccccc old", "status": "running"}
                }
            }
        )
    )
    fakes.reply(
        "herdr",
        "pane list",
        result(panes=[{"pane_id": "w1:p3", "label": "cccccccc old"}]),
    )
    fakes.reply(
        "herdr",
        "plugin pane open",
        [
            opened("w1:p1"),
            opened("w1:p2"),
        ],
    )
    board(
        fakes,
        row("aaaaaaaa1", "running", current_node_id="implementation"),
        row("bbbbbbbb1", "needs_you", pending_gate="plan_review"),
        row("cccccccc1", "done"),
    )
    bridge(state_dir).reconcile()

    opens = fakes.calls("herdr", "plugin pane open")
    assert len(opens) == 2
    assert {a[a.index("--env") + 1] for a in opens} == {
        "KRAFT_ITEM=aaaaaaaa1",
        "KRAFT_ITEM=bbbbbbbb1",
    }
    assert all("--no-focus" in a and a[a.index("--placement") + 1] == "tab" for a in opens)
    assert ("w1:p1", "working", "implementation") in reports(fakes)
    assert ("w1:p2", "blocked", "plan_review") in reports(fakes)
    assert reports(fakes).count(("w1:p3", "idle", "merged")) == 1
    # Herdr's sidebar shows these, not `--message`; an unseen idle agent reads `done`.
    assert ("w1:p1", ["working=implementation"]) in labels(fakes)
    assert ("w1:p2", ["blocked=plan_review"]) in labels(fakes)
    assert ("w1:p3", ["idle=merged", "done=merged"]) in labels(fakes)
    # Both: the tab bar shows the tab's name, and the pane's is how it is found again.
    assert fakes.calls("herdr", "pane rename")[0][2:] == ["w1:p1", "aaaaaaaa a title"]
    assert fakes.calls("herdr", "tab rename")[0][2:] == ["w1:t1", "aaaaaaaa a title"]


def test_every_report_carries_the_source_agent_and_an_increasing_seq(fakes, state_dir):
    board(fakes, row("aaaaaaaa1", "running"))
    b = bridge(state_dir)
    b.reconcile()
    b.reconcile()
    calls = fakes.calls("herdr", "pane report-agent")
    assert all(a[a.index("--source") + 1] == "custom:kraft" for a in calls)
    assert all(a[a.index("--agent") + 1] == "kraft" for a in calls)
    # Herdr restarts the tab's process itself from the command reported after `--`,
    # and refuses one that starts with a path.
    assert all(a[a.index("--") + 1] == "python3" for a in calls)
    assert all(a[a.index("--") + 3 :] == ["item", "aaaaaaaa1", "kraft"] for a in calls)
    seqs = [int(a[a.index("--seq") + 1]) for a in calls]
    assert seqs == sorted(seqs) and seqs[0] > 1_700_000_000_000  # milliseconds, not seconds


@pytest.mark.parametrize("workspace", ["w1", "w2"], ids=["beside-the-bridge", "elsewhere"])
def test_reconcile_readopts_tabs_by_label_after_restart(fakes, state_dir, workspace):
    """Herdr restarted: the panes are there under their labels, and panes.json
    names stale ids. No second set of tabs may open, whichever workspace they are in."""
    state_dir.mkdir()
    (state_dir / "panes.json").write_text(
        json.dumps({"items": {"aaaaaaaa1": {"pane": "w9:p9", "status": "running"}}})
    )
    pane = {"pane_id": f"{workspace}:p5", "tab_id": f"{workspace}:t5", "label": "aaaaaaaa a title"}
    fakes.reply("herdr", "pane list", result(panes=[pane]))
    here = [pane] if workspace == "w1" else []
    fakes.reply("herdr", "pane list --workspace w1", result(panes=here))
    board(fakes, row("aaaaaaaa1", "running"))
    bridge(state_dir).reconcile()

    assert fakes.calls("herdr", "plugin pane open") == []
    assert reports(fakes)[0][0] == pane["pane_id"]
    saved = json.loads((state_dir / "panes.json").read_text())
    assert saved["items"]["aaaaaaaa1"]["pane"] == pane["pane_id"]


def test_a_retitled_item_keeps_its_tab(fakes, state_dir):
    state_dir.mkdir()
    (state_dir / "panes.json").write_text(
        json.dumps({"items": {"aaaaaaaa1": {"pane": "w1:p5", "label": "aaaaaaaa old"}}})
    )
    pane = {"pane_id": "w1:p5", "tab_id": "w1:t5", "label": "aaaaaaaa old"}
    fakes.reply("herdr", "pane list", result(panes=[pane]))
    board(fakes, row("aaaaaaaa1", "running", title="new"))
    bridge(state_dir).reconcile()
    assert fakes.calls("herdr", "plugin pane open") == []
    assert [a[2:] for a in fakes.calls("herdr", "pane rename")] == [["w1:p5", "aaaaaaaa new"]]
    assert [a[2:] for a in fakes.calls("herdr", "tab rename")] == [["w1:t5", "aaaaaaaa new"]]


def test_a_tab_is_named_once(fakes, state_dir):
    """A tab from a plugin that named only panes gets its name on the first pass.
    After that a person's own name for the tab stays."""
    state_dir.mkdir()
    (state_dir / "panes.json").write_text(
        json.dumps({"items": {"aaaaaaaa1": {"pane": "w1:p5", "label": "aaaaaaaa a title"}}})
    )
    pane = {"pane_id": "w1:p5", "tab_id": "w1:t5", "label": "aaaaaaaa a title"}
    fakes.reply("herdr", "pane list", result(panes=[pane]))
    board(fakes, row("aaaaaaaa1", "running"))
    b = bridge(state_dir)
    b.reconcile()
    b.reconcile()
    assert [a[2:] for a in fakes.calls("herdr", "tab rename")] == [["w1:t5", "aaaaaaaa a title"]]
    # Moved to another workspace: Herdr gives it a new tab, named with a number.
    fakes.reply("herdr", "pane list", result(panes=[{**pane, "tab_id": "w5:t1"}]))
    b.reconcile()
    assert fakes.calls("herdr", "tab rename")[1:] == [["tab", "rename", "w5:t1", pane["label"]]]


@pytest.mark.parametrize("refused", ["pane rename", "tab rename"])
def test_a_refused_name_is_tried_again(fakes, state_dir, refused):
    """The item's state goes in all the same, and the next pass finds the tab it
    opened, still under the title it opens with."""
    fakes.reply("herdr", refused, [{"exit": 1, "stderr": "no"}, result()])
    pane = {**opened("w1:p9")["stdout"]["result"]["plugin_pane"]["pane"], "label": "Kraft item"}
    fakes.reply("herdr", "pane list", [result(panes=[]), result(panes=[pane])])
    board(fakes, row("aaaaaaaa1", "running"))
    b = bridge(state_dir)
    b.reconcile()
    assert reports(fakes) == [("w1:p9", "working", "running")]
    b.reconcile()
    assert len(fakes.calls("herdr", "plugin pane open")) == 1
    assert fakes.calls("herdr", refused)[1][-1] == "aaaaaaaa a title"


def test_a_tab_name_herdr_always_refuses_leaves_a_persons_pane_name(fakes, state_dir):
    save(state_dir, aaaaaaaa1={"pane": "w1:p5", "terminal": "term-5", "label": "aaaaaaaa a title"})
    pane = {"pane_id": "w1:p5", "tab_id": "w1:t5", "terminal_id": "term-5", "label": "my notes"}
    fakes.reply("herdr", "pane list", result(panes=[pane]))
    fakes.reply("herdr", "tab rename", {"exit": 1, "stderr": "no"})
    board(fakes, row("aaaaaaaa1", "running"))
    b = bridge(state_dir)
    b.reconcile()
    b.reconcile()
    assert fakes.calls("herdr", "pane rename") == []
    assert len(fakes.calls("herdr", "tab rename")) == 2


def test_a_tab_whose_first_report_failed_is_found_again(fakes, state_dir):
    fakes.reply("herdr", "pane rename", {"exit": 1, "stderr": "no"})
    fakes.reply("herdr", "pane report-agent", {"exit": 1, "stderr": "no"})
    pane = {**opened("w1:p9")["stdout"]["result"]["plugin_pane"]["pane"], "label": "Kraft item"}
    fakes.reply("herdr", "pane list", [result(panes=[]), result(panes=[pane])])
    board(fakes, row("aaaaaaaa1", "running"))
    b = bridge(state_dir)
    b.reconcile()
    b.reconcile()
    assert len(fakes.calls("herdr", "plugin pane open")) == 1


def test_a_retitle_after_a_failed_report_keeps_the_tab(fakes, state_dir):
    """The name the pane got is written down even though its state never went in."""
    fakes.reply("herdr", "pane report-agent", {"exit": 1, "stderr": "no"})
    pane = {"pane_id": "w1:p9", "tab_id": "w1:t9", "label": "aaaaaaaa a title"}
    fakes.reply("herdr", "pane list", [result(panes=[]), result(panes=[pane])])
    b = bridge(state_dir)
    for title in ("a title", "new"):
        board(fakes, row("aaaaaaaa1", "running", title=title))
        b.reconcile()
    assert len(fakes.calls("herdr", "plugin pane open")) == 1


TITLE = "aaaaaaaa a title"
SCRIPT = "/plugins/herdr/kraft_herdr.py"


@pytest.mark.parametrize(
    ("record", "running", "agent"),
    [
        pytest.param({"terminal": "term-1"}, None, None, id="renamed"),
        # Herdr restarted before the bridge saw the new name: another terminal.
        # Herdr forgets our agent then, until the bridge reports it.
        pytest.param({"terminal": "term-0"}, NOT_STARTED, None, id="restarted-not-opened-yet"),
        pytest.param({"terminal": "term-0"}, NOT_STARTED, "kraft", id="restarted-and-reported"),
        pytest.param(
            {"terminal": "term-0"},
            runs(SCRIPT, "item", "aaaaaaaa1", "kraft"),
            None,
            id="restarted",
        ),
        # A record from before terminals were kept.
        pytest.param({}, runs("kraft_herdr.py", "item"), None, id="updated"),
    ],
)
def test_an_item_pane_a_person_renamed_keeps_its_tab(fakes, state_dir, record, running, agent):
    """And its name: the bridge gives each title once."""
    named = {"pane": "w1:p5", "label": TITLE, "named": ["w1:t5", TITLE]}
    save(state_dir, aaaaaaaa1={**named, **record})
    pane = {"pane_id": "w1:p5", "tab_id": "w1:t5", "terminal_id": "term-1", "label": "my notes"}
    fakes.reply("herdr", "pane list", result(panes=[{**pane, "agent": agent}]))
    if running:
        fakes.reply("herdr", "pane process-info", running)
    board(fakes, row("aaaaaaaa1", "running"))
    b = bridge(state_dir)
    b.reconcile()
    b.reconcile()
    assert fakes.calls("herdr", "plugin pane open") == fakes.calls("herdr", "pane rename") == []
    assert [r[0] for r in reports(fakes)] == ["w1:p5", "w1:p5"]


@pytest.mark.parametrize("name", ["my notes", "aaaaaaaa old"], ids=["renamed", "retitled"])
def test_a_pane_moved_under_another_name_is_found(fakes, state_dir, name):
    """Moved to another workspace, so its id is new, and not called what the item
    is called now. A person's own pane of the same name isn't it."""
    save(state_dir, aaaaaaaa1={"pane": "w1:p5", "terminal": "term-5"})
    own = {"pane_id": "w1:p1", "tab_id": "w1:t1", "label": name, "terminal_id": "term-1"}
    moved = {"pane_id": "w5:p1", "tab_id": "w5:t1", "label": name, "terminal_id": "term-5"}
    fakes.reply("herdr", "pane list", result(panes=[own, moved]))
    board(fakes, row("aaaaaaaa1", "running"))
    bridge(state_dir).reconcile()
    assert fakes.calls("herdr", "plugin pane open") == []
    assert [r[0] for r in reports(fakes)] == ["w5:p1"]


@pytest.mark.parametrize(
    "record",
    [
        pytest.param({"pane": "w1:p5", "terminal": "term-5"}, id="closed"),
        # Herdr's ids started over, and the other item's tab got this one's.
        pytest.param({"pane": "w1:p6", "terminal": "term-0"}, id="same-id"),
    ],
)
@pytest.mark.parametrize(
    ("label", "name"),
    [("wip", "wip"), (None, "wip"), (TITLE, TITLE)],
    ids=["name-in-the-record", "no-name", "the-other-items-title"],
)
def test_a_name_two_panes_share_is_not_an_items(fakes, state_dir, record, label, name):
    """A person called both items' panes `wip` and closed one: a takeover there
    must not reach the other item."""
    save(
        state_dir,
        aaaaaaaa1={**record, "label": label},
        bbbbbbbb1={"pane": "w1:p6", "terminal": "term-6", "label": label},
    )
    other = {"pane_id": "w1:p6", "tab_id": "w1:t6", "terminal_id": "term-6", "label": name}
    fakes.reply("herdr", "pane list", result(panes=[{**other, "agent": "kraft"}]))
    fakes.reply("herdr", "pane process-info", runs("kraft_herdr.py", "item"))
    board(fakes, row("aaaaaaaa1", "running"), row("bbbbbbbb1", "running"))
    bridge(state_dir).reconcile()
    assert [r[0] for r in reports(fakes)] == ["w1:p9", "w1:p6"]
    assert {i: r["pane"] for i, r in saved(state_dir).items()} == {
        "aaaaaaaa1": "w1:p9",
        "bbbbbbbb1": "w1:p6",
    }


@pytest.mark.parametrize("label", [None, "Kraft item"])
def test_an_unnamed_pane_is_not_another_items(fakes, state_dir, label):
    state_dir.mkdir()
    (state_dir / "panes.json").write_text(
        json.dumps({"items": {"aaaaaaaa1": {"pane": "w1:p7", "label": label}}})
    )
    other = {"pane_id": "w1:p5", "tab_id": "w1:t5", "label": label, "agent": "kraft"}
    fakes.reply("herdr", "pane list", result(panes=[other]))
    board(fakes, row("aaaaaaaa1", "running"))
    bridge(state_dir).reconcile()
    assert len(fakes.calls("herdr", "plugin pane open")) == 1


@pytest.mark.parametrize(
    ("tab", "renames"),
    [
        pytest.param("w1:t5", [], id="moved-into-a-persons-tab"),
        # Its own tab, with a takeover's pane beside it.
        pytest.param(
            "w3:t1", [["w3:t1", "aaaaaaaa a title"], ["w3:t1", "aaaaaaaa new"]], id="split"
        ),
    ],
)
def test_a_shared_tab_is_renamed_only_if_it_was_the_items(fakes, state_dir, tab, renames):
    """Also when the item is retitled later: only the pane follows in a person's tab."""
    state_dir.mkdir()
    old = "aaaaaaaa old"
    record = {"pane": "w3:p2", "label": old, "named": [tab, old], "tab": tab, "terminal": "t2"}
    (state_dir / "panes.json").write_text(json.dumps({"items": {"aaaaaaaa1": record}}))
    item = {"pane_id": "w3:p2", "tab_id": "w3:t1", "label": old, "terminal_id": "t2"}
    fakes.reply("herdr", "pane list", result(panes=[{"pane_id": "w3:p1", "tab_id": "w3:t1"}, item]))
    b = bridge(state_dir)
    for title in ("a title", "new"):
        board(fakes, row("aaaaaaaa1", "running", title=title))
        b.reconcile()
    assert [a[3] for a in fakes.calls("herdr", "pane rename")] == [
        "aaaaaaaa a title",
        "aaaaaaaa new",
    ]
    assert [a[2:] for a in fakes.calls("herdr", "tab rename")] == renames


def test_a_new_tab_is_named_even_under_an_old_tabs_id(fakes, state_dir):
    """Herdr's ids start over when its saved session is lost, so the tab just opened
    can have the id of the one already named."""
    state_dir.mkdir()
    label = "aaaaaaaa a title"
    record = {"pane": "w1:p9", "label": label, "named": ["w1:t9", label], "tab": "w1:t9"}
    (state_dir / "panes.json").write_text(json.dumps({"items": {"aaaaaaaa1": record}}))
    board(fakes, row("aaaaaaaa1", "running"))
    bridge(state_dir).reconcile()
    assert len(fakes.calls("herdr", "plugin pane open")) == 1
    assert [a[2:] for a in fakes.calls("herdr", "tab rename")] == [["w1:t9", label]]
    assert [a[2:] for a in fakes.calls("herdr", "pane rename")] == [["w1:p9", label]]


def test_a_pane_belongs_to_one_item(fakes, state_dir):
    """Herdr's ids started over, and an old item's record names the tab of a new
    one: the old item's end must not be reported there, nor a takeover find it."""
    state_dir.mkdir()
    old = {"pane": "w1:p5", "label": "cccccccc old", "status": "running"}
    (state_dir / "panes.json").write_text(json.dumps({"items": {"cccccccc1": old}}))
    pane = {"pane_id": "w1:p5", "tab_id": "w1:t5", "label": "aaaaaaaa a title", "agent": "kraft"}
    fakes.reply("herdr", "pane list", result(panes=[pane]))
    board(fakes, row("aaaaaaaa1", "running"))
    bridge(state_dir).reconcile()
    assert reports(fakes) == [("w1:p5", "working", "running")]
    items = json.loads((state_dir / "panes.json").read_text())["items"]
    assert [i for i, r in items.items() if r.get("pane") == "w1:p5"] == ["aaaaaaaa1"]


@pytest.mark.parametrize("status", ["running", "done"])
@pytest.mark.parametrize(
    ("recorded", "now", "running"),
    [
        pytest.param(TITLE, "notes", runs(), id="renamed"),
        pytest.param(None, None, runs(), id="neither-has-a-name"),
        pytest.param("notes", "notes", runs(), id="a-name-a-person-gave-both"),
        pytest.param(TITLE, "wip", runs(SCRIPT, "item", "bbbbbbbb1", "kraft"), id="another-items"),
        # Herdr restarted once more: it holds back a tab with an agent until it is opened.
        pytest.param(TITLE, None, NOT_STARTED, id="a-persons-agent-not-opened-yet"),
    ],
)
def test_a_pane_id_that_now_names_another_pane_is_left_alone(
    fakes, state_dir, status, recorded, now, running
):
    """Herdr's saved session was lost and its ids start over: the recorded pane is
    now a person's own."""
    state_dir.mkdir()
    (state_dir / "panes.json").write_text(
        json.dumps({"items": {"aaaaaaaa1": {"pane": "w1:p5", "label": recorded}}})
    )
    pane = {"pane_id": "w1:p5", "tab_id": "w1:t5", "label": now, "agent": "claude"}
    fakes.reply("herdr", "pane list", result(panes=[pane]))
    fakes.reply("herdr", "pane process-info", running)
    board(fakes, row("aaaaaaaa1", status))
    bridge(state_dir).reconcile()
    assert "w1:p5" not in [a[2] for a in fakes.calls("herdr", "pane rename")]
    assert "w1:p5" not in [r[0] for r in reports(fakes)]


@pytest.mark.parametrize(
    ("panes", "want"),
    [
        pytest.param([{"pane_id": "w1:p0", "workspace_id": "w5"}], "w5", id="listed"),
        # Moving a pane to another workspace gives it a new id.
        pytest.param(
            [{"pane_id": "w5:p1", "workspace_id": "w5", "label": "kraft bridge"}], "w5", id="moved"
        ),
        pytest.param(
            [
                {"pane_id": "w5:p1", "workspace_id": "w5", "label": "kraft bridge"},
                {"pane_id": "w1:p0", "workspace_id": "w1"},
            ],
            "w1",
            id="its-id-before-its-name",
        ),
        pytest.param([], "w1", id="not-listed"),
    ],
)
def test_items_open_where_the_bridge_is(fakes, state_dir, panes, want):
    """Never in a workspace found by name: Herdr names one after its folder, so a
    person's own can be called Kraft too."""
    kraft = {"label": "Kraft", "workspace_id": "w3"}
    fakes.reply("herdr", "workspace list", result(workspaces=[kraft]))
    fakes.reply("herdr", "pane list", result(panes=panes))
    board(fakes, row("aaaaaaaa1", "running"))
    bridge(state_dir).reconcile()
    (call,) = fakes.calls("herdr", "plugin pane open")
    assert call[call.index("--workspace") + 1] == want
    assert fakes.calls("herdr", "workspace create") == []


def test_missing_item_is_reported_finished_once(fakes, state_dir):
    """Archived or abandoned, it drops out of the list: told once, never reopened."""
    fakes.reply("herdr", "pane list", result(panes=[]))
    board(fakes, row("aaaaaaaa1", "running"))
    pane = {"pane_id": "w1:p9", "tab_id": "w1:t9", "label": "aaaaaaaa a title"}
    fakes.reply("herdr", "pane list", result(panes=[pane]))
    b = bridge(state_dir)
    b.reconcile()
    board(fakes)
    b.reconcile()
    b.reconcile()
    assert reports(fakes).count(("w1:p9", "idle", "archived")) == 1
    assert fakes.calls("herdr", "plugin pane open") == []
    # and it stays closed if it ever comes back on the list as ended
    board(fakes, row("aaaaaaaa1", "archived"))
    b.reconcile()
    assert reports(fakes).count(("w1:p9", "idle", "archived")) == 1


def test_a_finished_item_that_never_had_a_tab_gets_none(fakes, state_dir):
    board(fakes, row("aaaaaaaa1", "done"), row("bbbbbbbb1", "cancelled"))
    bridge(state_dir).reconcile()
    assert fakes.calls("herdr", "plugin pane open") == []
    assert reports(fakes) == []


def test_a_failing_item_does_not_stop_the_others(fakes, state_dir):
    fakes.reply(
        "herdr",
        "plugin pane open",
        [{"exit": 1, "stderr": "no"}, opened("w1:p2")],
    )
    board(fakes, row("aaaaaaaa1", "running"), row("bbbbbbbb1", "running"))
    bridge(state_dir).reconcile()
    assert [r[0] for r in reports(fakes)] == ["w1:p2"]


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param({"stdout": "opened!"}, id="not-json"),
        pytest.param(result(pane={"id": 1}), id="another-shape"),
        pytest.param({"sleep": 30}, id="no-answer"),
    ],
)
def test_a_tab_herdr_does_not_name_is_opened_once(fakes, state_dir, monkeypatch, answer):
    """It may well be open: asking again on every pass would fill the workspace.
    The other items still get theirs, and are remembered."""
    monkeypatch.setattr(kraft_herdr, "HERDR_TIMEOUT", 1.0)
    fakes.reply("herdr", "plugin pane open", [answer, opened("w1:p2")])
    board(fakes, row("aaaaaaaa1", "running"), row("bbbbbbbb1", "running"))
    b = bridge(state_dir)
    started = time.monotonic()
    b.reconcile()
    assert time.monotonic() - started < 15
    pane = opened("w1:p2")["stdout"]["result"]["plugin_pane"]["pane"]
    fakes.reply("herdr", "pane list", result(panes=[pane]))
    b.reconcile()
    assert len(fakes.calls("herdr", "plugin pane open")) == 2
    assert [r[0] for r in reports(fakes)] == ["w1:p2", "w1:p2"]


@pytest.mark.parametrize(
    "answer", [{"stdout": "panes!"}, result(), result(panes=[{"id": "w1:p5"}])]
)
def test_a_pane_list_that_cannot_be_read_is_not_an_empty_one(fakes, state_dir, answer):
    fakes.reply("herdr", "pane list", answer)
    board(fakes, row("aaaaaaaa1", "running"))
    with pytest.raises(kraft_herdr.CommandFailed):
        bridge(state_dir).reconcile()
    assert fakes.calls("herdr", "plugin pane open") == []


@pytest.mark.parametrize("record", [None, "w1:p5"])
def test_a_broken_record_is_an_item_without_one(fakes, state_dir, record):
    """And costs no other item its own."""
    other = {"pane": None, "status": "archived", "finished": True}
    save(state_dir, aaaaaaaa1=record, bbbbbbbb1=other)
    board(fakes, row("aaaaaaaa1", "running"))
    bridge(state_dir).reconcile()
    assert [r[0] for r in reports(fakes)] == ["w1:p9"]
    assert saved(state_dir)["bbbbbbbb1"]["finished"]


def test_a_kraft_that_hangs_is_given_up(fakes, state_dir, monkeypatch):
    monkeypatch.setattr(kraft_herdr, "KRAFT_TIMEOUT", 0.5)
    fakes.reply("kraft", LIST, {"sleep": 30})
    started = time.monotonic()
    with pytest.raises(kraft_herdr.CommandFailed, match="no answer"):
        bridge(state_dir).reconcile()
    assert time.monotonic() - started < 10


def test_a_board_row_it_cannot_read_loses_no_tab(fakes, state_dir):
    """The tabs this pass opened are written down, or the next one opens them again."""
    board(fakes, row("aaaaaaaa1", "running"), {"title": "no id"})
    with pytest.raises(KeyError):
        bridge(state_dir).reconcile()
    assert saved(state_dir)["aaaaaaaa1"]["pane"] == "w1:p9"


def test_a_refused_label_still_records_the_item(fakes, state_dir):
    """The state went in; a label Herdr turns down must not stop the item being
    recorded, or it would never notify and never be marked finished."""
    fakes.reply("herdr", "pane report-metadata", {"exit": 1, "stderr": "no"})
    board(fakes, row("aaaaaaaa1", "needs_you"))
    bridge(state_dir).reconcile()
    assert reports(fakes) == [("w1:p9", "blocked", "needs you")]
    saved = json.loads((state_dir / "panes.json").read_text())["items"]["aaaaaaaa1"]
    assert saved["status"] == "needs_you"


def test_second_bridge_exits_on_the_lock(state_dir):
    first = kraft_herdr.acquire_lock(state_dir)
    assert first is not None
    assert kraft_herdr.acquire_lock(state_dir) is None
    first.close()
    assert kraft_herdr.acquire_lock(state_dir) is not None


def test_stream_end_reconnects(fakes, state_dir, monkeypatch):
    """The server restarted and the stream ended: ask again, and read the board
    again, without a second set of tabs."""
    monkeypatch.setattr(kraft_herdr, "BACKOFF_MIN", 0)
    monkeypatch.setattr(kraft_herdr, "BACKOFF_MAX", 0)
    board(fakes, row("aaaaaaaa1", "running"))
    fakes.reply(
        "herdr",
        "pane list",
        [result(panes=[]), result(panes=[{"pane_id": "w1:p9", "label": "aaaaaaaa a title"}])],
    )
    bridge(state_dir).run(max_cycles=3)
    assert len(fakes.calls("kraft", EVENTS)) == 3
    assert len(fakes.calls("kraft", LIST)) == 3
    assert len(fakes.calls("herdr", "plugin pane open")) == 1


def test_the_bridge_outlives_a_kraft_it_cannot_start(fakes, state_dir, monkeypatch, capsys):
    """Nothing restarts the bridge: a `kraft` that is not there is an error in the
    pane and another try, never the end of the loop."""
    monkeypatch.setattr(kraft_herdr, "BACKOFF_MIN", 0)
    monkeypatch.setattr(kraft_herdr, "BACKOFF_MAX", 0)
    gone = kraft_herdr.Bridge(kraft_herdr.Herdr(), str(state_dir / "no-kraft"), state_dir)
    gone.run(max_cycles=2)
    assert capsys.readouterr().out.count("error:") == 2


def test_events_trigger_a_reconcile_without_waiting_a_minute(fakes, state_dir, monkeypatch):
    """A line from the stream is the signal; the debounce only spaces them."""
    monkeypatch.setattr(kraft_herdr, "BACKOFF_MIN", 0)
    monkeypatch.setattr(kraft_herdr, "BACKOFF_MAX", 0)
    monkeypatch.setattr(kraft_herdr, "DEBOUNCE", 0.05)
    board(fakes, row("aaaaaaaa1", "running"))
    fakes.reply("kraft", EVENTS, {"stdout": '{"type": "node_started", "seq": 5}\n'})
    started = time.monotonic()
    bridge(state_dir).run(max_cycles=1)
    assert len(fakes.calls("kraft", LIST)) >= 1
    assert time.monotonic() - started < 10


@pytest.mark.parametrize("notify", [True, False])
def test_notify_on_needs_you_only_when_enabled(fakes, state_dir, notify):
    state_dir.mkdir()
    (state_dir / "panes.json").write_text(
        json.dumps(
            {"items": {"aaaaaaaa1": {"pane": "w1:p9", "label": "aaaaaaaa t", "status": "running"}}}
        )
    )
    pane = {"pane_id": "w1:p9", "tab_id": "w1:t9", "label": "aaaaaaaa t"}
    fakes.reply("herdr", "pane list", result(panes=[pane]))
    fakes.reply("kraft", "view show", {"stdout": {"stop_reason": "r" * 400}})
    board(fakes, row("aaaaaaaa1", "needs_you", title="t" * 100))
    bridge(state_dir, notify=notify).reconcile()
    shown = fakes.calls("herdr", "notification show")
    if not notify:
        assert shown == [] and fakes.calls("kraft", "view show") == []
        return
    (call,) = shown
    assert len(call[2]) == 80 and len(call[call.index("--body") + 1]) == 240
    # a second pass with the item still needing you says nothing more
    bridge(state_dir, notify=notify).reconcile()
    assert len(fakes.calls("herdr", "notification show")) == 1


def test_an_item_first_seen_already_needing_you_is_not_announced(fakes, state_dir):
    """A bridge that has just started would otherwise notify for every item that
    was waiting before it was."""
    board(fakes, row("aaaaaaaa1", "needs_you"))
    bridge(state_dir, notify=True).reconcile()
    assert fakes.calls("herdr", "notification show") == []
