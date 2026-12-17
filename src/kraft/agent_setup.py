"""What `kraft admin init` does in each agent, read from that agent's own files.

Every agent gets Kraft's MCP server and the `kraft` and `kraft-lite` plugins
from this home's copy (`plugin_home.home()`). `actions` only reads: it returns
the steps, and `init` shows them, asks, then runs them. A step that was never
measured against the agent's real CLI is printed for the person instead of run.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from kraft import plugin_home
from kraft.plugin_home import MARKETPLACE

AGENTS: dict[str, str] = {
    "claude": "claude",
    "codex": "codex",
    "gemini": "gemini",
    "opencode": "opencode",
    "amp": "amp",
    "cursor": "agent",
    "antigravity": "agy",
}

MCP_COMMAND = ("kraft", "admin", "mcp")
CHANNEL = "kraft-channel"
CHANNEL_COMMAND = ("kraft", "agent", "channel")


@dataclass(frozen=True)
class Action:
    describe: str
    #: Commands run in order with stdin closed; the first failure stops them.
    argv: tuple[tuple[str, ...], ...] = ()
    #: A file change; it reads the file when called, never when built.
    apply: Callable[[], None] | None = None
    #: What to tell the person if it fails.
    on_failure: str = ""
    #: Shown under "Do these yourself", never run.
    printed: bool = False
    #: Runs only once every install for the same agent succeeded.
    cleanup: bool = False
    #: Asks its own question; `-y` skips it.
    ask: bool = False
    #: A no to its question leaves the agent's later steps undone too: they
    #: would install from, or clean up for, the marketplace it kept.
    gates: bool = False
    #: Already set up: nothing runs.
    done: bool = False


@dataclass(frozen=True)
class Agent:
    id: str
    program: str
    found: str | None


def detect(which: Callable[[str], str | None] = shutil.which) -> list[Agent]:
    return [Agent(harness, program, which(program)) for harness, program in AGENTS.items()]


def actions(agent: Agent, plugins: tuple[str, ...], run=subprocess.run) -> list[Action]:
    return _BY_AGENT[agent.id](agent.program, plugins, run)


def _read(path: Path) -> dict:
    try:
        loaded = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _dir() -> str:
    return str(plugin_home.home())


def _ours(command: str, args) -> bool:
    return Path(command).name == "kraft" and list(args)[-2:] == ["admin", "mcp"]


def _another_home(path: str, describe: str, **fields) -> Action:
    """Moving an agent off another home's copy needs a yes, unless that home
    is gone: a dev home never moves the person's real agents under `-y`. A
    `plugins.*` folder (Codex records one) counts as there while its home's
    `plugins` link is, since every refresh replaces the folder."""
    old = Path(path)
    there = bool(path) and (
        old.exists() or (old.name.startswith("plugins.") and old.with_name("plugins").exists())
    )
    return Action(describe, ask=there, **fields)


def _user_install(installed: dict, key: str) -> bool:
    entries = installed.get(key)
    return isinstance(entries, list) and any(
        isinstance(i, dict) and i.get("scope", "user") == "user" for i in entries
    )


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _krafts_repo(repo) -> bool:
    """`repo` names Kraft's own repository: `owner/name` or a git URL."""
    pattern = r"(^|[/:])itsomidkarami/kraft(\.git)?/?$"
    return isinstance(repo, str) and re.search(pattern, repo.lower()) is not None


def _krafts_github(entry) -> bool:
    """A Claude Code `kraft` marketplace that is Kraft's own repository."""
    source = _dict(_dict(entry).get("source"))
    return _krafts_repo(source.get("repo") or source.get("url"))


def _copy_of(path: Path, plugin: str) -> bool:
    """`path` looks like a Kraft home's copy of `plugin`: `.../plugins*/<plugin>`."""
    return path.name == plugin and path.parent.name.startswith("plugins")


# Claude Code ----------------------------------------------------------------


def _claude(program: str, plugins: tuple[str, ...], run) -> list[Action]:
    folder = Path.home() / ".claude" / "plugins"
    marketplaces = _read(folder / "known_marketplaces.json")
    known = marketplaces.get(MARKETPLACE)
    installed = _dict(_read(folder / "installed_plugins.json").get("plugins"))
    add = ((program, "plugin", "marketplace", "add", _dir()),)
    out = []
    if not isinstance(known, dict):
        out.append(Action(f"add the {MARKETPLACE} marketplace at {_dir()}", argv=add))
    else:
        path = str(_dict(known.get("source")).get("path") or "")
        if not (path and plugin_home.kraft_folder(path)):
            # `marketplace add` re-points in place; `remove` would uninstall the plugins.
            out.append(
                _another_home(
                    path,
                    f"move the {MARKETPLACE} marketplace from {path} to {_dir()}",
                    argv=add,
                    gates=True,
                )
            )
    for p in plugins:
        key = f"{p}@{MARKETPLACE}"
        if _user_install(installed, key):
            out.append(Action(f"{key} is installed", done=True))
        else:
            out.append(Action(f"install {key}", argv=((program, "plugin", "install", key),)))
    github = _krafts_github(marketplaces.get("kraft"))
    for p in plugins:
        if github and _user_install(installed, f"{p}@kraft"):
            out.append(
                Action(
                    f"uninstall {p}@kraft, the copy from GitHub",
                    argv=((program, "plugin", "uninstall", f"{p}@kraft"),),
                    cleanup=True,
                )
            )
    old = Path.home() / ".claude" / "skills" / "kraft"
    if "kraft" in plugins and _read(old / ".claude-plugin" / "plugin.json").get("name") == "kraft":
        out.append(
            Action(
                f"remove {old}, the skills an older init copied",
                # A link to a clone goes, never the clone.
                apply=old.unlink if old.is_symlink() else partial(shutil.rmtree, old),
                cleanup=True,
            )
        )
    return out


def remote_args(command: tuple[str, ...], server: str | None) -> tuple[str, ...]:
    """`command` pointed at the Kraft at `server` (a normalized base), if any."""
    return (*command, "--server", server) if server else command


def _registered_as(program: str, name: str, command: tuple[str, ...]) -> Action:
    """`name` at user scope already runs something else: replacing it is the
    person's call, since it would keep serving the Kraft it names."""
    return Action(
        f"an MCP server named {name} is already registered; if it isn't "
        f"`{' '.join(command)}`, replace it: {program} mcp remove --scope user {name}, "
        "then run this again",
        printed=True,
    )


def claude_channel(program: str, server: str | None = None) -> Action:
    """`--channel`: register `kraft agent channel` with Claude Code, once;
    with `server`, against the Kraft there."""
    command = remote_args(CHANNEL_COMMAND, server)
    entry = _dict(_read(Path.home() / ".claude.json").get("mcpServers")).get(CHANNEL)
    if entry is not None:
        # One that follows another Kraft (or this one, when `server` names
        # another) is the person's to replace.
        if _dict(entry).get("args") != list(command[1:]):
            return _registered_as(program, CHANNEL, command)
        return Action(f"{CHANNEL} is registered", done=True)
    return Action(
        f"register {CHANNEL}, which pushes Kraft's asks into a session",
        argv=((program, "mcp", "add", "--scope", "user", CHANNEL, "--", *command),),
    )


def claude_remote(program: str, server: str) -> Action:
    """`--server`: register `kraft admin mcp --server URL` with Claude Code as
    `kraft` at user scope. A direct registration is the one Claude starts
    before the Kraft plugin's own (`registration.permission_tool`)."""
    command = remote_args(MCP_COMMAND, server)
    entry = _dict(_read(Path.home() / ".claude.json").get("mcpServers")).get("kraft")
    if entry is None:
        return Action(
            f"register kraft against the Kraft at {server}",
            argv=((program, "mcp", "add", "--scope", "user", "kraft", "--", *command),),
        )
    if _dict(entry).get("args") == list(command[1:]):
        return Action(f"kraft is registered against {server}", done=True)
    return _registered_as(program, "kraft", command)


# Codex ----------------------------------------------------------------------


def _codex(program: str, plugins: tuple[str, ...], run) -> list[Action]:
    config = plugin_home.codex_config()
    source = plugin_home.codex_source()
    add = (program, "plugin", "marketplace", "add", _dir())
    repoint = ((program, "plugin", "marketplace", "remove", MARKETPLACE), add)
    describe = f"point the {MARKETPLACE} marketplace at {_dir()}"
    back = f"to put the old one back: codex plugin marketplace add {source}"
    if not source:
        out = [Action(f"add the {MARKETPLACE} marketplace at {_dir()}", argv=(add,))]
    elif plugin_home.kraft_folder(source):
        # Codex records the resolved folder, which each refresh replaces.
        out = [Action(describe, argv=repoint, on_failure=back)]
    else:
        out = [
            _another_home(
                source, f"{describe} (now {source})", argv=repoint, on_failure=back, gates=True
            )
        ]
    # `plugin add` refreshes Codex's own copy, kept per version.
    out += [
        Action(
            f"install {p}@{MARKETPLACE}", argv=((program, "plugin", "add", f"{p}@{MARKETPLACE}"),)
        )
        for p in plugins
    ]
    enabled = _dict(config.get("plugins"))
    github = _krafts_repo(_dict(_dict(config.get("marketplaces")).get("kraft")).get("source"))
    out += [
        Action(
            f"remove {p}@kraft, the copy from GitHub",
            argv=((program, "plugin", "remove", f"{p}@kraft"),),
            cleanup=True,
        )
        for p in plugins
        if github and f"{p}@kraft" in enabled
    ]
    return out


# Gemini CLI -----------------------------------------------------------------


def _gemini(program: str, plugins: tuple[str, ...], run) -> list[Action]:
    out = []
    for p in plugins:
        folder = Path.home() / ".gemini" / "extensions" / p
        target = f"{_dir()}/{p}"
        link = (program, "extensions", "link", target, "--consent")
        install = _read(folder / ".gemini-extension-install.json")
        source = str(install.get("source") or "")
        if not folder.exists():
            out.append(Action(f"link the {p} extension to {target}", argv=(link,)))
        elif (
            install.get("type") == "link"
            and source
            and plugin_home.kraft_folder(str(Path(source).parent))
        ):
            out.append(Action(f"the {p} extension is linked", done=True))
        elif source and _copy_of(Path(source), p):
            out.append(
                _another_home(
                    str(Path(source).parent),
                    f"re-link the {p} extension from {source} to {target}",
                    argv=((program, "extensions", "uninstall", p), link),
                    on_failure=f"re-link the old one: gemini extensions link {source} --consent",
                )
            )
        else:
            out.append(
                Action(
                    f"a Gemini extension named {p} that isn't Kraft's is installed; left alone",
                    printed=True,
                )
            )
    return out


# OpenCode -------------------------------------------------------------------


def _opencode(program: str, plugins: tuple[str, ...], run) -> list[Action]:
    skills = [f"{_dir()}/{p}/skills" for p in plugins]
    by_hand = [
        Action(
            f"OpenCode: add an MCP server `kraft` running `{' '.join(MCP_COMMAND)}`", printed=True
        ),
        Action(
            f"OpenCode: add {', '.join(skills)} to the skills paths in its config", printed=True
        ),
    ]
    version = _output(run, (program, "--version"))
    major = re.search(r"(\d+)\.\d+", version or "")
    if not major or int(major[1]) < 2:
        return by_hand
    folder = next(
        (
            line.split(None, 1)[1].strip()
            for line in (_output(run, (program, "debug", "paths")) or "").splitlines()
            if line.startswith("config ")
        ),
        None,
    )
    if not folder:
        return by_hand
    config = Path(folder) / "opencode.json"
    if (Path(folder) / "opencode.jsonc").exists():
        # It overrides opencode.json, so what opencode.json holds settles nothing.
        return by_hand
    # What a plain opencode.json already holds shows as done (a `config.json`
    # beside it loses to it). Anything to add or change, with that file beside it
    # or comments in it, is left to the person: a server named kraft could be
    # where Kraft can't read, and `mcp add` replaces it.
    writable = not (Path(folder) / "config.json").exists() and _plain_json(config)
    data = _read(config)
    server = _dict(_dict(data.get("mcp")).get("servers")).get("kraft")
    if server is None:
        out = [
            Action(
                "add the kraft MCP server",
                argv=((program, "mcp", "add", "--global", "kraft", "--", *MCP_COMMAND),),
            )
            if writable
            else by_hand[0]
        ]
    elif (
        isinstance(server, dict)
        and isinstance(server.get("command"), list)
        and server["command"]
        and _ours(str(server["command"][0]), server["command"])
    ):
        out = [Action("the kraft MCP server is set up", done=True)]
    else:
        out = [
            Action(
                f"an OpenCode MCP server named kraft that isn't Kraft's is in {config}; left alone",
                printed=True,
            )
        ]
    listed = data.get("skills", [])
    if not isinstance(listed, list):
        return [*out, by_hand[1]]
    if not writable:
        if all(want in listed for want in skills):
            return [*out, *(Action(f"{p}'s skills are listed", done=True) for p in plugins)]
        return [*out, by_hand[1]]
    for p, want in zip(plugins, skills, strict=True):
        if want in listed:
            out.append(Action(f"{p}'s skills are listed", done=True))
            continue
        copies = [
            s
            for s in listed
            if isinstance(s, str) and Path(s).name == "skills" and _copy_of(Path(s).parent, p)
        ]
        elsewhere = [s for s in copies if not plugin_home.kraft_folder(str(Path(s).parents[1]))]
        apply = partial(_merge_skill, config, want, copies)
        if elsewhere:
            out.append(
                _another_home(elsewhere[0], f"list {want} in place of {elsewhere[0]}", apply=apply)
            )
        else:
            out.append(Action(f"list {want} under `skills` in {config}", apply=apply))
    return out


def _plain_json(path: Path) -> bool:
    """Absent, or a JSON object Kraft can rewrite without losing comments."""
    try:
        return isinstance(json.loads(path.read_text()), dict)
    except FileNotFoundError:
        return True
    except (OSError, ValueError):
        return False


def _output(run, argv: tuple[str, ...]) -> str | None:
    try:
        result = run(
            list(argv), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout if result.returncode == 0 else None


def _merge_skill(config: Path, want: str, drop: list[str]) -> None:
    """Read `config` now (an `mcp add` may have just written it, or the person
    edited it since the plan was shown), put `want` in its `skills` in place of
    `drop`, and swap the file in whole: through a symlink, keeping its mode."""
    target = config.resolve()
    try:
        data = json.loads(target.read_text())
    except FileNotFoundError:
        data = {}
    except ValueError as exc:
        raise ValueError(f"{config} is no longer plain JSON; left as it is") from exc
    if not isinstance(data, dict) or not isinstance(data.get("skills", []), list):
        raise ValueError(f"{config} is no longer plain JSON with a skills list; left as it is")
    data["skills"] = [s for s in data.get("skills", []) if s not in drop] + [want]
    mode = stat.S_IMODE(target.stat().st_mode) if target.exists() else 0o644
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=target.parent, prefix=".opencode.")
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.chmod(temp, mode)
    os.replace(temp, target)


# Amp ------------------------------------------------------------------------


def _amp(program: str, plugins: tuple[str, ...], run) -> list[Action]:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    settings = base / "amp" / "settings.json"
    server = _dict(_read(settings).get("amp.mcpServers")).get("kraft")
    if server is None:
        out = [
            Action(
                "add the kraft MCP server",
                argv=((program, "mcp", "add", "kraft", "--", *MCP_COMMAND),),
            )
        ]
    elif isinstance(server, dict) and _ours(
        str(server.get("command", "")), server.get("args") or []
    ):
        out = [Action("the kraft MCP server is set up", done=True)]
    else:
        out = [
            Action(
                f"an Amp MCP server named kraft that isn't Kraft's is in {settings}; left alone",
                printed=True,
            )
        ]
    folders = ", ".join(f"{_dir()}/{p}/skills" for p in plugins)
    return [*out, Action(f'Amp: point "amp.skills.path" in {settings} at {folders}', printed=True)]


# Printed only: never measured against the real CLI ------------------------


def _cursor(program: str, plugins: tuple[str, ...], run) -> list[Action]:
    return [
        Action(
            "Cursor: `agent plugin marketplace add https://github.com/itsOmidKarami/kraft`, then "
            f"`/plugins` in an `agent` session and install {', '.join(plugins)}",
            printed=True,
        )
    ]


def _antigravity(program: str, plugins: tuple[str, ...], run) -> list[Action]:
    return [Action(f"Antigravity: `agy plugin import {_dir()}/{p}`", printed=True) for p in plugins]


_BY_AGENT = {
    "claude": _claude,
    "codex": _codex,
    "gemini": _gemini,
    "opencode": _opencode,
    "amp": _amp,
    "cursor": _cursor,
    "antigravity": _antigravity,
}
