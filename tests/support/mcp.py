"""Helpers shared by the MCP server's tests."""

from __future__ import annotations

_SAMPLE = {"string": "x", "integer": 1, "number": 1.0, "boolean": False, "object": {}, "array": []}


def _required_args(tool) -> dict:
    args = {}
    for name in tool.input_schema.get("required", []):
        prop = tool.input_schema["properties"][name]
        types = [prop["type"]] if "type" in prop else [a["type"] for a in prop["anyOf"]]
        args[name] = _SAMPLE[next(t for t in types if t != "null")]
    return args
