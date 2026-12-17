"""`kraft admin init --server URL`: Kraft's MCP server, and its channel,
registered against a Kraft on another machine."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from support.agent_cli import Recorder

from kraft import cli, init

BASE = "https://kraft.example:443"
REMOTE_ADD = ["claude", "mcp", "add", "--scope", "user", "kraft", "--"]
REMOTE_ADD += ["kraft", "admin", "mcp", "--server", BASE]


def _user_scope(run: Recorder, **kw) -> int:
    """At user scope, Claude Code installed, every question answered yes."""
    which = {"claude": "/usr/bin/claude"}.get
    return init.install(False, run=run, which=which, ask=lambda _: "y", tty=True, **kw)


def _registered(servers: dict) -> None:
    (Path.home() / ".claude.json").write_text(json.dumps({"mcpServers": servers}))


def test_init_with_server_registers_the_remote_form():
    _registered({})
    run = Recorder()
    assert _user_scope(run, server="https://kraft.example") == 0
    assert REMOTE_ADD in run.calls


def test_init_refuses_server_in_a_repos_mcp_json(tmp_path):
    """A repo's `.mcp.json` is usually committed, so it reaches Kraft's own
    workers, which `kraft admin mcp --server` refuses."""
    with pytest.raises(SystemExit, match="--repo"):
        init.install(True, cwd=tmp_path, server="https://kraft.example")
    assert not (tmp_path / ".mcp.json").exists()


@pytest.mark.parametrize("already", [False, True], ids=["new-registration", "already-registered"])
def test_init_with_server_says_how_to_replace_an_older_registration(capsys, already):
    _registered({"kraft": {"command": "kraft", "args": ["admin", "mcp"]}} if already else {})
    run = Recorder()
    _user_scope(run, server="https://kraft.example")
    assert ("claude mcp remove --scope user kraft" in capsys.readouterr().out) is already
    assert (REMOTE_ADD in run.calls) is not already


def test_init_with_server_keeps_a_registration_that_already_names_it(capsys):
    _registered({"kraft": {"command": "kraft", "args": ["admin", "mcp", "--server", BASE]}})
    run = Recorder()
    assert _user_scope(run, server="https://kraft.example") == 0
    assert REMOTE_ADD not in run.calls
    assert "claude mcp remove" not in capsys.readouterr().out


def test_init_with_server_and_channel_points_both_at_the_server():
    channel = ["agent", "channel", "--server", BASE]
    _registered({})
    run = Recorder()
    assert _user_scope(run, server="https://kraft.example", channel=True) == 0
    assert [
        "claude",
        "mcp",
        "add",
        "--scope",
        "user",
        "kraft-channel",
        "--",
        "kraft",
        *channel,
    ] in (run.calls)


def test_init_with_server_and_no_session_says_how_to_sign_in(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("KRAFT_RUN_DIR", str(tmp_path / "run"))
    monkeypatch.setattr(init, "install", lambda *a, **kw: 0)
    with pytest.raises(SystemExit):
        cli.main(["admin", "init", "--server", "https://kraft.example"])
    assert f"kraft admin mcp --server {BASE} --sign-in" in capsys.readouterr().out


def test_a_local_channel_init_says_to_replace_a_channel_on_a_remote_kraft(capsys):
    remote_channel = {"command": "kraft", "args": ["agent", "channel", "--server", BASE]}
    _registered({"kraft-channel": remote_channel})
    run = Recorder()
    _user_scope(run, channel=True)
    assert "claude mcp remove --scope user kraft-channel" in capsys.readouterr().out
    assert not any("kraft-channel" in call for call in run.calls)
