"""The MCP door names the client's harness (`mcp._learns_the_harness`), so
every API call the server makes carries `X-Kraft-Agent`."""

from __future__ import annotations

import asyncio
import os

import pytest
from mcp import Client
from mcp.types import Implementation

from kraft import identity, mcp


@pytest.fixture
def listed(monkeypatch):
    async def list_work_items(status=None):
        return []

    monkeypatch.setattr(mcp.client, "list_work_items", list_work_items)


async def _call_as(name: str, mode: str) -> None:
    client_info = Implementation(name=name, version="1")
    async with Client(mcp.build(), client_info=client_info, mode=mode) as session:
        await session.call_tool("list_work_items", {})


@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"], ids=["2025-initialize", "2026-meta"])
@pytest.mark.parametrize(
    ("name", "want"),
    [("claude-code", "harness=claude-code"), ("x; session=evil", "harness=x-session-evil")],
    ids=["claude-code", "hostile-name"],
)
def test_a_tool_call_names_the_clients_harness(listed, mode, name, want):
    asyncio.run(_call_as(name, mode))
    assert os.environ["KRAFT_AGENT"] == want
    assert identity.parse(os.environ["KRAFT_AGENT"]).harness == want.removeprefix("harness=")


def test_a_kraft_agent_already_set_is_kept(listed, monkeypatch):
    monkeypatch.setenv("KRAFT_AGENT", "harness=codex; name=rev-1")
    asyncio.run(_call_as("claude-code", "legacy"))
    assert os.environ["KRAFT_AGENT"] == "harness=codex; name=rev-1"


def test_no_tool_schema_offers_the_context():
    """The context is the SDK's to inject, never an argument an agent sees; and
    the string annotations still resolve, so the status filter keeps its enum."""
    listed_tools = asyncio.run(mcp.build().list_tools())
    for tool in listed_tools:
        assert "kraft_ctx" not in tool.input_schema.get("properties", {}), tool.name
    status = next(t for t in listed_tools if t.name == "list_work_items").input_schema[
        "properties"
    ]["status"]
    assert "enum" in status["anyOf"][0]


def test_a_call_with_no_request_names_no_harness(listed):
    asyncio.run(mcp.build().call_tool("list_work_items", {}))
    assert "KRAFT_AGENT" not in os.environ
