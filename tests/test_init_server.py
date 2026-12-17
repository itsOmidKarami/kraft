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


@pytest.mark.parametrize("repo_scope", [False, True], ids=["user-scope", "repo-scope"])
def test_init_with_server_registers_the_remote_form(tmp_path, repo_scope):
    if repo_scope:
        init.install(True, cwd=tmp_path, server="https://kraft.example")
        servers = json.loads((tmp_path / ".mcp.json").read_text())["mcpServers"]
        assert servers["kraft"]["args"] == ["admin", "mcp", "--server", BASE]
        return
    _registered({})
    run = Recorder()
    assert _user_scope(run, server="https://kraft.example") == 0
    assert REMOTE_ADD in run.calls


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


@pytest.mark.parametrize("repo_scope", [False, True], ids=["user-scope", "repo-scope"])
def test_init_with_server_and_channel_points_both_at_the_server(tmp_path, repo_scope):
    channel = ["agent", "channel", "--server", BASE]
    if repo_scope:
        init.install(True, cwd=tmp_path, server="https://kraft.example", channel=True)
        servers = json.loads((tmp_path / ".mcp.json").read_text())["mcpServers"]
        assert servers["kraft-channel"]["args"] == channel
        return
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
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit):
        cli.main(["admin", "init", "--repo", "--server", "https://kraft.example"])
    assert f"kraft admin mcp --server {BASE} --sign-in" in capsys.readouterr().out
