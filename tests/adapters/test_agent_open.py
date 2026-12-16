"""`run_agent_task` for an agent kept open (`open_agent`): the driver's command and first prompt."""

import json

import pytest


@pytest.mark.parametrize(
    ("harness", "runner", "keeps_open"),
    [("claude", None, True), ("claude", "m1", False), ("codex", None, False)],
    ids=["claude-local", "claude-on-a-machine", "no-stream-input"],
)
def test_an_open_launch_runs_the_driver_only_where_the_harness_streams_its_input(
    run, tmp_path, harness, runner, keeps_open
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
    )
    assert ("driver_spec" in seen) is keeps_open
    if not keeps_open:
        assert "open_agent" not in seen and "driver" not in seen
        assert "--input-format" not in seen["cmd"]
        assert any(a.startswith("do the thing") for a in seen["cmd"])  # the prompt is in argv
        return
    assert seen["driver"] is True and seen["cmd"][-2:] == ["--spec", str(seen["driver_spec"])]
    assert "do the thing" in seen["open_agent"].prompt  # filled, with the resumed-files note
    assert "cli-7" not in seen["open_agent"].prompt and seen["open_agent"].harness == "claude"
    launched = json.loads(seen["driver_spec"].read_text())
    argv = launched["agent_argv"]
    assert launched["protocol"] == "claude-stream-json" and launched["open"] is True
    assert argv[argv.index("--resume") + 1] == "cli-7"
    assert "--input-format" in argv and argv[argv.index("-p") + 1].startswith("--")  # no prompt
