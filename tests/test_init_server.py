"""`kraft admin init --server URL`: a Kraft on another machine made this
machine's default, which the plugin's MCP server and the channel follow."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from support.agent_cli import Recorder

from kraft import cli, init
from kraft.client import remote

BASE = "https://kraft.example:443"
CHANNEL_ADD = ["claude", "mcp", "add", "--scope", "user", "kraft-channel", "--"]


def _user_scope(run: Recorder, **kw) -> int:
    """At user scope, Claude Code installed, every question answered yes."""
    which = {"claude": "/usr/bin/claude"}.get
    return init.install(False, run=run, which=which, ask=lambda _: "y", tty=True, **kw)


def _registered(servers: dict) -> None:
    (Path.home() / ".claude.json").write_text(json.dumps({"mcpServers": servers}))


@pytest.mark.parametrize(
    ("answer", "stored"), [("y", BASE), ("n", None)], ids=["accepted", "declined"]
)
def test_init_with_server_makes_it_the_default_and_registers_no_second_kraft(answer, stored):
    _registered({})
    run = Recorder()
    which = {"claude": "/usr/bin/claude"}.get
    init.install(
        False, run=run, which=which, ask=lambda _: answer, tty=True, server="https://kraft.example"
    )
    assert remote.default_server() == stored
    assert not any("mcp" in call and "add" in call for call in run.calls)


def test_init_with_server_is_refused_where_a_kraft_answers(app):
    run = Recorder()
    with pytest.raises(SystemExit, match="a Kraft answers here at .*--server none"):
        _user_scope(run, server="https://kraft.example")
    assert remote.default_server() is None and run.calls == []


def test_init_with_server_none_clears_the_default(capsys):
    remote.set_default_server(BASE)
    run = Recorder()
    assert _user_scope(run, server="none") == 0
    assert remote.default_server() is None and run.calls == []
    assert "this machine's Kraft again" in capsys.readouterr().out


def test_init_refuses_server_in_a_repos_mcp_json(tmp_path):
    """A repo's `.mcp.json` is usually committed, so it reaches Kraft's own
    workers, which `kraft admin mcp --server` refuses."""
    with pytest.raises(SystemExit, match="--repo"):
        init.install(True, cwd=tmp_path, server="https://kraft.example")
    assert not (tmp_path / ".mcp.json").exists()


def test_init_with_server_and_channel_registers_the_plain_channel():
    _registered({})
    run = Recorder()
    assert _user_scope(run, server="https://kraft.example", channel=True) == 0
    assert [*CHANNEL_ADD, "kraft", "agent", "channel"] in run.calls


def test_init_with_server_and_no_session_says_how_to_sign_in(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("KRAFT_RUN_DIR", str(tmp_path / "run"))
    monkeypatch.setattr(init, "install", lambda *a, **kw: 0)
    with pytest.raises(SystemExit):
        cli.main(["admin", "init", "--server", "https://kraft.example"])
    assert f"kraft admin mcp --server {BASE} --sign-in" in capsys.readouterr().out


def test_a_channel_init_says_to_replace_a_channel_registered_with_server(capsys):
    remote_channel = {"command": "kraft", "args": ["agent", "channel", "--server", BASE]}
    _registered({"kraft-channel": remote_channel})
    run = Recorder()
    _user_scope(run, channel=True)
    assert "claude mcp remove --scope user kraft-channel" in capsys.readouterr().out
    assert not any("kraft-channel" in call for call in run.calls)
