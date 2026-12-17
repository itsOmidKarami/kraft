"""`support.interactive_cli.drive`: the pty driver the takeover e2e tests use."""

import sys
import time
from contextlib import nullcontext

import pytest
from support.interactive_cli import NeedsSetup, drive

ECHO = "import sys\nfor line in sys.stdin:\n    print('got ' + line.strip(), flush=True)\n"
# Redraws a spinner forever: the terminal never goes quiet. Exits on the second line it reads.
SPINNER = (
    "import sys, threading, time\n"
    "def spin():\n"
    "    while True:\n"
    "        print('.', end='', flush=True)\n"
    "        time.sleep(0.05)\n"
    "threading.Thread(target=spin, daemon=True).start()\n"
    "sys.stdin.readline()\n"
    "sys.stdin.readline()\n"
    "print('bye', flush=True)\n"
)


def test_drive_types_each_turn_and_returns_what_the_terminal_printed(tmp_path):
    out = drive(
        [sys.executable, "-c", ECHO],
        cwd=tmp_path,
        env={"PATH": ""},
        turns=["one", "two"],
        quit_keys="\x04",
        settle_s=0.4,
        timeout_s=30,
    )
    assert "got one" in out and "got two" in out


def test_drive_ends_a_turn_at_its_cap_when_the_screen_never_goes_quiet(tmp_path):
    began = time.monotonic()
    out = drive(
        [sys.executable, "-c", SPINNER],
        cwd=tmp_path,
        env={"PATH": ""},
        turns=["go"],
        quit_keys="q\n",
        settle_s=0.2,
        turn_cap_s=1.0,
        timeout_s=60,
    )
    assert "bye" in out  # the quit keys were sent
    assert time.monotonic() - began < 20  # not after the whole timeout_s


@pytest.mark.parametrize(
    ("screen", "answers"),
    [
        pytest.param("Do you trust the files in this folder? (y/n)", (), id="trust-this-folder"),
        pytest.param("You are not signed in. Please sign in to continue.", (), id="sign-in"),
        pytest.param(
            "Enter your API key to sign in. 1. local development",
            [(r"local development", "1")],
            id="answered-prompt-is-not-first-run",
        ),
    ],
)
def test_drive_fails_with_the_first_run_prompt_the_cli_showed(tmp_path, screen, answers):
    child = f"import time\nprint({screen!r}, flush=True)\ntime.sleep(30)\n"
    with pytest.raises(NeedsSetup) if not answers else nullcontext() as err:
        drive(
            [sys.executable, "-c", child],
            cwd=tmp_path,
            env={"PATH": ""},
            turns=["hi"],
            answers=answers,
            quit_keys="\x03",
            settle_s=0.4,
            timeout_s=30,
        )
    if not answers:
        assert screen in str(err.value)


def test_drive_answers_a_trust_question_with_the_given_keys(tmp_path):
    child = (
        "import sys\n"
        "print('Do you trust the contents of this project?', flush=True)\n"
        "sys.stdin.readline()\n"
        "print('READY', flush=True)\n"
        "for line in sys.stdin:\n"
        "    print('got ' + line.strip(), flush=True)\n"
    )
    out = drive(
        [sys.executable, "-c", child],
        cwd=tmp_path,
        env={"PATH": ""},
        turns=["hi"],
        quit_keys="\x04",
        trust_keys="\r",
        settle_s=0.4,
        timeout_s=30,
    )
    assert "READY" in out and "got hi" in out


def test_drive_answers_each_prompt_before_the_turns(tmp_path):
    child = (
        "import sys\n"
        "print('Loading development channels. 1. I am using this for local development"
        " 2. Exit', flush=True)\n"
        "if sys.stdin.readline().strip() == '1':\n"
        "    print('accepted', flush=True)\n"
        "for line in sys.stdin:\n"
        "    print('got ' + line.strip(), flush=True)\n"
    )
    out = drive(
        [sys.executable, "-c", child],
        cwd=tmp_path,
        env={"PATH": ""},
        turns=["hi"],
        answers=[(r"local development", "1\r")],
        quit_keys="\x04",
        settle_s=0.4,
        timeout_s=30,
    )
    assert "accepted" in out and "got hi" in out


def test_drive_holds_the_session_until_told(tmp_path):
    # Says `later` 2 s after its first line, unless a key (the quit) arrives first.
    child = (
        "import select, sys\n"
        "print('got ' + sys.stdin.readline().strip(), flush=True)\n"
        "if not select.select([sys.stdin], [], [], 2)[0]:\n"
        "    print('later', flush=True)\n"
        "    sys.stdin.readline()\n"
    )
    began = time.monotonic()
    out = drive(
        [sys.executable, "-c", child],
        cwd=tmp_path,
        env={"PATH": ""},
        turns=["one"],
        until=lambda screen: "later" in screen,
        hold_s=30,
        quit_keys="\x04",
        settle_s=0.2,
        timeout_s=60,
    )
    assert "later" in out
    assert time.monotonic() - began < 20
