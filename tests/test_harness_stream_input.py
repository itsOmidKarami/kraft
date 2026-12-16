"""`stream_input`: the capability that puts a launch's prompts on stdin (`build_argv`)."""

import pytest

from kraft import harness


def _argv(hid, **kw):
    return harness.build_argv(
        harness.load(None).valid[hid], prompt="do the thing", context="CTX", **kw
    )


@pytest.mark.parametrize(
    ("hid", "stdin_prompt"),
    [("claude", False), ("claude", True), ("codex", True)],
    ids=["one-shot", "driver", "no-capability"],
)
def test_stream_input_is_emitted_only_for_a_launch_that_runs_the_driver(hid, stdin_prompt):
    """A launch with no driver is unchanged by the capability; with one, the prompt moves to
    stdin: `-p` stays, its value goes, and the stream flags come. A harness that does not
    declare it is unchanged either way."""
    if hid == "codex":
        assert _argv(hid, stdin_prompt=True) == _argv(hid)
        return
    argv = _argv(hid, stdin_prompt=stdin_prompt)
    assert ("--input-format" in argv) is stdin_prompt
    assert ("--replay-user-messages" in argv) is stdin_prompt
    if stdin_prompt:
        assert argv[argv.index("--input-format") + 1] == "stream-json"
        assert argv[argv.index("-p") + 1].startswith("-")  # the flag is bare: no prompt after it
        assert "do the thing" not in argv
    else:
        assert argv[argv.index("-p") + 1] == "do the thing"
