"""`stream_input`: the capability that puts a launch's prompts on stdin (`build_argv`)."""

import pytest

from kraft import harness


def _argv(hid, **kw):
    return harness.build_argv(
        harness.load(None).valid[hid], prompt="do the thing", context="CTX", **kw
    )


@pytest.mark.parametrize("hid", ["claude", "codex"])
def test_a_launch_with_no_driver_is_unchanged_by_the_capability(hid):
    assert "--input-format" not in _argv(hid)
    assert "--replay-user-messages" not in _argv(hid)
    assert _argv(hid, stdin_prompt=False) == _argv(hid)


def test_a_harness_without_the_capability_is_unchanged_with_a_driver():
    assert _argv("codex", stdin_prompt=True) == _argv("codex")


def test_with_a_driver_the_claude_prompt_moves_to_stdin():
    """`-p` stays, its value goes, and the stream flags come."""
    argv = _argv("claude", stdin_prompt=True)
    assert argv[argv.index("--input-format") + 1] == "stream-json"
    assert "--replay-user-messages" in argv
    assert argv[argv.index("-p") + 1].startswith("-")  # the flag is bare: no prompt after it
    assert "do the thing" not in argv
    assert _argv("claude")[_argv("claude").index("-p") + 1] == "do the thing"
