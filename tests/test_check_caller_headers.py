"""`dev/check_caller_headers.py`: who is calling is read only through
`deps.caller`, so the worker-first rule holds at every door."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_SCRIPT = ROOT / "dev" / "check_caller_headers.py"


@pytest.fixture(scope="module")
def cc():
    spec = importlib.util.spec_from_file_location("_dev_check_caller_headers", _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize(
    ("file", "code", "found"),
    [
        ("api/routes/x.py", 'request.headers.get("x-kraft-client")', 1),
        ("api/routes/x.py", 'request.headers["X-Kraft-Agent"]', 1),
        ("api/routes/x.py", 'ws.headers.get("X-KRAFT-SESSION-ID")', 1),
        ("api/deps.py", 'request.headers.get("x-kraft-agent")', 0),
        ("worker/session_mcp.py", '(ctx.headers or {}).get("x-kraft-session-id")', 0),
        ("client/transport.py", 'headers = {"X-Kraft-Session-Id": sid}', 0),
        ("client/transport.py", 'headers["X-Kraft-Client"] = client', 0),
        ("api/routes/x.py", '"x-kraft-client" in request.headers', 1),
        ("api/routes/x.py", "request.headers.get(identity.HEADER)", 1),
        ("api/routes/x.py", 'request.headers.getlist("x-kraft-agent")', 1),
        ("client/transport.py", "headers[identity.HEADER] = agent", 0),
    ],
    ids=[
        "get",
        "subscript",
        "any-case",
        "deps-allowed",
        "session-mcp-allowed",
        "sending-is-not-reading",
        "setting-is-not-reading",
        "membership",
        "identity-header-constant",
        "getlist",
        "setting-the-agent-header-is-not-reading",
    ],
)
def test_a_direct_read_is_refused(cc, tmp_path, file, code, found):
    path = tmp_path / "kraft" / file
    path.parent.mkdir(parents=True)
    path.write_text(code + "\n")
    got = cc.violations(tmp_path / "kraft")
    assert len(got) == found
    if found:
        assert f"{file}:1:" in got[0]
        assert (code.split('"')[1] if '"' in code else "identity.HEADER") in got[0]


def test_the_tree_reads_the_caller_only_through_deps(cc):
    assert cc.violations(ROOT / "src" / "kraft") == []
