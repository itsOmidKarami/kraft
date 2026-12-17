"""From another machine (`--server`), the client refuses what only this machine
has, before it sends anything, and says what to pass instead."""

from __future__ import annotations

import asyncio
import json
import re

import httpx
import pytest

from kraft import client
from kraft.client import transport
from kraft.client.context import REMOTE_ATTACHMENT, REMOTE_NO_ITEM, REMOTE_REPO_PATH


@pytest.fixture
def sent(monkeypatch):
    """Every request the client sends, answered 200 with an empty object."""
    calls = []

    async def send(method, path, **kwargs):
        calls.append((method, path, kwargs.get("json")))
        return httpx.Response(200, json={"path": "/srv/app", "id": "w1"})

    monkeypatch.setattr(transport, "_send", send)
    return calls


@pytest.mark.parametrize(
    ("call", "said"),
    [
        (
            lambda: client.create_work_item(
                "t", repo="/srv/app", attachments=[{"kind": "spec", "path": "s.md"}]
            ),
            REMOTE_ATTACHMENT,
        ),
        (lambda: client.set_attachments("s.md", None, None, "w1"), REMOTE_ATTACHMENT),
        (lambda: client.ensure_repo(None), REMOTE_REPO_PATH),
        (lambda: client.ensure_repo("app"), REMOTE_REPO_PATH),
        (lambda: client.get_work_item(None), REMOTE_NO_ITEM),
        (lambda: client.pause(None), REMOTE_NO_ITEM),
        (lambda: client.create_work_item("t", repo="app"), REMOTE_REPO_PATH),
        (lambda: client.request_role("rev", "questions", "why", repo="app"), REMOTE_REPO_PATH),
        (lambda: client.reindex("app"), REMOTE_REPO_PATH),
    ],
    ids=[
        "create-with-attachment",
        "set-attachments-path",
        "ensure-no-path",
        "ensure-relative",
        "read-no-item",
        "act-no-item",
        "create-relative-repo",
        "request-role-relative-repo",
        "reindex-relative-repo",
    ],
)
def test_a_remote_client_refuses_what_only_this_machine_has(remote_server, sent, call, said):
    with pytest.raises(client.ClientError, match=re.escape(said)):
        asyncio.run(call())
    assert sent == []


def test_a_remote_client_drops_an_attachment_without_this_machines_cwd(remote_server, sent):
    asyncio.run(client.set_attachments(None, None, ["plan"], "w1"))
    assert sent == [("PATCH", "/work-items/w1", {"attachments": {"plan": None}})]


@pytest.mark.parametrize("path", ["/srv/app", "~/app"], ids=["absolute", "servers-home"])
def test_a_remote_client_sends_a_repo_path_the_server_can_read(remote_server, sent, path):
    asyncio.run(client.ensure_repo(path))
    assert [(m, body.get("path")) for m, _, body in sent if m == "POST"][:1] == [("POST", path)]


def test_no_repo_names_list_repos_when_remote(remote_server):
    from kraft.client.actions import _no_repo_message

    assert "list_repos" in _no_repo_message()
    assert json.dumps(_no_repo_message())  # one plain sentence
