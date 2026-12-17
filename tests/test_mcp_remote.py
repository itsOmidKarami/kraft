"""Kraft's MCP server serving a Kraft on another machine (`kraft admin mcp --server`)."""

from __future__ import annotations

import asyncio

import httpx
import pytest
from mcp.server.mcpserver.exceptions import ToolError
from support.sign_in import mock_http

from kraft import auth, client, mcp
from kraft.client import remote, transport


def test_list_repos_answers_what_kraft_repo_list_reads(monkeypatch):
    async def repos():
        return [{"path": "/srv/app", "enabled": True}]

    monkeypatch.setattr(client, "repos", repos)
    result = asyncio.run(mcp.build().call_tool("list_repos", {}))
    assert "/srv/app" in result.content[0].text


BASE = "https://kraft.example:443"


def _signed_in(monkeypatch, tmp_path, token="tok-1") -> remote.SessionStore:
    monkeypatch.setenv("KRAFT_RUN_DIR", str(tmp_path))
    store = remote.SessionStore(remote.mcp_sessions_path())
    store.put(BASE, token)
    monkeypatch.setattr(mcp, "_remote", BASE)
    monkeypatch.setattr(transport, "_target", None)
    return store


def _list_repos():
    return asyncio.run(mcp.build(remote=True).call_tool("list_repos", {}))


def test_a_remote_call_sends_the_stored_cookie_and_never_reads_the_token(tmp_path, monkeypatch):
    _signed_in(monkeypatch, tmp_path)
    auth.ensure_mcp_token(tmp_path)

    def no_token(*a, **kw):
        raise AssertionError("read the MCP token")

    monkeypatch.setattr(auth, "read_mcp_token", no_token)
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(request.headers)
        return httpx.Response(200, json={"repos": []})

    mock_http(monkeypatch, handler)
    _list_repos()
    assert (seen["cookie"], "authorization" in seen) == ("kraft_session=tok-1", False)


def test_a_remote_call_does_not_follow_a_redirect(tmp_path, monkeypatch):
    _signed_in(monkeypatch, tmp_path)
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(302, headers={"location": "https://elsewhere.example/api/repos"})

    mock_http(monkeypatch, handler)
    with pytest.raises(ToolError):
        _list_repos()
    assert seen == ["https://kraft.example/api/repos"]


def test_each_call_reads_the_stored_session_again(tmp_path, monkeypatch):
    store = _signed_in(monkeypatch, tmp_path)
    cookies = []

    def handler(request: httpx.Request) -> httpx.Response:
        cookies.append(request.headers["cookie"])
        return httpx.Response(200, json={"repos": []})

    mock_http(monkeypatch, handler)
    _list_repos()
    store.put(BASE, "tok-2")
    _list_repos()
    assert cookies == ["kraft_session=tok-1", "kraft_session=tok-2"]


@pytest.mark.parametrize(
    "signed_in_meanwhile", [False, True], ids=["same-token-deleted", "re-signed-in-meanwhile-kept"]
)
def test_an_ended_session_is_said_and_forgotten_only_if_unchanged(
    tmp_path, monkeypatch, signed_in_meanwhile
):
    store = _signed_in(monkeypatch, tmp_path)

    def handler(request: httpx.Request) -> httpx.Response:
        if signed_in_meanwhile:
            store.put(BASE, "tok-2")
        return httpx.Response(401, json={"detail": "authentication required"})

    mock_http(monkeypatch, handler)
    with pytest.raises(ToolError) as caught:
        _list_repos()
    assert str(caught.value).endswith(
        f"kraft: the session for {BASE} has ended; sign in again "
        f"with `kraft admin mcp --server {BASE} --sign-in`"
    )
    assert store.get(BASE) == ("tok-2" if signed_in_meanwhile else None)


def test_a_call_with_no_stored_session_names_the_sign_in_command(tmp_path, monkeypatch):
    store = _signed_in(monkeypatch, tmp_path)
    store.forget(BASE, "tok-1")
    sent = []
    mock_http(monkeypatch, lambda request: sent.append(request) or httpx.Response(200, json={}))
    with pytest.raises(ToolError, match="--sign-in"):
        _list_repos()
    assert sent == []


def test_a_remote_server_leaves_out_permission_request():
    local = {t.name for t in asyncio.run(mcp.build().list_tools())}
    assert {t.name for t in asyncio.run(mcp.build(remote=True).list_tools())} == local - {
        "permission_request"
    }
