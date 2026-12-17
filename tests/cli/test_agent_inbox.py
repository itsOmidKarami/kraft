"""`kraft agent inbox [-f]`, `kraft agent ask` and `kraft agent decline`:
the watcher's lines, `--as` and `--server`, and following through drops."""

from __future__ import annotations

import asyncio

import pytest

from kraft import cli, client, role_asks
from kraft.cli import agent as agent_cli
from kraft.client import transport

UNTIL = "2026-12-16T14:05:00+00:00"
HHMM = role_asks._clock(UNTIL)
BOX = {
    "seq": 7,
    "asks": [
        {
            "ask_id": "ask_1",
            "kind": "gate_review",
            "work_item": "wi_42",
            "gate": "plan_approval",
            "answer_by": UNTIL,
            "taken": False,
            "handed_back": False,
        }
    ],
    "role_decisions": [{"request_id": "rr_1", "kind": "gate_review", "status": "approved"}],
}


@pytest.fixture
def agent_env(monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_CHILD_SESSION", "1")
    monkeypatch.delenv("KRAFT_AGENT", raising=False)


def test_inbox_prints_pointer_lines(monkeypatch, capsys, agent_env):
    async def inbox(wait_s=0):
        return BOX

    monkeypatch.setattr(client, "inbox", inbox)
    cli.main(["agent", "inbox", "--as", "reviewer/s1"])
    assert capsys.readouterr().out.splitlines() == [
        f"ask ask_1 gate plan_approval wi_42 until {HHMM}",
        "role rr_1 approved",
    ]


def _ev(type_, payload, wid="wi_42"):
    return {"seq": 9, "work_item_id": wid, "type": type_, "payload": payload}


@pytest.mark.parametrize(
    ("frame", "line"),
    [
        (
            _ev(
                "agent_role_ask_started",
                {"ask_id": "ask_1", "kind": "gate_review", "gate": "g", "answer_by": UNTIL},
            ),
            f"ask ask_1 gate g wi_42 until {HHMM}",
        ),
        (
            _ev("agent_role_ask_handed_to_person", {"ask_id": "ask_1", "reason": "deadline"}),
            "handed ask_1 wi_42 deadline",
        ),
        (
            _ev("agent_role_ask_closed", {"ask_id": "ask_1", "outcome": "approved"}),
            "closed ask_1 wi_42 approved",
        ),
        (
            _ev("agent_role_ask_closed", {"ask_id": "ask_1", "outcome": "person_decided"}),
            "withdrawn ask_1 wi_42 person_decided",
        ),
        (
            {
                "frame": "live",
                "type": "role_decided",
                "payload": {"request_id": "rr_1", "kind": "k", "status": "rejected", "note": "x"},
            },
            "role rr_1 rejected",
        ),
        (_ev("node_started", {"node_id": "plan", "title": "Secret title"}), None),
    ],
    ids=[
        "ask-started",
        "deadline-handed",
        "own-verdict-closed",
        "person-decided-withdrawn",
        "role-decided",
        "item-event-none",
    ],
)
def test_inbox_line(frame, line):
    assert role_asks.inbox_line(frame) == line


@pytest.mark.parametrize(
    "env", [{}, {"CLAUDE_CODE_CHILD_SESSION": "1"}], ids=["no-harness-refused", "harness-detected"]
)
def test_as_needs_a_harness(monkeypatch, env, capsys):
    monkeypatch.delenv("CLAUDE_CODE_CHILD_SESSION", raising=False)
    monkeypatch.delenv("KRAFT_AGENT", raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    seen = []

    async def inbox(wait_s=0):
        seen.append(__import__("os").environ.get("KRAFT_AGENT"))
        return {"seq": 0, "asks": [], "role_decisions": []}

    monkeypatch.setattr(client, "inbox", inbox)
    if env:
        cli.main(["agent", "inbox", "--as", "reviewer/s1"])
        assert seen == ["harness=claude-code; name=reviewer; session=s1"]
    else:
        with pytest.raises(SystemExit):
            cli.main(["agent", "inbox", "--as", "reviewer/s1"])
        assert "only an agent listens" in capsys.readouterr().err
        assert seen == []


def test_server_never_prompts(monkeypatch, tmp_path, capsys, agent_env):
    monkeypatch.setenv("KRAFT_RUN_DIR", str(tmp_path))
    monkeypatch.setattr("getpass.getpass", lambda *a, **k: pytest.fail("prompted"))
    with pytest.raises(SystemExit):
        cli.main(["agent", "inbox", "--as", "reviewer/s1", "--server", "https://k.example"])
    assert "kraft admin mcp --server https://k.example:443 --sign-in" in capsys.readouterr().err


class FakeClock:
    def __init__(self):
        self.at = 0.0

    def __call__(self):
        return self.at

    async def sleep(self, s):
        self.at += s


@pytest.mark.parametrize(
    ("script", "code"),
    # Each step is one connect's inbox read: up, refused (no server), or stop the test.
    [
        pytest.param(["up", "up", "stop"], None, id="reconnects-from-the-last-seq"),
        pytest.param(["up"] + ["refused"] * 20, 1, id="gives-up-after-two-minutes"),
    ],
)
def test_follow(monkeypatch, capsys, script, code):
    steps = iter(script)
    afters = []
    connects = []

    class Stop(Exception):
        pass

    async def inbox(wait_s=0):
        step = next(steps)
        if step == "refused":
            raise transport.ClientError("kraft: no server", kind=transport.Failure.UNREACHABLE)
        if step == "stop":
            raise Stop
        # The inbox's seq moves on while the watcher is away: a reconnect still
        # streams from the last seq it saw, or it would miss what came between.
        connects.append(step)
        return {"seq": 5 if len(connects) == 1 else 20, "asks": [], "role_decisions": []}

    async def stream(after):
        afters.append(after)
        yield _ev("agent_role_ask_closed", {"ask_id": f"ask_{after}", "outcome": "approved"}) | {
            "seq": after + 3
        }
        raise transport.ClientError("kraft: dropped", kind=transport.Failure.UNREACHABLE)

    monkeypatch.setattr(client, "inbox", inbox)
    monkeypatch.setattr(client, "stream_events", stream)
    clock = FakeClock()
    if code is None:
        with pytest.raises(Stop):
            asyncio.run(agent_cli.follow(clock=clock, sleep=clock.sleep))
        assert afters == [5, 8]
    else:
        assert asyncio.run(agent_cli.follow(clock=clock, sleep=clock.sleep)) == code
        assert "lost the Kraft server" in capsys.readouterr().err
        assert clock.at >= agent_cli.RECONNECT_GIVE_UP_S


@pytest.mark.parametrize(
    ("argv", "sent", "printed"),
    [
        (
            ["agent", "answer", "ask_x", "--answer", "hi", "--as", "reviewer/s1"],
            ("act", "/agents/asks/ask_x/answer", {"answer": "hi"}),
            "advised ask_x",
        ),
        (
            ["agent", "ask", "ask_x", "--as", "reviewer/s1"],
            ("get", "/agents/asks/ask_x"),
            "<f>which db?</f>",
        ),
    ],
    ids=["answer-posts-the-answer", "ask-reads-a-question"],
)
def test_a_question_ask_from_the_cli(monkeypatch, capsys, agent_env, argv, sent, printed):
    calls = []

    async def get(path, **params):
        calls.append(("get", path))
        return {
            "ask_id": "ask_x",
            "kind": "questions",
            "work_item": "wi_42",
            "node": "implementation",
            "answer_by": UNTIL,
            "decides": False,
            "instructions": "...",
            "reply": "answer_question with ask_id, or decline_ask",
            "fence": "f",
            "question": {"text": "<f>which db?</f>"},
        }

    async def act(path, body=None, **kw):
        calls.append(("act", path, body))
        return {"ask_id": "ask_x", "outcome": "advised"}

    monkeypatch.setattr(transport, "_get", get)
    monkeypatch.setattr(transport, "_act", act)
    cli.main(argv)
    assert calls == [sent]
    assert printed in capsys.readouterr().out
