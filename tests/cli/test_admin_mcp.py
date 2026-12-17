"""`kraft admin mcp --server URL [--sign-in]`: serve a stored session, store one, or refuse."""

from __future__ import annotations

import pytest

from kraft import cli, mcp
from kraft.cli import admin
from kraft.client import remote, transport
from kraft.console import signin

BASE = "https://kraft.example:443"


@pytest.fixture
def served(monkeypatch, tmp_path):
    """What `serve_stdio` served: `(remote, target)` per run. Never a real server."""
    monkeypatch.setenv("KRAFT_RUN_DIR", str(tmp_path))
    monkeypatch.delenv("KRAFT_SESSION_ID", raising=False)
    monkeypatch.delenv("KRAFT_WORK_ITEM_ID", raising=False)
    monkeypatch.setattr(transport, "_target", None)
    monkeypatch.setattr(mcp, "_remote", None)
    runs = []
    target = transport.target

    class Stub:
        def __init__(self, is_remote):
            self.is_remote = is_remote

        def run(self, transport="stdio"):
            runs.append((self.is_remote, target()))

    monkeypatch.setattr(mcp, "build", lambda *, remote=False: Stub(remote))
    return runs


def _main(*args):
    with pytest.raises(SystemExit) as caught:
        cli.main(["admin", "mcp", *args])
    return caught.value.code


@pytest.mark.parametrize(
    "var", ["KRAFT_SESSION_ID", "KRAFT_WORK_ITEM_ID"], ids=["session-id", "work-item-id"]
)
def test_a_worker_is_refused_a_remote_mcp_server(served, monkeypatch, capsys, var):
    monkeypatch.setenv(var, "w1")
    remote.SessionStore(remote.mcp_sessions_path()).put(BASE, "tok-1")
    assert _main("--server", "https://kraft.example") == 1
    assert capsys.readouterr().err == f"kraft: {admin.WORKER_REFUSAL}\n"
    assert served == []


def test_with_no_stored_session_it_refuses_with_the_sign_in_command(served, capsys):
    remote.SessionStore(remote.sessions_path()).put(BASE, "console-tok")  # the console's: not read
    assert _main("--server", "https://kraft.example") == 1
    assert capsys.readouterr().err == (
        f"kraft: no session for {BASE}: sign in once in a terminal with "
        f"`kraft admin mcp --server {BASE} --sign-in`\n"
    )
    assert served == []


@pytest.mark.parametrize(
    "url",
    ["https://kraft.example", "HTTPS://Kraft.Example:443/"],
    ids=["as-signed-in", "other-spelling"],
)
def test_it_serves_the_stored_session_whatever_the_urls_spelling(served, url):
    remote.SessionStore(remote.mcp_sessions_path()).put(BASE, "tok-1")
    cli.main(["admin", "mcp", "--server", url])
    assert served == [(True, remote.Target(BASE, "tok-1"))]


OTHER = "https://other.example:443"


@pytest.mark.parametrize(
    ("default", "worker", "args", "serves"),
    [
        pytest.param(None, None, [], None, id="no-default-serves-the-local-kraft"),
        pytest.param(BASE, None, [], BASE, id="the-default-init-stored"),
        pytest.param(BASE, None, ["--server", OTHER], OTHER, id="an-explicit-server-wins"),
        pytest.param(BASE, "KRAFT_SESSION_ID", [], None, id="a-worker-session-ignores-it"),
        pytest.param(BASE, "KRAFT_WORK_ITEM_ID", [], None, id="a-worker-item-ignores-it"),
    ],
)
def test_bare_mcp_serves_the_default_kraft_except_in_a_worker(
    served, monkeypatch, default, worker, args, serves
):
    """A worker's permission tool is bare `kraft admin mcp`: it must stay on
    the Kraft that started it, whatever `kraft admin init --server` stored."""
    store = remote.SessionStore(remote.mcp_sessions_path())
    store.put(BASE, "tok-1")
    store.put(OTHER, "tok-2")
    remote.set_default_server(default)
    if worker:
        monkeypatch.setenv(worker, "w1")
    cli.main(["admin", "mcp", *args])
    tokens = {BASE: "tok-1", OTHER: "tok-2"}
    assert served == [(True, remote.Target(serves, tokens[serves])) if serves else (False, None)]


def _connect_records(monkeypatch):
    calls = []

    def connect(url, **kw):
        calls.append(kw)
        return remote.Target(remote.normalize_url(url), "fresh")

    monkeypatch.setattr(signin, "connect", connect)
    return calls


def test_sign_in_needs_a_terminal(served, monkeypatch, capsys):
    monkeypatch.setattr(admin.sys.stdin, "isatty", lambda: False)
    calls = _connect_records(monkeypatch)
    assert _main("--server", "https://kraft.example", "--sign-in") == 1
    assert capsys.readouterr().err == f"kraft: {admin.NEEDS_TERMINAL}\n"
    assert calls == [] and served == []


def test_sign_in_needs_a_server(served, capsys):
    assert _main("--sign-in") == 1
    assert capsys.readouterr().err == f"kraft: {admin.NEEDS_SERVER}\n"


def test_sign_in_asks_for_an_mcp_session_in_its_own_store(served, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(admin.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(remote.socket, "gethostname", lambda: "laptop")
    calls = _connect_records(monkeypatch)
    cli.main(["admin", "mcp", "--server", "https://kraft.example", "--sign-in"])
    (kw,) = calls
    assert (kw["label"], kw["kind"], kw["fresh"]) == ("Kraft MCP on laptop", "mcp", True)
    assert kw["store"].path == tmp_path / "mcp-sessions.json" and served == []
    assert "Kraft MCP on laptop" in capsys.readouterr().out
