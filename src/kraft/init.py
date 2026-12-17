"""`kraft admin init`: set Kraft up in the agents installed here, or in one repo.

At user scope it finds the agent CLIs on PATH, shows what it will do in each
(`agent_setup`), asks, then installs Kraft's MCP server and plugins from this
home's copy (`plugin_home`). It drives each agent's own CLI wherever one was
measured, and edits only files no CLI writes: `~/.claude.json` and the like are
large shared agent state that an installer has no business rewriting. With
`--repo` it writes `.mcp.json` and the skills into the repo instead.

Nothing here touches `CLAUDE.md`, `AGENTS.md`, or any other ambient repo file
(§1.4 as amended in §8.1): every path written is one `kraft admin init` was asked for."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from importlib import metadata
from pathlib import Path

from kraft import agent_setup, client, plugin_home
from kraft.client import remote, transport


def skills_dir() -> Path:
    """The `kraft` plugin's skills, from the copy `plugin_home.source()` picks:
    a checkout's own `plugins/`, else what the wheel ships.

    One skill per moment you would reach for Kraft, rather than one skill listing
    every tool. The manifest in `_plugin_manifest` turns the written directory
    into a namespace, so these are invoked as `/kraft:handoff`, `/kraft:board`.
    """
    return plugin_home.source() / "kraft" / "skills"


def _plugin_manifest() -> dict:
    """`name` here is the slash-command prefix: these skills load as
    `/kraft:handoff` and friends because this file says `kraft`.

    A skills directory *without* this manifest still loads, but flat and
    unprefixed - the manifest is the whole difference between `/handoff` and
    `/kraft:handoff`.
    """
    try:
        version = metadata.version("kraft-sdlc")
    except metadata.PackageNotFoundError:
        # Running from a source tree that was never installed.
        version = "0.0.0"
    return {
        "$schema": "https://anthropic.com/claude-code/plugin.schema.json",
        "name": "kraft",
        "version": version,
        "description": (
            "Drive Kraft from an agent session: file work, read the board, act on gates."
        ),
        "skills": ["./"],
    }


def _write_plugin(root: Path) -> list[str]:
    """Write the plugin tree under `<root>/skills/kraft/`. Returns paths written.

    `~/.claude` and `<repo>/.claude` behave identically: a directory under either
    carrying a `.claude-plugin/` manifest auto-loads as `kraft@skills-dir`.
    """
    plugin_root = root / "skills" / "kraft"
    manifest = plugin_root / ".claude-plugin" / "plugin.json"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps(_plugin_manifest(), indent=2) + "\n")
    written = [str(manifest)]

    for source in sorted(skills_dir().glob("*/SKILL.md")):
        path = plugin_root / "skills" / source.parent.name / "SKILL.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source.read_text())
        written.append(str(path))

    # Earlier versions wrote one flat SKILL.md here. Left behind it lingers as a
    # second, unprefixed `/kraft` beside the namespaced ones.
    (plugin_root / "SKILL.md").unlink(missing_ok=True)
    return written


def _write_repo_mcp_json(cwd: Path, *, channel: bool = False) -> str:
    """Merge into any existing .mcp.json — other servers are not ours to drop."""
    path = cwd / ".mcp.json"
    try:
        config = json.loads(path.read_text())
    except (OSError, ValueError):
        config = {}
    servers = config.setdefault("mcpServers", {})
    servers["kraft"] = {"command": "kraft", "args": ["admin", "mcp"]}
    if channel:
        program, *args = agent_setup.CHANNEL_COMMAND
        # A re-run keeps the entry as it is: a person may have given it `env`.
        servers.setdefault(agent_setup.CHANNEL, {"command": program, "args": args})
    path.write_text(json.dumps(config, indent=2) + "\n")
    return str(path)


def install_repo(cwd: Path, *, channel: bool = False) -> list[str]:
    """`--repo`: the MCP server and the skills, written into this repo. Returns
    the paths written."""
    return [_write_repo_mcp_json(cwd, channel=channel), *_write_plugin(cwd / ".claude")]


def install(
    repo_scope: bool,
    cwd: Path | None = None,
    run: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    *,
    agents: tuple[str, ...] = (),
    plugins: tuple[str, ...] = plugin_home.PLUGINS,
    assume_yes: bool = False,
    which: Callable[[str], str | None] = shutil.which,
    ask: Callable[[str], str] = input,
    tty: bool | None = None,
    channel: bool = False,
    server: str | None = None,
) -> int:
    """Set Kraft up in the agents installed here, or in this repo with
    `repo_scope`. Shows what it will do and asks first. Returns the exit code.
    `server`: the URL of a Kraft on another machine, which becomes this
    machine's default for `kraft admin mcp` and `kraft agent channel`;
    `none` clears that default."""
    if repo_scope and server:
        # A repo's .mcp.json is usually committed, so it reaches Kraft's own
        # workers, and `kraft admin mcp --server` refuses a worker.
        raise SystemExit(
            "kraft admin init: --server sets this machine's default Kraft, not a repo's "
            ".mcp.json, which Kraft's own workers would start; drop --repo"
        )
    if repo_scope:
        for path in install_repo(Path(cwd or Path.cwd()), channel=channel):
            print(f"kraft: wrote {path}")
        return 0
    if os.environ.get("KRAFT_WORK_ITEM_ID"):
        raise SystemExit("kraft admin init: a worker does not set up agents on its machine")
    if server == "none":
        remote.set_default_server(None)
        print("kraft: agents here use this machine's Kraft again")
        return 0
    base = remote.normalize_url(server) if server else None
    if base and (local := _local_kraft()):
        # Its agents would follow the other Kraft and lose this one.
        raise SystemExit(
            f"kraft admin init: a Kraft answers here at {local}, so its agents keep using it; "
            "run --server on a machine with no Kraft of its own, or stop this one first. "
            "`kraft admin init --server none` clears a default set before"
        )
    chosen, claude_found = _choose(agents, which)
    if not claude_found:
        print(
            "kraft: Claude Code isn't installed here. Kraft refuses Claude Code tasks "
            "until Claude Code knows the `kraft` server."
        )
    plan = [(agent, agent_setup.actions(agent, plugins, run)) for agent in chosen]
    if channel and not any(agent.id == "claude" for agent in chosen):
        raise SystemExit("kraft admin init --channel: a channel is Claude Code's")
    for agent, acts in plan:
        if agent.id == "claude":
            if channel:
                acts.append(agent_setup.claude_channel(agent.program))
    if base:
        print(f"kraft admin init makes {base} this machine's Kraft, for every agent here")
    print(f"kraft admin init sets up {' and '.join(plugins)} in:")
    for agent, acts in plan:
        print(f"  {agent.id}  {agent.found}")
        for a in acts:
            print(f"    {_kind(a):<6} {a.describe}")
    if not assume_yes:
        if not (sys.stdin.isatty() if tty is None else tty):
            raise SystemExit("kraft admin init: no terminal to ask on; pass -y to set them up")
        if _answer(ask, "Go on? [Y/n] ") not in ("", "y", "yes"):
            return 1
    if base:
        remote.set_default_server(base)
    try:
        plugin_home.refresh()
    except (plugin_home.PluginHomeError, OSError) as exc:
        raise SystemExit(f"kraft admin init: could not write the plugin copy: {exc}") from exc
    failed, by_hand = False, []
    for agent, acts in plan:
        ok, declined = True, False
        for a in acts:
            if a.printed:
                by_hand.append(a)
            elif a.done or declined:
                continue
            elif a.cleanup and not ok:
                print(f"kraft: {agent.id}: kept the old setup, since a step above failed")
            elif a.ask and (
                assume_yes or _answer(ask, f"{agent.id}: {a.describe}? [y/N] ") not in ("y", "yes")
            ):
                print(f"kraft: {agent.id}: left as it is: {a.describe}")
                if a.gates:
                    print(f"kraft: {agent.id}: so the rest of its setup is left undone too")
                    declined = True
            else:
                ok = _run(agent, a, run) and ok
        failed = failed or not ok
    if by_hand:
        print("Do these yourself:")
        for a in by_hand:
            print(f"  {a.describe}")
    return 1 if failed else 0


def _local_kraft() -> str | None:
    """This machine's Kraft, if one answers: any answer counts, even a refusal
    or another `KRAFT_HOME`'s server, since its agents would lose it too."""
    try:
        asyncio.run(client.health())
    except transport.ClientError as exc:
        if exc.kind == transport.Failure.UNREACHABLE:
            return None
        return f"{client.base_url()} ({exc})"
    return client.base_url()


def _choose(agents: tuple[str, ...], which) -> tuple[list[agent_setup.Agent], bool]:
    """The agents to set up, and whether Claude Code is installed."""
    detected = {a.id: a for a in agent_setup.detect(which)}
    if agents:
        missing = [detected[i].program for i in agents if not detected[i].found]
        if missing:
            raise SystemExit(f"kraft admin init: not found on PATH: {', '.join(missing)}")
        chosen = [detected[i] for i in agents]
    else:
        chosen = [a for a in detected.values() if a.found]
    if not chosen:
        programs = ", ".join(agent_setup.AGENTS.values())
        raise SystemExit(f"kraft admin init: found no agent on PATH (looked for {programs})")
    return chosen, bool(detected["claude"].found)


def _kind(action: agent_setup.Action) -> str:
    if action.printed:
        return "print"
    if action.done:
        return "done"
    if action.ask:
        return "ask"
    return "clean" if action.cleanup else "run"


def _answer(ask, prompt: str) -> str:
    """The reply, lowered. Ctrl-D is a no; Ctrl-C stops the whole run."""
    try:
        return ask(prompt).strip().lower()
    except EOFError:
        print()
        return "n"
    except KeyboardInterrupt:
        print()
        raise SystemExit(130) from None


def _run(agent: agent_setup.Agent, action: agent_setup.Action, run) -> bool:
    print(f"kraft: {agent.id}: {action.describe}")
    for cmd in action.argv:
        try:
            result = run(
                list(cmd), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return _failed(action, " ".join(cmd), str(exc))
        if result.returncode != 0:
            return _failed(action, " ".join(cmd), (result.stderr or result.stdout or "").strip())
    if action.apply:
        try:
            action.apply()
        except (OSError, ValueError) as exc:
            return _failed(action, action.describe, str(exc))
    return True


def _failed(action: agent_setup.Action, what: str, output: str) -> bool:
    print(f"kraft: failed: {what}")
    if output:
        print(f"  {output}")
    if action.on_failure:
        print(f"  {action.on_failure}")
    return False
