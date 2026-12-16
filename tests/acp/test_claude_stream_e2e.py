"""Claude Code's stream-json input against the real CLI (`claude -p --input-format stream-json`).

What Kraft's driver (`kraft.acp.claude_driver`) is built on, and what it is not yet built on.

MEASURED on claude 2.1.328 with `--model haiku` (the facts the driver's module docstring lists):
the stdin envelope, the uuid echo (`isReplay`), `system/init` after the message and on every turn,
the lines around a `result`, and exit 0 on stdin EOF. The tests below assert them.

NOT YET MEASURED, and asserted here so the first real run decides them: whether `total_cost_usd`
and `modelUsage` are cumulative across turns (`Driver.session_line` builds spend netting on it:
agent chat part 3b must not ship until this passes), what `--resume` restores, and whether it
replays old messages (`isReplay` lines that uuid policing would kill). Two behaviours are only
recorded, never asserted, because nothing ships on them: a `control_request` interrupt and SIGINT
mid-turn. What they did is in the failure message of the last assertion of each, and printed
with `-s`.

The agent runs in an isolated HOME with only `ANTHROPIC_API_KEY`, never a logged-in session, and
`--setting-sources ""` and `--strict-mcp-config`: no user settings, hooks or MCP servers. Without
`ANTHROPIC_API_KEY` the tests skip. They spend a few cents. Run by hand:
`KRAFT_E2E=1 ANTHROPIC_API_KEY=... just test tests/acp/test_claude_stream_e2e.py`.
"""

from __future__ import annotations

import json
import os
import select
import shutil
import signal
import subprocess
import time
from pathlib import Path

import pytest
from support.claude_stream import DriverRig, lines

from kraft import harness
from kraft.acp.claude_driver import is_trailer
from kraft.usage import net_of_earlier

pytestmark = pytest.mark.e2e("claude")

MODEL = "haiku"


@pytest.fixture(name="agent_home")
def fixture_agent_home(tmp_path):
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        pytest.skip("export ANTHROPIC_API_KEY: the test never uses a logged-in session")
    home = tmp_path / "home"
    home.mkdir()
    return home, key


def claude_argv(agent_home, *, resume: str | None = None, stdin_prompt: bool = True) -> list[str]:
    """The shipped `claude.yaml`'s argv for a driver launch, run with nothing of the operator's:
    `env -i`, an empty HOME, the one key."""
    home, key = agent_home
    claude = shutil.which("claude")
    if claude is None:
        pytest.skip("claude is not installed")
    h = harness.load(None).valid["claude"]
    argv = harness.build_argv(
        h,
        command=claude,
        prompt="",
        context="",
        resume=resume,
        options={"model": MODEL},
        stdin_prompt=stdin_prompt,
    )
    # The permission tool is Kraft's MCP server's, which `--strict-mcp-config` leaves out.
    at = argv.index("--permission-prompt-tool")
    del argv[at : at + 2]
    argv += ["--setting-sources", "", "--strict-mcp-config"]
    path = os.environ.get("PATH", "")
    return ["/usr/bin/env", "-i", f"PATH={path}", f"HOME={home}", f"ANTHROPIC_API_KEY={key}", *argv]


class Raw:
    """The CLI spoken to directly, without Kraft's driver: what the protocol does."""

    def __init__(self, argv: list[str], cwd: Path) -> None:
        self.proc = subprocess.Popen(
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=cwd,
            start_new_session=True,
        )
        self.seen: list[dict] = []
        self._buf = b""

    def send(self, obj: dict) -> None:
        assert self.proc.stdin
        self.proc.stdin.write(json.dumps(obj).encode() + b"\n")
        self.proc.stdin.flush()

    def user(self, text: str, uuid: str) -> None:
        content = [{"type": "text", "text": text}]
        self.send({"type": "user", "message": {"role": "user", "content": content}, "uuid": uuid})

    def until(self, want, timeout: float = 120.0) -> list[dict]:
        """Lines read so far, once one satisfies `want`."""
        assert self.proc.stdout
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if any(want(x) for x in self.seen):
                return self.seen
            if not select.select([self.proc.stdout], [], [], 0.2)[0]:
                continue
            chunk = os.read(self.proc.stdout.fileno(), 65536)
            if not chunk:
                break
            *done, self._buf = (self._buf + chunk).split(b"\n")
            self.seen += [json.loads(x) for x in done if x.startswith(b"{")]
        raise TimeoutError(f"the CLI never wrote the line: {self.seen[-5:]}")

    def results(self) -> list[dict]:
        return [x for x in self.seen if x.get("type") == "result"]

    def finish(self) -> int:
        assert self.proc.stdin
        self.proc.stdin.close()
        return self.proc.wait(60)

    def kill(self) -> None:
        if self.proc.poll() is None:
            os.killpg(self.proc.pid, signal.SIGKILL)
        self.proc.wait()


def total(result: dict, field: str) -> float:
    """`modelUsage`'s running figure for `field`, summed over models."""
    return sum(m.get(field, 0) for m in result["modelUsage"].values())


def test_the_stream_protocol_is_what_the_driver_assumes(tmp_path, agent_home):
    raw = Raw(claude_argv(agent_home), tmp_path)
    try:
        raw.user("Reply with the single word: one", "u-1")
        raw.until(lambda x: x.get("type") == "result")
        raw.user("Reply with the single word: two", "u-2")
        raw.until(lambda x: x.get("type") == "result" and len(raw.results()) == 2)
        seen = raw.seen
        first, second = raw.results()
        # The uuid echo, once per turn, from the message we sent.
        echoes = [x for x in seen if x.get("type") == "user" and x.get("isReplay")]
        assert [x.get("uuid") for x in echoes] == ["u-1", "u-2"]
        # `system/init` after the message, before its echo, every turn, one session throughout.
        inits = [i for i, x in enumerate(seen) if x.get("subtype") == "init"]
        replays = [i for i, x in enumerate(seen) if x.get("isReplay")]
        assert len(inits) == 2 and all(i < r for i, r in zip(inits, replays, strict=True))
        assert len({seen[i]["session_id"] for i in inits} | {first["session_id"]}) == 1
        # What may follow a result, and nothing that asks the driver anything.
        assert not any(x.get("type") in ("control_request", "control_response") for x in seen)
        between = seen[seen.index(first) + 1 : inits[1]]  # after the first result, before turn 2
        assert all(is_trailer(x) for x in between), [x for x in between if not is_trailer(x)]
        # CUMULATIVE TOTALS (the assumption `Driver.session_line` documents): the second
        # `result` carries the first's spend and its own, while `usage` is the turn's alone.
        out1, out2 = first["usage"]["output_tokens"], second["usage"]["output_tokens"]
        figures = (total(first, "outputTokens"), total(second, "outputTokens"))
        assert first["total_cost_usd"] <= second["total_cost_usd"], (first, second)
        assert figures[0] >= out1 and figures[1] >= out1 + out2, (figures, out1, out2)
        assert figures[1] > figures[0]
        # Stdin EOF ends the agent cleanly, and the session can be resumed.
        assert raw.finish() == 0
    finally:
        raw.kill()


def test_what_is_recorded_for_the_follow_up_is_recorded(tmp_path, agent_home):
    """Nothing here ships: an interrupt, SIGINT mid-turn, and what `--resume` restores. The
    assertions are the loosest that still say the CLI did something definite."""
    seen: dict = {}
    raw = Raw(claude_argv(agent_home), tmp_path)
    try:
        raw.user("Reply with the single word: one", "u-1")
        raw.until(lambda x: x.get("type") == "result")
        session = raw.results()[0]["session_id"]
        before = raw.results()[0]["total_cost_usd"]
        # The `control_request` interrupt, mid-turn.
        raw.user("Count from 1 to 300, one number per line, slowly.", "u-2")
        raw.until(lambda x: x.get("type") == "assistant")
        raw.send(
            {"type": "control_request", "request_id": "r-1", "request": {"subtype": "interrupt"}}
        )
        raw.until(lambda x: x.get("type") == "result" and len(raw.results()) == 2, 60)
        seen["interrupt"] = [
            x
            for x in raw.seen
            if x.get("type") == "control_response" or x.get("subtype") == "interrupt"
        ]
        seen["after_interrupt_result"] = {
            k: raw.results()[1].get(k) for k in ("subtype", "is_error", "total_cost_usd")
        }
        raw.user("Reply with the single word: three", "u-3")
        raw.until(lambda x: x.get("type") == "result" and len(raw.results()) == 3, 120)
        seen["session_continues"] = True
        assert raw.finish() == 0
    finally:
        raw.kill()
    # SIGINT mid-turn: does a `result` come, and does the process exit?
    raw = Raw(claude_argv(agent_home, resume=session), tmp_path)
    try:
        raw.user("Count from 1 to 300, one number per line, slowly.", "v-1")
        raw.until(lambda x: x.get("type") == "assistant")
        os.kill(raw.proc.pid, signal.SIGINT)
        try:
            raw.until(lambda x: x.get("type") == "result", 20)
            seen["sigint_result"] = True
        except TimeoutError:
            seen["sigint_result"] = False
        try:
            seen["sigint_exit"] = raw.proc.wait(10)
        except subprocess.TimeoutExpired:
            seen["sigint_exit"] = "still running"
    finally:
        raw.kill()
    # `--resume` after a clean exit: the same session, the running total restored, and whether
    # the old messages are replayed (uuid policing would kill an agent that did it).
    raw = Raw(claude_argv(agent_home, resume=session), tmp_path)
    try:
        raw.user("Reply with the single word: four", "w-1")
        raw.until(lambda x: x.get("type") == "result")
        (resumed,) = raw.results()
        seen["resume_session"] = resumed["session_id"]
        seen["resume_total_before_after"] = [before, resumed["total_cost_usd"]]
        seen["resume_replays"] = [
            x.get("uuid") for x in raw.seen if x.get("type") == "user" and x.get("isReplay")
        ]
        raw.finish()
    finally:
        raw.kill()
    print("RECORDED", json.dumps(seen, default=str))
    assert resumed["session_id"] == session, seen
    assert resumed["total_cost_usd"] >= before, seen  # the restored running total
    assert seen["resume_replays"] == ["w-1"], seen  # nothing of the old messages replayed


def test_the_driver_over_the_real_cli_logs_each_turn_and_nets_the_spend(tmp_path, agent_home):
    with DriverRig(tmp_path, argv=claude_argv(agent_home), cancel_wait_s=1.5, grace_s=20.0) as rig:
        logs = []
        for n, word in enumerate(("one", "two"), 1):
            logs.append(rig.message(f"Reply with the single word: {word}"))
            rig.wait("turn_end", count=n, timeout=180)
        rig.ends.send({"t": "close"})
        frames = rig.drain()
        assert rig.proc.wait(60) == 143  # a close, never a violation (77)
    assert {"t": "gone", "why": "close"} in frames
    results = []
    for n, log in enumerate(logs, 1):
        objs = lines(log)
        assert sum(o.get("subtype") == "init" for o in objs) == 1, n
        assert objs[0]["subtype"] == "init" and [o["type"] for o in objs].count("result") == 1
        assert not any(o.get("isReplay") for o in objs)
        results.append(next(o for o in objs if o["type"] == "result"))
    assert results[0]["session_id"] == results[1]["session_id"]
    from kraft.usage import from_envelope

    own, failed = net_of_earlier(
        from_envelope(results[1]), logs[1], logs[0], results[0]["session_id"]
    )
    assert not failed and own.cost_usd is not None and own.cost_usd >= 0
    assert own.cost_usd <= results[1]["total_cost_usd"]
