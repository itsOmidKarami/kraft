"""`run_agent_task` for an agent kept open (`open_agent`): the driver's command and first prompt."""

import dataclasses
import json

import pytest

from kraft import harness as _harness


def _context_in_the_prompt():
    """The shipped harnesses, with Claude's context folded into the prompt instead."""
    hs = _harness.load(None)
    claude = hs.valid["claude"]
    context = dataclasses.replace(claude.capabilities["context"], channel="prompt", argv=())
    folded = dataclasses.replace(claude, capabilities={**claude.capabilities, "context": context})
    return _harness.HarnessSet(valid={**hs.valid, "claude": folded}, invalid=hs.invalid)


@pytest.mark.parametrize(
    ("harness", "runner", "keeps_open", "harnesses"),
    [
        ("claude", None, True, None),
        ("claude", "m1", False, None),
        ("codex", None, False, None),
        ("claude", None, False, _context_in_the_prompt),
    ],
    ids=["claude-local", "claude-on-a-machine", "no-stream-input", "context-in-the-prompt"],
)
def test_an_open_launch_runs_the_driver_only_where_the_harness_streams_its_input(
    run, tmp_path, harness, runner, keeps_open, harnesses
):
    """The launch's first prompt is the driver's first message, final only here; any other
    launch ignores `open_agent` and is the one-shot launch it always was."""
    from kraft.paths import RunDirs
    from kraft.supervisor import OpenSpec

    spec = OpenSpec(thread=1, job_ref="w1/s1", policy_hash="h", harness=harness, prompt="")
    seen = run(
        harness=harness,
        runner=runner,
        open_agent=spec,
        run_dirs=RunDirs(base=tmp_path / "run"),
        resume_session_id="cli-7",
        harnesses=harnesses() if harnesses else None,
    )
    assert ("driver_spec" in seen) is keeps_open
    if not keeps_open:
        assert "open_agent" not in seen and "driver" not in seen
        assert "--input-format" not in seen["cmd"]
        # the prompt is in argv: after the context only where the harness folds it into the prompt
        match = (
            (lambda a: "do the thing" in a)
            if harnesses
            else (lambda a: a.startswith("do the thing"))
        )
        assert any(match(a) for a in seen["cmd"])
        return
    assert seen["driver"] is True and seen["cmd"][-2:] == ["--spec", str(seen["driver_spec"])]
    assert "do the thing" in seen["open_agent"].prompt  # filled, with the resumed-files note
    assert "cli-7" not in seen["open_agent"].prompt and seen["open_agent"].harness == "claude"
    launched = json.loads(seen["driver_spec"].read_text())
    argv = launched["agent_argv"]
    assert launched["protocol"] == "claude-stream-json" and launched["open"] is True
    assert argv[argv.index("--resume") + 1] == "cli-7"
    assert "--input-format" in argv and argv[argv.index("-p") + 1].startswith("--")  # no prompt


_ERR = json.dumps({"type": "result", "is_error": True})
_OK = json.dumps({"type": "result", "is_error": False})
_TRAILER = json.dumps({"type": "system", "subtype": "ui_status"})


@pytest.mark.parametrize(
    ("log", "reader", "status"),
    [
        ([_ERR, _TRAILER, "not json"], "claude-stream-json", "failed"),
        ([_ERR, _OK, _TRAILER], "claude-stream-json", "done"),
        ([_TRAILER], "claude-stream-json", "done"),
        ([json.dumps({"is_error": True})], "claude-stream-json", "failed"),  # no `result`: the last
        ([_ERR, _TRAILER], "amp-stream-json", "done"),  # another reader's envelope is its last line
        ([_ERR, '{"type":"rate_limit_event"}'], "claude-stream-json", "failed"),
    ],
    ids=[
        "error-then-trailers",
        "the-last-result",
        "no-result",
        "no-result-but-an-error",
        "other",
        "a-one-shot-error-then-a-rate-limit-line",
    ],
)
def test_the_envelope_is_the_last_result_line_not_a_trailer_after_it(tmp_path, log, reader, status):
    from kraft.adapters import agent

    path = tmp_path / "s.log"
    path.write_text("\n".join(log) + "\n")
    assert agent._envelope_is_error("done", path, 0, reader) == status
