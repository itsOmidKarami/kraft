"""`kraft admin init --server URL`: a Kraft on another machine made this
machine's default, which the plugin's MCP server and the channel follow."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from support.agent_cli import Recorder

from kraft import cli, client, init
from kraft.client import remote, transport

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


@pytest.mark.parametrize(
    ("answering", "refused"),
    [("healthy", True), ("unauthorized", True), ("unreachable", False)],
    ids=["a-kraft-answers", "a-kraft-refuses-the-call", "nothing-answers"],
)
def test_init_with_server_is_refused_where_a_kraft_answers(
    request, monkeypatch, answering, refused
):
    """Any answer is a Kraft whose agents would lose it, a 401 or another
    `KRAFT_HOME`'s server included; only no answer at all lets it go on."""
    if answering == "healthy":
        request.getfixturevalue("app")
    elif answering == "unauthorized":

        async def health():
            raise transport.ClientError("unauthorized", kind=transport.Failure.UNAUTHORIZED)

        monkeypatch.setattr(client, "health", health)
    _registered({})
    run = Recorder()
    if refused:
        with pytest.raises(SystemExit, match="a Kraft answers here at .*--server none"):
            _user_scope(run, server="https://kraft.example")
        assert remote.default_server() is None and run.calls == []
    else:
        assert _user_scope(run, server="https://kraft.example") == 0
        assert remote.default_server() == BASE


@pytest.mark.parametrize("worker", [False, True], ids=["by-a-person", "by-a-worker"])
def test_init_with_server_none_clears_the_default(monkeypatch, capsys, worker):
    """A worker shares the instance's run directory: it must not clear the person's default."""
    remote.set_default_server(BASE)
    if worker:
        monkeypatch.setenv("KRAFT_WORK_ITEM_ID", "w1")
    run = Recorder()
    if worker:
        with pytest.raises(SystemExit, match="a worker"):
            _user_scope(run, server="none")
    else:
        assert _user_scope(run, server="none") == 0
        assert "this machine's Kraft again" in capsys.readouterr().out
    assert remote.default_server() == (BASE if worker else None) and run.calls == []


@pytest.mark.parametrize("server", ["https://kraft.example", "none"], ids=["url", "none"])
def test_init_refuses_server_in_a_repos_mcp_json(tmp_path, server):
    """A repo's `.mcp.json` is usually committed, so it reaches Kraft's own
    workers, which `kraft admin mcp --server` refuses; and `--repo --server
    none` must not clear the machine's default behind the person's back."""
    remote.set_default_server(BASE)
    with pytest.raises(SystemExit, match="--repo"):
        init.install(True, cwd=tmp_path, server=server)
    assert not (tmp_path / ".mcp.json").exists()
    assert remote.default_server() == BASE


def test_init_with_server_and_channel_registers_the_plain_channel():
    _registered({})
    run = Recorder()
    assert _user_scope(run, server="https://kraft.example", channel=True) == 0
    assert [*CHANNEL_ADD, "kraft", "agent", "channel"] in run.calls


@pytest.mark.parametrize("code", [0, 1], ids=["set-up", "declined"])
def test_init_with_server_and_no_session_says_how_to_sign_in(tmp_path, monkeypatch, capsys, code):
    monkeypatch.setenv("KRAFT_RUN_DIR", str(tmp_path / "run"))
    monkeypatch.setattr(init, "install", lambda *a, **kw: code)
    with pytest.raises(SystemExit):
        cli.main(["admin", "init", "--server", "https://kraft.example"])
    said = f"kraft admin mcp --server {BASE} --sign-in" in capsys.readouterr().out
    assert said is (code == 0)


def test_a_channel_init_says_to_replace_a_channel_registered_with_server(capsys):
    remote_channel = {"command": "kraft", "args": ["agent", "channel", "--server", BASE]}
    _registered({"kraft-channel": remote_channel})
    run = Recorder()
    _user_scope(run, channel=True)
    assert "claude mcp remove --scope user kraft-channel" in capsys.readouterr().out
    assert not any("kraft-channel" in call for call in run.calls)
