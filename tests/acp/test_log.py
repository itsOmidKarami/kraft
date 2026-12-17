import json

import pytest

from kraft.acp import log


def test_records_keeps_only_this_formats_lines(tmp_path):
    lines = [
        log.event("starting", agent=["a"]),
        "plain text a CLI printed",
        json.dumps({"type": "result"}),
        log.message("from_agent", {"jsonrpc": "2.0", "id": 1, "result": {}}),
        log.stray("help text"),
    ]
    got = list(log.records(lines))
    assert [(r["dir"], r.get("event")) for r in got] == [
        ("client", "starting"),
        ("from_agent", None),
        ("stray", None),
    ]


def test_a_replayed_message_is_marked():
    rec = next(log.records([log.message("from_agent", {"jsonrpc": "2.0"}, replay=True)]))
    assert rec["replay"] is True


@pytest.mark.parametrize(
    ("method", "kept"),
    [
        ("_auth/status_update", False),
        ("auth/status_update", False),
        ("session/update", True),
    ],
    ids=["codex-auth-status", "auth-status", "another-notification"],
)
def test_an_auth_status_notification_is_logged_without_the_account(method, kept):
    params = {"account": {"email": "someone@example.com"}}
    msg = {"jsonrpc": "2.0", "method": method, "params": params}
    rec = next(log.records([log.message("from_agent", msg)]))
    assert rec["msg"]["method"] == method
    assert (rec["msg"]["params"] == params) is kept


def test_config_error_names_the_first_one(tmp_path):
    path = tmp_path / "log"
    path.write_text(
        log.event("starting") + "\n" + log.event("config_error", message="bad model") + "\n"
    )
    assert log.config_error(path) == "bad model"
    assert log.config_error(tmp_path / "missing") is None


def test_policy_violation_names_the_first_one(tmp_path):
    path = tmp_path / "log"
    path.write_text(
        "".join(
            x + "\n"
            for x in (
                log.event("starting"),
                log.event("policy_violation", message="Bash ran"),
                log.event("policy_violation", message="later"),
            )
        )
    )
    assert log.policy_violation(path) == "Bash ran"
    assert log.policy_violation(tmp_path / "missing") is None


@pytest.mark.parametrize(
    ("lines", "cause"),
    [
        (
            [
                log.event("starting"),
                log.event("config_error", message="refused"),
                log.event("policy_violation", message="Bash ran"),
            ],
            "refused",
        ),
        (
            [log.event("starting"), log.event("policy_violation", message="Bash ran")],
            "tool policy violated: Bash ran",
        ),
        (
            [
                log.event("starting"),
                log.event("rejection_limit", message=log.REJECTION_PREFIX + "Bash (deny_tools) 2"),
            ],
            "the agent ended its turn after Kraft rejected Bash (deny_tools) 2",
        ),
        ([log.event("starting"), log.event("stop", stop_reason="end_turn")], ""),
        (
            # the idle kill lands after the turn's end: it ended the agent, not that turn
            [
                log.event("starting"),
                log.event("turn_end", turn=1, stop="end_turn"),
                log.event("policy_violation", message="the agent wrote output"),
            ],
            "",
        ),
        (
            # a later turn that shares the file: its own violation follows its `prompting`
            [
                log.event("turn_end", turn=1, stop="end_turn"),
                log.event("prompting"),
                log.event("policy_violation", message="Bash ran"),
            ],
            "tool policy violated: Bash ran",
        ),
        (["plain text", '{"type": "system"}'], None),
    ],
    ids=[
        "config-error-beats-violation",
        "violation-is-prefixed",
        "rejection-limit-has-its-own-prefix",
        "acp-log-with-no-cause",
        "an-idle-violation-is-not-the-finished-turns",
        "a-later-turns-violation-still-counts",
        "not-an-acp-log-is-none",
    ],
)
def test_cause_of_an_acp_log(lines, cause):
    assert log.cause("".join(x + "\n" for x in lines)) == cause


@pytest.mark.parametrize(
    ("lines", "settled"),
    [
        ([log.event("prompting"), log.event("policy_violation", message="x")], "config_error"),
        (
            [
                log.event("prompting"),
                log.event("turn_end", turn=1, stop="end_turn"),
                log.event("policy_violation", message="x"),
            ],
            "done",
        ),
    ],
    ids=["a-violation-in-the-turn", "an-idle-violation-after-the-turn-ended"],
)
def test_a_finished_turns_status_does_not_change_when_the_agent_is_killed_idle(
    tmp_path, lines, settled
):
    path = tmp_path / "log"
    path.write_text("".join(x + "\n" for x in lines))

    assert log.settled_status("done", path) == settled
