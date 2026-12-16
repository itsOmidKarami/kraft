"""The Item's Chain tab: a row per node, an open node's passes, sessions, plan
tasks and gate decisions, and the keys that move through them."""

from __future__ import annotations

import json

import pytest
from support.console_board import (
    GATE,
    NOW,
    _detail,
    _event,
    _iso,
    _opened,
    _row,
    _serve,
    _serve_events,
)
from support.console_chain import (
    FROZEN,
    ID,
    REVIEWED,
    _chain_tab,
    _done,
    _flow,
    _rejected,
    _run,
    _running,
    _session,
    _words,
)

from kraft.console import chain, pulse


@pytest.mark.parametrize(
    ("detail", "events", "rows"),
    [
        (
            _done(),
            [],
            [
                "✓ spec $0.400 · 4m",
                "✓ approve spec (gate)",
                "✓ plan",
                "▸ ✓ implement ≥$2.41 · 2h",
            ],
        ),
        (
            _detail(_row(ID, "running", current_node_id="plan")),
            [],
            ["✓ spec", "✓ approve spec (gate)", "▸ * plan", "· implement"],
        ),
        (
            _detail(
                _row(
                    ID,
                    "failed",
                    current_node_id="plan",
                    stop={"kind": "failed", "node": "plan", "reason": "tests failed"},
                )
            ),
            [],
            ["✓ spec", "✓ approve spec (gate)", "▸ ✗ plan", "· implement"],
        ),
        (
            _detail(_row(ID, "running", current_node_id="plan")),
            [_event(4, "node_skipped", 30, node="spec_approval")],
            ["✓ spec", "↷ approve spec (gate)", "▸ * plan", "· implement"],
        ),
        (
            _detail(_row(ID, "cancelled", current_node_id="plan")),
            [],
            ["✓ spec", "✓ approve spec (gate)", "▸ plan cancelled", "· implement"],
        ),
        (
            _detail(_row(ID, "running", current_node_id="plan")),
            [_event(4, "node_skipped", 30, node="implement")],
            ["✓ spec", "✓ approve spec (gate)", "▸ * plan", "· implement"],
        ),
        (
            _done(worker_sessions=[_session("implement", "author", 1, 5, cost_usd=None)]),
            [_event(4, "node_skipped", 30, node="implement")],
            ["✓ spec $0.400 · 4m", "✓ approve spec (gate)", "✓ plan", "▸ ✓ implement ≥$2.41 · 2h"],
        ),
    ],
    ids=[
        "done-with-spend",
        "running",
        "failed",
        "skipped-gate",
        "cancelled-stops-the-done-marks",
        "skipped-then-not-reached",
        "skipped-then-run-again",
    ],
)
def test_a_row_a_node_with_its_mark_gate_and_spend(board, monkeypatch, detail, events, rows):
    """One row per node of the chain, named as the web names it, a gate marked,
    what a node cost and took on the right when the usage says; the cursor on
    the node the item stands on, else the last one done."""
    lines, _ = _run(board, monkeypatch, detail, events)
    assert lines == rows


def test_a_node_id_is_drawn_as_typed(board, monkeypatch):
    """Markup is off for every server string: a node id with brackets in it."""
    row = _row(
        ID, "running", current_node_id="a[/]b", chain_definition={"nodes": [{"id": "a[/]b"}]}
    )
    lines, _ = _run(board, monkeypatch, _detail(row))
    assert lines == ["▸ * a[/]b"]


@pytest.mark.parametrize(
    ("keys", "at"),
    [
        ([], "plan"),
        (["j"], "implement"),
        (["down", "down"], "implement"),
        (["k"], "approve spec (gate)"),
        (["up", "up", "up", "up"], "spec"),
        (["home"], "spec"),
        (["end"], "implement"),
    ],
    ids=[
        "starts-on-current",
        "j",
        "down-stops-at-the-end",
        "k",
        "up-stops-at-the-top",
        "home",
        "end",
    ],
)
def test_the_cursor_moves_by_keys(board, monkeypatch, keys, at):
    """↑ ↓ and `j` `k` move the cursor a node; Home and End go to the ends."""
    detail = _detail(_row(ID, "running", current_node_id="plan"))
    lines, _ = _run(board, monkeypatch, detail, keys=keys)
    assert [line for line in lines if "▸" in line][0].endswith(at)


def test_enter_opens_a_node_and_left_or_escape_close_it_before_the_tabs_move(board, monkeypatch):
    """Enter opens the node; ← or Esc closes it. On the list ← and → still
    switch tabs, so a closed node's ← leaves the tab and an open one's does not."""
    detail = _flow(_session("implement", "author", 1, 20))
    _serve(monkeypatch, detail, calls=[])
    _serve_events(monkeypatch, [])
    console = board([detail])

    async def scenario(app, pilot):
        await _chain_tab(console, app, pilot)
        seen = []
        for key in ("enter", "left", "enter", "escape", "enter", "right", "left"):
            await pilot.press(key)
            seen.append((key, app.view.chain_open, app.view.tab, app.view.id))
        return seen

    assert console.run(scenario) == [
        ("enter", True, "chain", "item"),
        ("left", False, "chain", "item"),
        ("enter", True, "chain", "item"),
        ("escape", False, "chain", "item"),
        ("enter", True, "chain", "item"),
        ("right", True, "activity", "item"),  # → is a tab key on the list and in a node
        ("left", True, "chain", "item"),
    ]


@pytest.mark.parametrize(
    ("detail", "events", "shown"),
    [
        (
            _flow(
                _session("implement", "author", 1, 40, **{"pass": 1}),
                _session(
                    "implement", "author", 2, 20, **{"pass": 1, "attempt": 2, "cost_usd": None}
                ),
                _session(
                    "implement",
                    "author",
                    3,
                    10,
                    **{
                        "pass": 2,
                        "status": "running",
                        "wall_ms": None,
                        "exited_at": None,
                        "cost_usd": None,
                    },
                ),
                _session("implement", "reviewer", 4, 5),
                node_passes={
                    "implement": [
                        {"pass": 1},
                        {"pass": 2, "reason": "reject", "gate": "final_review"},
                    ]
                },
                chain_definition=REVIEWED,
            ),
            [_rejected(5, 15, "implement", "too [/] vague")],
            [
                "done",
                "pass 2 of 2 after changes were requested at approve final review: too [/] vague",
                "▸ author · attempt 1 · ● running · 10m 0s",
                "pass 1 of 2",
                "author · attempt 2 · done · 1m",
                "author · attempt 1 · done · 1m · $0.500",
                "not tied to a pass",
                "reviewer · attempt 1 · done · 1m · $0.500",
            ],
        ),
        (
            _flow(
                _session("implement", "author", 1, 40),
                _session("implement", "author", 2, 20),
                chain_definition=REVIEWED,
            ),
            [],
            [
                "done",
                "▸ author · attempt 1 · done · 1m · $0.500",
                "author · attempt 1 · done · 1m · $0.500",
            ],
        ),
        (_done(chain_definition=REVIEWED), [], ["done"]),
        (
            _flow(
                _session("implement", "author", 1, 20, status="done_with_concerns"),
                chain_definition=REVIEWED,
            ),
            [],
            ["done", "▸ author · attempt 1 · done with concerns · 1m · $0.500"],
        ),
    ],
    ids=["two-passes", "one-pass", "no-session", "status-in-words"],
)
def test_an_open_node_lists_its_passes_and_sessions_newest_first(
    board, monkeypatch, detail, events, shown
):
    """A node that ran more than once is told by pass, newest first, each with
    what sent it back and the rejection's note whole; its sessions are
    `task · attempt · status · time · cost`; a field the server left out is
    left out."""
    lines, _ = _run(board, monkeypatch, detail, events, keys=["up", "enter"])
    after = lines[lines.index(next(line for line in lines if "implement" in line)) + 1 :]
    after = after[: after.index("✓ approve final review (gate)")]
    assert [line for line in after if line] == shown


def test_enter_on_a_session_opens_the_log_on_exactly_that_session(board, monkeypatch):
    """↓ moves among the open node's sessions and Enter shows the Log of the
    one under the cursor, not the newest."""
    detail = _flow(
        _session("implement", "author", 1, 40),
        _session("implement", "author", 2, 20),
        _session("implement", "author", 3, 10),
    )
    _serve(monkeypatch, detail, calls=[])
    _serve_events(monkeypatch, [])
    console = board([detail])

    async def scenario(app, pilot):
        await _chain_tab(console, app, pilot)
        await pilot.press("enter", "down", "enter")
        return app.view.tab, app.view.session_id

    assert console.run(scenario) == ("log", "s-implement-author-2")


def test_an_implement_node_shows_the_plans_tasks_and_those_not_started(board, monkeypatch):
    """The plan's tasks from `progress`: done, the current one, and the rest
    as not started; a task's title is drawn as typed."""
    tasks = [
        {"n": 1, "title": "Parse [/] it", "state": "done", "sha": "abc1234"},
        {"n": 2, "title": "Draw it", "state": "current"},
        {"n": 3, "title": "Ship it", "state": "pending"},
    ]
    detail = _done(progress={"current": 2, "total": 3, "title": "Draw it", "tasks": tasks})
    lines, _ = _run(board, monkeypatch, detail, keys=["enter"])
    # The open node's row keeps its mark: it is the one the detail belongs to.
    assert lines[lines.index("▸ ✓ implement ≥$2.41 · 2h") + 1 :] == [
        "done",
        "",
        "Plan tasks · 1 of 3 done",
        "✓ 1. Parse [/] it abc1234",
        "● 2. Draw it",
        "· 3. Ship it not started",
    ]


def test_a_node_that_is_not_the_implementing_one_has_no_tasks(board, monkeypatch):
    """The plan's tasks belong to the node the frozen chain names; the cursor
    on another node shows none."""
    tasks = [{"n": 1, "title": "Parse it", "state": "done"}]
    detail = _done(progress={"current": 1, "total": 1, "title": "Parse it", "tasks": tasks})
    lines, _ = _run(board, monkeypatch, detail, keys=["home", "enter"])
    assert not any("Plan tasks" in line for line in lines)


@pytest.mark.parametrize(
    ("detail", "events", "keys", "shown"),
    [
        (
            _detail(GATE),
            [],
            ["enter"],
            ["waiting for you · a shows its document to approve, r requests changes"],
        ),
        (
            _done(),
            [
                _event(3, "gate_approved", 50, gate="spec_approval", by="human"),
                _event(4, "gate_rejected", 20, gate="spec_approval", note="vague [/]"),
                _event(5, "gate_approved", 5, gate="spec_approval", by="agent"),
            ],
            ["home", "down", "enter"],
            [
                "done",
                "",
                "5m passed on its own",
                "20m changes requested: vague [/]",
                "50m approved by you",
            ],
        ),
        (
            _done(),
            [
                _event(
                    3,
                    "gate_approved",
                    5,
                    gate="spec_approval",
                    by="agent",
                    agent={"harness": "claude-code", "name": None, "session": None},
                ),
            ],
            ["home", "down", "enter"],
            ["done", "", "5m approved by an assistant that says it is Claude Code"],
        ),
        (
            _done(),
            [
                _event(
                    3,
                    "gate_rejected",
                    5,
                    gate="spec_approval",
                    note="vague",
                    by="assistant",
                    agent={"harness": "claude-code", "name": None, "session": None},
                ),
            ],
            ["home", "down", "enter"],
            ["done", "", "5m changes requested by an assistant that says it is Claude Code: vague"],
        ),
    ],
    ids=[
        "pending",
        "decided",
        "an-outside-agent-is-named-not-passed-on-its-own",
        "a-rejection-names-its-agent",
    ],
)
def test_a_gate_node_says_waiting_or_every_decision_in_the_servers_words(
    board, monkeypatch, detail, events, keys, shown
):
    """A pending gate says it waits for you; a decided one lists its decisions
    newest first, a request for changes with its note whole."""
    lines, _ = _run(board, monkeypatch, detail, events, keys=keys)
    after = lines[next(k for k, line in enumerate(lines) if "approve spec" in line) + 1 :]
    assert after[: len(shown)] == shown


def test_nothing_is_read_or_drawn_while_the_tab_is_not_shown(board, monkeypatch):
    """A live event on another tab reads no events for the Chain tab and draws
    nothing into it; showing the tab reads and draws."""
    detail = _done()
    _serve(monkeypatch, detail, calls=[])
    reads = _serve_events(monkeypatch, [_event(1, "node_started", 5, node="spec")])
    console = board([detail])

    async def scenario(app, pilot):
        await _opened(console, app, pilot, ID)
        app.view.rows_changed([detail | {"updated_at": "2026-10-16T00:00:00+00:00"}], [{"seq": 9}])
        await pilot.pause()
        hidden = (list(reads), _words(app))
        app.view.show_tab("chain")
        await console.until(pilot, lambda: _words(app) and reads)
        return hidden, len(reads)

    assert console.run(scenario) == (([], []), 1)


def test_a_hidden_item_draws_nothing_and_draws_again_when_shown(board, monkeypatch):
    """The Chain tab of an Item another view has hidden is not drawn, and the
    view shown again draws it as it now stands."""
    detail = _done()
    _serve(monkeypatch, detail, calls=[])
    _serve_events(monkeypatch, [])
    console = board([detail])

    async def scenario(app, pilot):
        await _chain_tab(console, app, pilot)
        view, before = app.view, _words(app)
        app.show("server")
        await pilot.pause()
        view.chain_at = 0
        view._write_chain()
        hidden = _words(app)
        app.show("item")
        await console.until(pilot, lambda: _words(app) != before)
        return hidden == before, [line for line in _words(app) if "▸" in line]

    assert console.run(scenario) == (True, ["▸ ✓ spec $0.400 · 4m"])


@pytest.mark.parametrize(
    ("node", "events", "heads"),
    [
        (
            "implement",
            [_rejected(9, 25, "implement", "the newest")],
            [
                "pass 3 of 3 after changes were requested at approve final review: the newest",
                "pass 2 of 3 after changes were requested at approve final review",
            ],
        ),
        (
            "plan",
            [
                _rejected(6, 60, "plan", "back to plan"),
                _rejected(7, 50, "implement", "back to implement"),
            ],
            [
                "pass 2 of 2 after changes were requested at approve final review: back to plan",
                "pass 1 of 2",
            ],
        ),
    ],
    ids=["older-events-cut", "other-target-is-not-its-note"],
)
def test_a_rejection_note_belongs_to_the_pass_it_sent_back(board, monkeypatch, node, events, heads):
    """A pass takes the note of the newest rejection before its first session
    that covers the node: with the older ones cut it says nothing rather than
    the wrong note, and a rejection back to a later node is not a plan pass's."""
    passes = {
        "implement": [
            {"pass": 1},
            {"pass": 2, "reason": "reject", "gate": "final_review"},
            {"pass": 3, "reason": "reject", "gate": "final_review"},
        ],
        "plan": [{"pass": 1}, {"pass": 2, "reason": "reject", "gate": "final_review"}],
    }
    sessions = {
        "implement": [
            _session("implement", "author", 1, 40, **{"pass": 2}),
            _session("implement", "author", 2, 20, **{"pass": 3}),
        ],
        "plan": [
            _session("plan", "author", 1, 70, **{"pass": 1}),
            _session("plan", "author", 2, 45, **{"pass": 2}),
        ],
    }
    detail = _flow(*sessions[node], node_passes={node: passes[node]}, chain_definition=REVIEWED)
    keys = ["enter"] if node == "plan" else ["up", "enter"]
    lines, _ = _run(
        board,
        monkeypatch,
        detail,
        events,
        keys=[*(["home", "j", "j"] if node == "plan" else []), *keys],
    )
    assert [line for line in lines if line.startswith("pass")] == heads


def test_a_live_read_redraws_the_open_node(board, monkeypatch):
    """The tab is read again with the item: a session that ends while a node is
    open shows its new status."""
    running = _session(
        "implement", "author", 1, 5, status="running", exited_at=None, wall_ms=None, cost_usd=None
    )
    detail = _flow(running)
    _serve(monkeypatch, detail, calls=[])
    _serve_events(monkeypatch, [])
    console = board([detail])

    async def scenario(app, pilot):
        await _chain_tab(console, app, pilot)
        await pilot.press("enter")
        first = [line for line in _words(app) if "author" in line]
        detail["worker_sessions"] = [{**running, "status": "done", "exited_at": _iso(1)}]
        app.view.rows_changed([detail | {"updated_at": "2026-10-16T00:00:00+00:00"}], [{"seq": 9}])
        await console.until(
            pilot, lambda: any("done" in line for line in _words(app) if "author" in line)
        )
        return first

    assert console.run(scenario) == ["▸ author · attempt 1 · ● running · 5m 0s"]


def test_the_keys_dialog_lists_the_chain_tabs_keys_only_there(board, monkeypatch):
    """`?` lists ⏎ as `open` on the Chain tab, and not on the Overview."""
    detail = _done()
    _serve(monkeypatch, detail, calls=[])
    _serve_events(monkeypatch, [])
    console = board([detail])

    async def scenario(app, pilot):
        await _opened(console, app, pilot, ID)
        before = ("⏎", "open") in app.screen_keys()
        app.view.show_tab("chain")
        await pilot.pause()
        return before, ("⏎", "open") in app.screen_keys()

    assert console.run(scenario) == (False, True)


@pytest.mark.parametrize(
    ("item", "expect"),
    [
        ({}, None),
        ({"materialized_chain": None}, None),
        ({"materialized_chain": FROZEN}, "implement"),
        (
            {
                "materialized_chain": json.dumps(
                    {
                        "chain": {
                            "nodes": [
                                {
                                    "id": "v",
                                    "tasks": None,
                                    "steps": [{"tasks": [{"kind": "agent"}]}],
                                }
                            ]
                        }
                    }
                )
            },
            "v",
        ),
    ],
    ids=["no-field", "null", "skill-less-task", "in-a-step"],
)
def test_the_implementing_node_is_the_first_with_an_agent_task_of_no_skill(item, expect):
    assert chain.implementing_node(item) == expect


#: The look's colours, as the app hands them to the tab.
COLOUR = {
    "kraft-muted": "#8a8a99",
    "kraft-info": "#80bdfc",
    "background": "#20202b",
    "warning": "#deb866",
    "error": "#f07070",
    "surface": "#2e2e39",
    "kraft-accent": "#b0adfc",
}


@pytest.mark.parametrize(
    ("status", "fields", "mark", "style"),
    [
        ("running", {}, pulse.frame(3), "bold #80bdfc"),
        ("needs_you", {"pending_gate": "plan"}, "●", "bold #deb866"),
        ("escalated", {}, "●", "bold #deb866"),
        ("waiting", {}, "●", "bold"),
    ],
    ids=["running-spins-blue", "needs-you-amber", "escalated-amber", "waiting-plain"],
)
def test_the_node_the_item_stands_on_says_what_it_is_doing(status, fields, mark, style):
    """Blue and spinning while it runs, amber when it needs you, plain when it
    waits on nobody: never the accent, which is the cursor's alone."""
    item = _detail(_row(ID, status, current_node_id="plan", **fields))
    lines, _, _ = chain.chain_lines(item, [], (0, False, 0), 60, (NOW, 3), COLOUR)
    row = next(line for line in lines if line.plain.split()[-1] == "plan")
    assert (row.plain.split()[0], str(row.style)) == (mark, style)


@pytest.mark.parametrize(
    ("status", "width", "still", "task_breathes"),
    [
        ("running", 80, False, True),
        ("paused", 80, False, False),
        ("running", 25, False, True),
        ("running", 80, True, True),
    ],
    ids=["running", "paused", "narrow-pane-wraps-the-session-line", "cannot-fade-is-still"],
)
def test_a_running_mark_breathes_where_work_is_happening(status, width, still, task_breathes):
    """The plan task being worked on breathes while its item runs; a running
    session's mark breathes while it runs, on whichever line it wrapped to. A
    terminal that cannot fade draws both marks a steady blue."""
    tasks = [{"n": 1, "title": "Draw it", "state": "current"}]
    item = _flow(_running(), progress={"tasks": tasks}) | {"display_status": status}
    tick = pulse.BREATH // 2
    lines, _, _ = chain.chain_lines(
        item, [], (3, True, -1), width, (NOW, tick), COLOUR, still=still
    )

    def mark(word: str) -> list[str]:
        at = next(k for k, line in enumerate(lines) if word in line.plain)
        # Its own lines only: a narrow pane wraps a session line once.
        line = next(line for line in lines[at : at + 2] if "●" in line.plain)
        at = line.plain.index("●")
        return [str(s.style) for s in line.spans if (s.start, s.end) == (at, at + 1)]

    breath = (
        COLOUR["kraft-info"]
        if still
        else pulse.breathe(tick, COLOUR["kraft-info"], COLOUR["background"])
    )
    assert (mark("Draw it"), mark("attempt")) == ([breath] if task_breathes else [], [breath])
