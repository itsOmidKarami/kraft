"""`kraft agent ... --server URL` and `kraft agent channel --server URL`: a Kraft
on another machine, through the MCP server's own stored session."""

from __future__ import annotations

import pytest

from kraft import channel, cli, client
from kraft.cli import agent as agent_cli
from kraft.client import remote, transport

BASE = "https://kraft.example:443"


@pytest.fixture
def mcp_store(tmp_path, monkeypatch):
    """The MCP store holding tok-1 for kraft.example, in an agent's shell."""
    monkeypatch.setenv("KRAFT_RUN_DIR", str(tmp_path))
    monkeypatch.setenv("CLAUDE_CODE_CHILD_SESSION", "1")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s1")
    monkeypatch.delenv("KRAFT_AGENT", raising=False)
    monkeypatch.delenv("KRAFT_SESSION_ID", raising=False)
    monkeypatch.setattr(transport, "_target", None)
    store = remote.SessionStore(remote.mcp_sessions_path())
    store.put(BASE, "tok-1")
    return store


class Stop(Exception):
    pass


@pytest.mark.parametrize("verb", ["inbox", "channel"], ids=["watcher", "channel"])
def test_it_follows_the_remote_stream_with_the_stored_session(mcp_store, monkeypatch, verb):
    seen = []

    async def inbox(wait_s=0):
        return {"seq": 0, "asks": [], "role_decisions": []}

    async def stream(after):
        seen.append(transport.target())
        raise Stop
        yield  # pragma: no cover - an async generator

    monkeypatch.setattr(client, "inbox", inbox)
    monkeypatch.setattr(client, "stream_events", stream)
    with pytest.raises(Stop):
        if verb == "inbox":
            import asyncio

            asyncio.run(agent_cli.follow(server="https://kraft.example"))
        else:
            import anyio

            async def nothing(*_):
                pass

            async def cursor():
                return 0

            anyio.run(
                lambda: channel.follow(
                    nothing,
                    stream=stream,
                    cursor=cursor,
                    server="https://kraft.example",
                    sleep=_raise,
                )
            )
    assert seen[:1] == [remote.Target(BASE, "tok-1")]


async def _raise(_delay):
    raise Stop


def test_the_watcher_says_an_ended_session_forgets_it_and_exits(mcp_store, monkeypatch, capsys):
    async def inbox(wait_s=0):
        raise client.status_error(401, "authentication required")

    monkeypatch.setattr(client, "inbox", inbox)
    with pytest.raises(SystemExit) as caught:
        cli.main(["agent", "inbox", "-f", "--as", "rev/s1", "--server", "https://kraft.example"])
    assert caught.value.code == 1
    err = capsys.readouterr().err
    assert f"has ended; sign in again with `kraft admin mcp --server {BASE} --sign-in`" in err
    assert mcp_store.get(BASE) is None


def test_the_channel_says_an_ended_session_and_stops_following(mcp_store, capsys):
    import anyio

    async def stream(after):
        raise client.status_error(401, "authentication required")
        yield  # pragma: no cover - an async generator

    async def cursor():
        return 0

    async def nothing(*_):
        pass

    anyio.run(
        lambda: channel.follow(
            nothing, stream=stream, cursor=cursor, server="https://kraft.example", sleep=_raise
        )
    )
    assert "has ended; sign in again" in capsys.readouterr().err
    assert mcp_store.get(BASE) is None


@pytest.mark.parametrize("verb", ["inbox", "ask", "decline", "answer"])
def test_with_no_stored_mcp_session_a_verb_names_the_sign_in_command(
    mcp_store, monkeypatch, capsys, verb
):
    mcp_store.forget(BASE, "tok-1")
    remote.SessionStore(remote.sessions_path()).put(BASE, "console-tok")  # not read
    args = {
        "inbox": [],
        "ask": ["ask_x"],
        "decline": ["ask_x"],
        "answer": ["ask_x", "--answer", "a"],
    }
    with pytest.raises(SystemExit):
        cli.main(
            ["agent", verb, *args[verb], "--as", "rev/s1", "--server", "https://kraft.example"]
        )
    assert f"`kraft admin mcp --server {BASE} --sign-in`" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("default", "worker", "args", "serves"),
    [
        pytest.param(
            None,
            False,
            ["--server", "https://kraft.example"],
            "https://kraft.example",
            id="takes-server",
        ),
        pytest.param(None, False, [], None, id="no-default-follows-the-local-kraft"),
        pytest.param(BASE, False, [], BASE, id="follows-the-default-init-stored"),
        pytest.param(BASE, True, [], None, id="a-worker-ignores-the-default"),
    ],
)
def test_the_channel_follows_server_or_the_default(
    tmp_path, monkeypatch, default, worker, args, serves
):
    monkeypatch.setenv("KRAFT_RUN_DIR", str(tmp_path))
    monkeypatch.delenv("KRAFT_SESSION_ID", raising=False)
    if worker:
        monkeypatch.setenv("KRAFT_WORK_ITEM_ID", "w1")
    remote.set_default_server(default)
    served = []
    monkeypatch.setattr(channel, "serve_stdio", lambda server=None: served.append(server))
    cli.main(["agent", "channel", *args])
    assert served == [serves]
