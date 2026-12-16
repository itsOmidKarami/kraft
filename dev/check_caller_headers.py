"""Fail if code under `src/kraft` reads a caller header directly.

Who is calling (`X-Kraft-Session-Id`, `X-Kraft-Client`, `X-Kraft-Agent`) is
read in one place, `api.deps.caller`, so the rule that a worker's session
outranks every other header holds at every door. A read is a `.get("...")`
or a `[...]` with one of those headers as a string constant, in any case;
sending one (a dict literal, or `headers["..."] = v`) is not a read.

    uv run python dev/check_caller_headers.py

Exits 1 on any finding.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

HEADERS = ("x-kraft-session-id", "x-kraft-client", "x-kraft-agent")

#: Paths relative to `src/kraft`, and why each may read the headers itself.
ALLOWED = {
    "api/deps.py": "the reader itself",
    "worker/session_mcp.py": (
        "the egress proxy's MCP endpoint: an MCP Context, not an API request, "
        "on machines without kraft.api"
    ),
}


def _header(node: ast.AST) -> str | None:
    if (
        isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and node.value.lower() in HEADERS
    ):
        return node.value
    return None


def violations(src: Path) -> list[str]:
    found = []
    for path in sorted(src.rglob("*.py")):
        rel = path.relative_to(src).as_posix()
        if rel in ALLOWED:
            continue
        for node in ast.walk(ast.parse(path.read_text(), str(path))):
            header = None
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr == "get" and node.args:
                    header = _header(node.args[0])
            elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load):
                header = _header(node.slice)
            if header:
                found.append(
                    f"{path}:{node.lineno}: reads {header} directly; use deps.caller(request)"
                )
    return found


def main() -> int:
    found = violations(Path(__file__).resolve().parents[1] / "src" / "kraft")
    for line in found:
        print(line)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
