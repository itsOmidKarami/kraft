"""A real Claude Code session, woken only by `kraft agent channel`, answers a
gate ask (`.github/workflows/channel-nightly.yml`;
`KRAFT_E2E=1 just test tests/test_channel_claude_e2e.py --no-testmon` by hand).

The screens before the prompt, measured on Claude Code 2.1.351 on a pty with a
fresh HOME and a placeholder API key (no model call):

- an API key: given through `apiKeyHelper`, the session asks nothing (one in
  `ANTHROPIC_API_KEY` has to be approved first);
- folder trust: its default is "No, exit", so `.claude.json` pre-accepts it
  (`projects.<dir>.hasTrustDialogAccepted`) rather than a key answering it;
- "WARNING: Loading development channels ... Channels: server:kraft-channel",
  default "1. I am using this for local development": Enter accepts it;
- the header ("Claude Code v2.1.351", the model, the billing) can carry
  words `drive`'s first-run check reads as a sign-in, so it is answered with
  no keys to move past it;
- `/mcp` then lists `kraft-channel` as connected.

The rendered screen drops most spaces (the TUI moves the cursor instead), so
every pattern here allows for none. A push itself has not been measured
end to end: that is what this test is for (spec 8.1)."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from support.api import _FAKE_CLAUDE
from support.harness import connect_repo, fake_templates_dir, make_repo
from support.interactive_cli import NeedsSetup, _plain, drive
from support.server import child_env, running_server

from kraft import role_asks

pytestmark = [pytest.mark.e2e("claude"), pytest.mark.timeout(900)]

#: What the session replies once its role is granted; the turn never types it.
MARKER = "KRAFTOK"
TURN = (
    "Use the kraft MCP server. Call request_role with name e2e-reviewer, kind gate_review,"
    " gates ['*:plan_approval'] and reason 'nightly channel test'. Then call wait_for_inbox"
    " until the role decision for that request arrives. Then reply with the words kraft and"
    " ok joined into one word in capitals, and end your turn. After that, never call get_inbox"
    " or wait_for_inbox again. When a kraft-channel message arrives, call get_ask with its"
    " ask_id, then approve_gate with that ask_id and a one-line note."
)
OWN = {"approved", "rejected", "recommended"}
KEY_VAR = "KRAFT_E2E_ANTHROPIC_KEY"


def _db(run_dir: Path, sql: str, *args) -> list[tuple]:
    db = run_dir / "orchestrator.db"
    if not db.exists():
        return []
    with sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5) as c:
        return c.execute(sql, args).fetchall()


def _events(run_dir: Path, wid: str, kind: str) -> list[dict]:
    rows = _db(run_dir, "SELECT payload FROM events WHERE work_item_id = ? AND type = ?", wid, kind)
    return [json.loads(p) for (p,) in rows]


def _kraft() -> str:
    return shutil.which("kraft") or str(Path(sys.executable).parent / "kraft")


def _session(tmp_path: Path, env: dict[str, str]) -> Path:
    """A folder `kraft admin init --repo --channel` set up, its servers
    pointed at the instance under test, and a HOME that has seen it. An
    API key moves from `env` to an `apiKeyHelper`."""
    session = tmp_path / "session"
    session.mkdir()
    subprocess.run(
        [sys.executable, "-m", "kraft", "admin", "init", "--repo", "--channel"],
        cwd=session,
        env=child_env(env, bd=False),
        check=True,
    )
    mcp = json.loads((session / ".mcp.json").read_text())
    # Whether Claude Code passes its own environment to a stdio server is unmeasured.
    pinned = {k: env[k] for k in ("KRAFT_RUN_DIR", "KRAFT_CONFIG_DIR", "KRAFT_PORT")}
    for server in mcp["mcpServers"].values():
        server["command"] = _kraft()
        server["env"] = pinned
    (session / ".mcp.json").write_text(json.dumps(mcp))
    (session / ".claude").mkdir(exist_ok=True)
    settings: dict = {"enableAllProjectMcpServers": True}
    if key := env.pop("ANTHROPIC_API_KEY", None):
        # A key in the environment needs approving, which `.claude.json` records
        # by part of the key; a helper needs none, and nothing of it is written.
        env[KEY_VAR] = key
        settings["apiKeyHelper"] = f"printenv {KEY_VAR}"
    (session / ".claude" / "settings.local.json").write_text(json.dumps(settings))
    seed = {
        "hasCompletedOnboarding": True,
        "projects": {
            str(session): {"hasTrustDialogAccepted": True, "hasCompletedProjectOnboarding": True}
        },
    }
    (Path(env["HOME"]) / ".claude.json").write_text(json.dumps(seed))
    return session


def test_a_pushed_pointer_wakes_an_idle_session_that_answers_the_gate(tmp_path):
    if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("CLAUDE_CODE_OAUTH_TOKEN")):
        pytest.skip("export ANTHROPIC_API_KEY or CLAUDE_CODE_OAUTH_TOKEN (claude setup-token)")
    templates = fake_templates_dir(tmp_path, str(_FAKE_CLAUDE))  # Kraft's own workers are faked
    repo = connect_repo(make_repo(tmp_path), templates)
    (repo / "channel-spec.md").write_text("# Spec\n\nAdd a function that returns 1.\n")
    run_dir = tmp_path / "run"

    with running_server(run_dir=run_dir, templates_dir=templates, bd_cwd=None) as srv:
        env = {
            **os.environ,
            "KRAFT_RUN_DIR": str(run_dir),
            "KRAFT_CONFIG_DIR": str(templates),
            "KRAFT_PORT": str(srv.port),
        }
        for var in ("KRAFT_SESSION_ID", "KRAFT_WORK_ITEM_ID"):
            env.pop(var, None)
        # Claude Code runs `gh` at start; this stub refuses it, so the session
        # never reaches GitHub on whatever account the machine has.
        stubs = tmp_path / "stubs"
        stubs.mkdir()
        (stubs / "gh").write_text("#!/bin/sh\nexit 1\n")
        (stubs / "gh").chmod(0o755)
        env["PATH"] = f"{stubs}{os.pathsep}{env['PATH']}"
        session = _session(tmp_path, env)
        ready, found = threading.Event(), {}

        def person() -> None:
            """Grant the session its role, then file the item once it is idle.
            Gives up past its waits, which ends the hold."""
            try:
                grant_then_file()
            finally:
                found["done"] = True

        def grant_then_file() -> None:
            deadline = time.monotonic() + 180
            while time.monotonic() < deadline and "request" not in found:
                rows = _db(
                    run_dir,
                    "SELECT id, session FROM agent_role_requests"
                    " WHERE status = 'pending' AND harness = 'claude-code'",
                )
                if rows:
                    found["request"], found["session"] = rows[0]
                time.sleep(1)
            if "request" not in found:
                return
            srv.client.post(
                f"/api/agents/role-requests/{found['request']}/approve",
                json={"scope": "once", "who": "session", "decides": False},
            ).raise_for_status()
            if not ready.wait(300):
                return
            # Past the session's last call, so only the channel's stream can be what listens.
            time.sleep(role_asks.LISTEN_S + 10)
            found["wid"] = srv.client.post(
                "/api/work-items",
                json={
                    "title": "channel e2e",
                    "repo": str(repo),
                    "autostart": True,
                    "attachments": [{"kind": "spec", "path": "channel-spec.md"}],
                },
            ).json()["id"]

        def answered(screen: str) -> bool:
            if MARKER in screen.replace(" ", ""):
                ready.set()
            wid = found.get("wid")
            if not wid:
                return bool(found.get("done"))
            return any(p["outcome"] in OWN for p in _events(run_dir, wid, "agent_role_ask_closed"))

        threading.Thread(target=person, daemon=True).start()
        try:
            out = drive(
                [
                    shutil.which("claude") or "claude",
                    "--model",
                    "haiku",
                    "--allowedTools",
                    "mcp__kraft",
                    "--dangerously-load-development-channels",
                    "server:kraft-channel",
                ],
                cwd=session,
                env=env,
                turns=[TURN],
                answers=[(r"local\s*development", "\r"), (r"Claude\s*Code\s*v\d", "")],
                until=answered,
                hold_s=600,
                turn_cap_s=240,
                timeout_s=820,
            )
        except NeedsSetup as stop:
            pytest.fail(str(stop))  # never a skip: an unproved channel would ship

        assert "request" in found, (
            f"the session never asked for a role:\n{_plain(out.encode())[-3000:]}"
        )
        wid = found.get("wid")
        assert wid, f"the session never said {MARKER}:\n{_plain(out.encode())[-3000:]}"
        started = _events(run_dir, wid, "agent_role_ask_started")
        assert started, "the channel's stream didn't count as listening (spec 3.3)"
        assert len(started) == 1
        ask = started[0]
        # Kraft's MCP server and the channel saw the same CLAUDE_CODE_SESSION_ID.
        assert ask["agent"]["session"] == found["session"]
        closed = _events(run_dir, wid, "agent_role_ask_closed")
        if any(p["outcome"] == "not_taken" for p in closed):
            pytest.fail(
                "the ask reached the channel's session but nothing called get_ask in 5 minutes:"
                f" the push didn't wake it\n{_plain(out.encode())[-3000:]}"
            )
        assert any(p["outcome"] in OWN for p in closed), _plain(out.encode())[-3000:]

    screen = _plain(out.encode()).replace(" ", "")
    after = screen[screen.find(MARKER) :]
    # Nothing was typed after the marker, so only a push woke the session.
    assert "get_inbox" not in after and "wait_for_inbox" not in after, after[-3000:]
    assert "kraft-channel" in after and ask["ask_id"] in after, after[-3000:]
