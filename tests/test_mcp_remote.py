"""Kraft's MCP server serving a Kraft on another machine (`kraft admin mcp --server`)."""

from __future__ import annotations

import asyncio

from kraft import client, mcp


def test_list_repos_answers_what_kraft_repo_list_reads(monkeypatch):
    async def repos():
        return [{"path": "/srv/app", "enabled": True}]

    monkeypatch.setattr(client, "repos", repos)
    result = asyncio.run(mcp.build().call_tool("list_repos", {}))
    assert "/srv/app" in result.content[0].text
