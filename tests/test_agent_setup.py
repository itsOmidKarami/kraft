"""`kraft.agent_setup`: what `kraft admin init` would do in each agent, read
from that agent's own files. Nothing here runs a real agent CLI."""

from __future__ import annotations

import json
import socket
import subprocess
import time
from pathlib import Path

import httpx
import pytest
from support.agent_cli import Recorder

from kraft import agent_setup, plugin_home
from kraft.agent_setup import Agent, actions

PLUGINS = plugin_home.PLUGINS
MCP = ("kraft", "admin", "mcp")


def _agent(harness: str) -> Agent:
    return Agent(harness, agent_setup.AGENTS[harness], f"/usr/bin/{agent_setup.AGENTS[harness]}")


def _put(path: Path, data) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data))
    return path


def _dir() -> str:
    return str(plugin_home.home())


def _argvs(acts) -> list[tuple[str, ...]]:
    return [cmd for a in acts for cmd in a.argv]


def _apply_all(acts, run) -> None:
    """Run the actions as `init` does, minus its questions."""
    for a in acts:
        for cmd in a.argv:
            run(list(cmd))
        if a.apply:
            a.apply()


def _opencode(tmp_path, config=None, version="opencode v2.5.1", **kw) -> tuple[Recorder, Path]:
    folder = tmp_path / "oc-config"
    folder.mkdir(exist_ok=True)
    if config is not None:
        _put(folder / "opencode.json", config)
    paths = f"home       {Path.home()}\nconfig     {folder}\nstate      {tmp_path}/state\n"
    answers = {
        ("opencode", "--version"): (0, version, ""),
        ("opencode", "debug", "paths"): (0, paths, ""),
    }
    return Recorder(answers, **kw), folder / "opencode.json"


def _github_marketplace(repo: str = "itsOmidKarami/kraft") -> None:
    """The `kraft` marketplace as `claude plugin marketplace add <repo>` records it."""
    _put(
        Path.home() / ".claude" / "plugins" / "known_marketplaces.json",
        {"kraft": {"source": {"source": "github", "repo": repo}}},
    )


def _ours_in_opencode() -> dict:
    return {"mcp": {"servers": {"kraft": {"type": "local", "command": list(MCP)}}}}


def test_detect_finds_programs_by_harness_id():
    which = {"codex": "/bin/codex", "agy": "/bin/agy"}.get

    found = {a.id: (a.program, a.found) for a in agent_setup.detect(which=which)}

    assert found == {
        "claude": ("claude", None),
        "codex": ("codex", "/bin/codex"),
        "gemini": ("gemini", None),
        "opencode": ("opencode", None),
        "amp": ("amp", None),
        "cursor": ("agent", None),
        "antigravity": ("agy", "/bin/agy"),
    }


@pytest.mark.parametrize(
    ("installed", "argv"),
    [(None, 3), ("project", 3), ("no-scope", 1)],
    ids=["nothing", "project-scope-only", "a-record-without-scope-is-the-users"],
)
def test_claude_fresh_home(tmp_path, installed, argv):
    if installed:
        record = {"scope": installed, "projectPath": str(tmp_path)}
        if installed == "no-scope":
            record = {"installPath": str(tmp_path)}
        _put(
            Path.home() / ".claude" / "plugins" / "installed_plugins.json",
            {"plugins": {f"{p}@kraft-local": [record] for p in PLUGINS}},
        )

    acts = actions(_agent("claude"), PLUGINS)

    assert (
        _argvs(acts)
        == [
            ("claude", "plugin", "marketplace", "add", _dir()),
            ("claude", "plugin", "install", "kraft@kraft-local"),
            ("claude", "plugin", "install", "kraft-lite@kraft-local"),
        ][:argv]
    )
    assert not any(a.cleanup or a.ask for a in acts)


@pytest.mark.parametrize(
    ("manifest_name", "removed", "repo", "uninstalled", "linked"),
    [
        ("kraft", True, "itsOmidKarami/kraft", True, False),
        ("someone-else", False, "itsOmidKarami/kraft", True, False),
        ("kraft", True, "someone/else", False, False),
        ("kraft", True, "itsOmidKarami/kraft-fork", False, False),
        ("kraft", True, "itsOmidKarami/kraft", True, True),
    ],
    ids=[
        "ours",
        "old-skills-not-krafts",
        "marketplace-not-krafts",
        "a-repo-named-like-it",
        "old-skills-a-link-to-a-clone",
    ],
)
def test_claude_replaces_the_github_plugin_and_old_skills(
    tmp_path, manifest_name, removed, repo, uninstalled, linked
):
    _github_marketplace(repo)
    plugins = Path.home() / ".claude" / "plugins"
    _put(
        plugins / "installed_plugins.json",
        {"version": 2, "plugins": {f"{p}@kraft": [{"scope": "user"}] for p in PLUGINS}},
    )
    old = Path.home() / ".claude" / "skills" / "kraft"
    clone = tmp_path / "clone" / "skills" / "kraft" if linked else old
    _put(clone / ".claude-plugin" / "plugin.json", {"name": manifest_name})
    if linked:
        old.parent.mkdir(parents=True, exist_ok=True)
        old.symlink_to(clone)

    acts = actions(_agent("claude"), PLUGINS)

    cleanups = [a for a in acts if a.cleanup]
    assert [a.argv for a in cleanups if a.argv] == [
        (("claude", "plugin", "uninstall", "kraft@kraft"),),
        (("claude", "plugin", "uninstall", "kraft-lite@kraft"),),
    ][: 2 * uninstalled]
    assert acts[: -len(cleanups)] == [a for a in acts if not a.cleanup]
    removals = [a for a in cleanups if a.apply]
    assert len(removals) == removed
    for a in removals:
        a.apply()
    assert old.exists() is not removed
    assert clone.is_dir() or not linked, "the clone a link points at stays"


@pytest.mark.parametrize(
    ("where", "ask"),
    [("another-home", True), ("another-home-gone", False), ("this-home", None)],
)
def test_a_marketplace_at_another_home_is_not_moved_under_yes(tmp_path, where, ask):
    old = tmp_path / "real-home" / "plugins"
    if where == "another-home":
        old.mkdir(parents=True)
    path = _dir() if where == "this-home" else str(old)
    _put(
        Path.home() / ".claude" / "plugins" / "known_marketplaces.json",
        {"kraft-local": {"source": {"source": "directory", "path": path}}},
    )

    acts = actions(_agent("claude"), PLUGINS)

    adds = [
        a for a in acts if a.argv and a.argv[0][:4] == ("claude", "plugin", "marketplace", "add")
    ]
    assert [a.ask for a in adds] == ([] if ask is None else [ask])
    assert not any("remove" in cmd for cmd in _argvs(acts))


@pytest.mark.parametrize(
    ("where", "first", "ask"),
    [
        ("none", (("codex", "plugin", "marketplace", "add", "{dir}"),), False),
        (
            "another-home",
            (
                ("codex", "plugin", "marketplace", "remove", "kraft-local"),
                ("codex", "plugin", "marketplace", "add", "{dir}"),
            ),
            True,
        ),
        (
            # That home refreshed since: the folder Codex recorded is gone, the home is not.
            "another-home-moved-on",
            (
                ("codex", "plugin", "marketplace", "remove", "kraft-local"),
                ("codex", "plugin", "marketplace", "add", "{dir}"),
            ),
            True,
        ),
        (
            "this-homes-resolved-folder",
            (
                ("codex", "plugin", "marketplace", "remove", "kraft-local"),
                ("codex", "plugin", "marketplace", "add", "{dir}"),
            ),
            False,
        ),
    ],
)
def test_codex_marketplace(tmp_path, where, first, ask):
    """Codex records the resolved folder, so a `plugins.<version>` beside this
    home's link is Kraft's own and moves without a question."""
    sources = {
        "another-home": tmp_path / "real-home" / "plugins.1.0-1-1",
        "another-home-moved-on": tmp_path / "real-home" / "plugins.1.0-1-1",
        "this-homes-resolved-folder": plugin_home.home().parent / "plugins.1.0-1-1",
    }
    if where == "another-home-moved-on":
        (tmp_path / "real-home" / "plugins.1.0-2-2").mkdir(parents=True)
        (tmp_path / "real-home" / "plugins").symlink_to("plugins.1.0-2-2")
    elif where in sources:
        sources[where].mkdir(parents=True)
    if where in sources:
        _put(
            Path.home() / ".codex" / "config.toml",
            f'[marketplaces.kraft-local]\nsource_type = "local"\nsource = "{sources[where]}"\n',
        )

    acts = actions(_agent("codex"), PLUGINS)

    expected = tuple(tuple(_dir() if part == "{dir}" else part for part in cmd) for cmd in first)
    assert (acts[0].argv, acts[0].ask) == (expected, ask)
    if where in sources:
        # A remove that works and an add that fails leaves Codex with neither.
        assert f"codex plugin marketplace add {sources[where]}" in acts[0].on_failure
    assert [a.argv for a in acts[1:]] == [
        (("codex", "plugin", "add", "kraft@kraft-local"),),
        (("codex", "plugin", "add", "kraft-lite@kraft-local"),),
    ]


@pytest.mark.parametrize(
    ("market", "removed"),
    [
        ("itsOmidKarami/kraft", True),
        ("https://github.com/itsOmidKarami/kraft.git", True),
        ("someone/kraft", False),
        (None, False),
    ],
    ids=["owner-name", "git-url", "another-kraft", "no-marketplace"],
)
def test_codex_removes_the_github_plugin_after_installing(market, removed):
    """Only a `kraft` marketplace that is Kraft's own repository: never by name alone."""
    lines = ['[plugins."kraft@kraft"]', "enabled = true"]
    if market:
        lines += ["[marketplaces.kraft]", 'source_type = "git"', f'source = "{market}"']
    _put(Path.home() / ".codex" / "config.toml", "\n".join(lines) + "\n")

    acts = actions(_agent("codex"), PLUGINS)

    remove = (("codex", "plugin", "remove", "kraft@kraft"),)
    assert (acts[-1].argv == remove and acts[-1].cleanup) is removed
    assert any(a.argv == remove for a in acts) is removed


@pytest.mark.parametrize(
    "config",
    [
        ("claude", ".claude/plugins/known_marketplaces.json", {"kraft-local": {"source": "x"}}),
        (
            "claude",
            ".claude/plugins/known_marketplaces.json",
            {"kraft-local": {"source": {"source": "github", "repo": "someone/else"}}},
        ),
        ("claude", ".claude/plugins/installed_plugins.json", {"plugins": ["x"]}),
        ("codex", ".codex/config.toml", 'marketplaces = "x"\nplugins = "y"\n'),
        ("amp", ".config/amp/settings.json", {"amp.mcpServers": ["kraft"]}),
    ],
    ids=["claude-source", "claude-no-path", "claude-installed", "codex-tables", "amp-servers"],
)
def test_an_odd_config_shape_reads_as_unset(config):
    """A config of the wrong shape below the top level plans a fresh setup, not a traceback."""
    harness, rel, content = config
    _put(Path.home() / rel, content)

    acts = actions(_agent(harness), PLUGINS)

    assert acts and not any(a.ask for a in acts)
    if harness == "claude":
        assert ("claude", "plugin", "marketplace", "add", _dir()) in _argvs(acts)


@pytest.mark.parametrize("old_exists", [True, False], ids=["old-folder-there", "old-folder-gone"])
@pytest.mark.parametrize("harness", ["gemini", "opencode"])
def test_another_homes_copy_needs_a_yes(tmp_path, harness, old_exists):
    old = tmp_path / "real-home" / "plugins" / "kraft"
    if old_exists:
        (old / "skills").mkdir(parents=True)
    run = Recorder()
    if harness == "gemini":
        _put(
            Path.home() / ".gemini" / "extensions" / "kraft" / ".gemini-extension-install.json",
            {"source": str(old), "type": "link"},
        )
    else:
        run, _ = _opencode(tmp_path, _ours_in_opencode() | {"skills": [str(old / "skills")]})

    acts = actions(_agent(harness), ("kraft",), run=run)

    moving = [a for a in acts if a.argv or a.apply]
    assert [a.ask for a in moving] == [old_exists]
    if harness == "gemini":
        assert moving[0].argv == (
            ("gemini", "extensions", "uninstall", "kraft"),
            ("gemini", "extensions", "link", f"{_dir()}/kraft", "--consent"),
        )
        assert str(old) in moving[0].on_failure


def test_opencode_mcp_add_then_both_skills_applies(tmp_path):
    def mcp_add(argv):
        if argv[:3] == ["opencode", "mcp", "add"]:
            _put(config, _ours_in_opencode())

    run, config = _opencode(tmp_path, on_call=mcp_add)

    acts = actions(_agent("opencode"), PLUGINS, run=run)
    assert not config.exists()
    _apply_all(acts, run)

    written = json.loads(config.read_text())
    assert written["mcp"]["servers"]["kraft"]["command"] == list(MCP)
    assert written["skills"] == [f"{_dir()}/kraft/skills", f"{_dir()}/kraft-lite/skills"]
    assert ["opencode", "mcp", "add", "--global", "kraft", "--", *MCP] in run.calls


def test_opencode_skills_merge_keeps_other_keys(tmp_path):
    stale = plugin_home.home().parent / "plugins.0.9-1-1" / "kraft" / "skills"
    run, config = _opencode(
        tmp_path, _ours_in_opencode() | {"theme": "x", "skills": ["/elsewhere/skills", str(stale)]}
    )

    acts = actions(_agent("opencode"), PLUGINS, run=run)
    assert not any(a.ask for a in acts)
    _apply_all(acts, run)

    written = json.loads(config.read_text())
    assert written["theme"] == "x"
    assert written["skills"] == [
        "/elsewhere/skills",
        f"{_dir()}/kraft/skills",
        f"{_dir()}/kraft-lite/skills",
    ]


def test_a_config_changed_under_the_merge_is_left_alone(tmp_path):
    """The file is checked when the plan is shown, and the person may edit it
    before answering: a file that stopped being plain JSON is never rewritten."""
    run, config = _opencode(tmp_path, _ours_in_opencode() | {"theme": "x"})
    acts = actions(_agent("opencode"), ("kraft",), run=run)
    edited = '{\n  // mine\n  "theme": "x"\n}\n'
    config.write_text(edited)

    with pytest.raises(ValueError, match="plain JSON"):
        next(a for a in acts if a.apply).apply()

    assert config.read_text() == edited


def test_the_merge_keeps_a_symlinked_config_and_its_mode(tmp_path):
    run, config = _opencode(tmp_path)
    target = _put(tmp_path / "dotfiles" / "opencode.json", _ours_in_opencode())
    target.chmod(0o640)
    config.symlink_to(target)

    acts = actions(_agent("opencode"), ("kraft",), run=run)
    _apply_all(acts, run)

    assert config.is_symlink()
    assert json.loads(target.read_text())["skills"] == [f"{_dir()}/kraft/skills"]
    assert target.stat().st_mode & 0o777 == 0o640


def test_amp_reads_xdg_config_home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    _put(
        tmp_path / "xdg" / "amp" / "settings.json",
        {"amp.mcpServers": {"kraft": {"command": "kraft", "args": ["admin", "mcp"]}}},
    )

    acts = actions(_agent("amp"), PLUGINS)

    assert not _argvs(acts)
    assert any(a.done for a in acts)


@pytest.mark.parametrize("harness", ["gemini", "opencode", "amp"])
def test_a_second_run_is_already_set_up(tmp_path, monkeypatch, harness):
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    run = Recorder()
    if harness == "gemini":
        for p in PLUGINS:
            _put(
                Path.home() / ".gemini" / "extensions" / p / ".gemini-extension-install.json",
                {"source": f"{_dir()}/{p}", "type": "link"},
            )
    elif harness == "opencode":
        skills = [f"{_dir()}/{p}/skills" for p in PLUGINS]
        run, _ = _opencode(tmp_path, _ours_in_opencode() | {"skills": skills})
    else:
        _put(
            Path.home() / ".config" / "amp" / "settings.json",
            {"amp.mcpServers": {"kraft": {"command": "kraft", "args": ["admin", "mcp"]}}},
        )

    acts = actions(_agent(harness), PLUGINS, run=run)

    assert not any(a.argv or a.apply for a in acts)
    assert any(a.done for a in acts)


@pytest.mark.parametrize("harness", ["amp", "opencode", "gemini"])
def test_a_foreign_kraft_entry_is_left_alone(tmp_path, monkeypatch, harness):
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    run = Recorder()
    if harness == "amp":
        _put(
            Path.home() / ".config" / "amp" / "settings.json",
            {"amp.mcpServers": {"kraft": {"command": "kraft-cli", "args": ["serve"]}}},
        )
    elif harness == "opencode":
        foreign = {"mcp": {"servers": {"kraft": {"type": "local", "command": ["npx", "kraft"]}}}}
        run, _ = _opencode(tmp_path, foreign)
    else:
        _put(
            Path.home() / ".gemini" / "extensions" / "kraft" / ".gemini-extension-install.json",
            {"source": "/opt/other", "type": "link"},
        )

    acts = actions(_agent(harness), ("kraft",), run=run)

    assert not _argvs(acts)
    assert any(a.printed and "isn't Kraft's" in a.describe for a in acts)


def test_opencode_1x_is_printed(tmp_path):
    run, _ = _opencode(tmp_path, version="1.19.6")

    acts = actions(_agent("opencode"), PLUGINS, run=run)

    assert acts and all(a.printed for a in acts)
    assert run.calls == [["opencode", "--version"]]


@pytest.mark.parametrize(
    ("beside", "config"),
    [
        ("opencode.jsonc", None),
        ("config.json", None),
        (None, '{\n  // a comment\n  "mcp": {"servers": {"kraft": {"command": ["unikraft"]}}}\n}'),
    ],
    ids=["opencode.jsonc", "config.json", "comments"],
)
def test_opencode_jsonc_is_printed(tmp_path, beside, config):
    """A config Kraft can't read may hold another `kraft` server, which
    `opencode mcp add` would silently replace."""
    run, path = _opencode(tmp_path, config)
    if beside:
        _put(path.parent / beside, '{"mcp": {"servers": {"kraft": {"command": ["unikraft"]}}}}')

    acts = actions(_agent("opencode"), PLUGINS, run=run)

    assert not _argvs(acts) and not any(a.apply for a in acts)
    assert any(a.printed and "skills" in a.describe for a in acts)


@pytest.mark.parametrize(
    ("beside", "done"),
    [("config.json", True), ("opencode.jsonc", False)],
    ids=["config.json-loses-to-it", "opencode.jsonc-overrides-it"],
)
def test_opencode_set_up_beside_another_config(tmp_path, beside, done):
    """What a plain opencode.json already holds shows as done beside a
    `config.json`, which it overrides; never beside an `opencode.jsonc`, which
    overrides it and could hold another `kraft` server."""
    finished = {**_ours_in_opencode(), "skills": [f"{_dir()}/{p}/skills" for p in PLUGINS]}
    run, path = _opencode(tmp_path, finished)
    _put(path.parent / beside, "{}")

    acts = actions(_agent("opencode"), PLUGINS, run=run)

    assert acts
    assert all(a.done for a in acts) is done
    assert not _argvs(acts) and not any(a.apply for a in acts)


@pytest.mark.parametrize("harness", ["cursor", "antigravity"])
def test_cursor_and_antigravity_are_printed(harness):
    acts = actions(_agent(harness), PLUGINS)

    assert acts and all(a.printed and a.describe for a in acts)
    if harness == "antigravity":
        assert any(f"agy plugin import {_dir()}/kraft" in a.describe for a in acts)


@pytest.mark.parametrize(
    ("plugins", "untouched"),
    [(("kraft",), "kraft-lite"), (("kraft-lite",), "kraft@kraft")],
    ids=["kraft-only", "kraft-lite-only"],
)
def test_plugins_flag_limits_actions(plugins, untouched):
    _put(
        Path.home() / ".claude" / "plugins" / "installed_plugins.json",
        {"plugins": {f"{p}@kraft": [{"scope": "user"}] for p in PLUGINS}},
    )
    _put(
        Path.home() / ".claude" / "skills" / "kraft" / ".claude-plugin" / "plugin.json",
        {"name": "kraft"},
    )
    _github_marketplace()

    acts = actions(_agent("claude"), plugins)

    assert not any(untouched in " ".join(cmd) for cmd in _argvs(acts))
    if plugins == ("kraft-lite",):
        assert not any(a.apply for a in acts)
    else:
        assert not any("kraft-lite" in a.describe for a in acts)


@pytest.mark.e2e("opencode")
@pytest.mark.timeout(180)
def test_opencode_loads_the_skills(tmp_path, monkeypatch):
    """The real OpenCode, set up by these actions, lists both plugins' skills."""
    for name in ("CONFIG", "DATA", "STATE", "CACHE"):
        monkeypatch.setenv(f"XDG_{name}_HOME", str(tmp_path / f"xdg-{name.lower()}"))
    plugin_home.refresh()

    acts = actions(_agent("opencode"), PLUGINS)
    _apply_all(acts, lambda argv: subprocess.run(argv, check=True, stdin=subprocess.DEVNULL))

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = subprocess.Popen(
        ["opencode", "serve", "--port", str(port)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    names: set[str] = set()
    try:
        password = next(
            line.split()[-1] for line in server.stdout if line.startswith("server password")
        )
        # OpenCode loads configured skills shortly after it starts listening.
        deadline = time.monotonic() + 60
        while not {"board", "chain-status"} <= names and time.monotonic() < deadline:
            time.sleep(1)
            listed = httpx.get(
                f"http://127.0.0.1:{port}/api/skill",
                params={"location[directory]": str(tmp_path)},
                auth=("opencode", password),
                timeout=60,
                trust_env=False,
            ).json()["data"]
            names = {skill["name"] for skill in listed}
    finally:
        server.terminate()
        server.wait(10)
    assert {"board", "chain-status"} <= names
