"""`kraft init` — what it writes, and what it refuses to touch."""

from __future__ import annotations

import json
from contextlib import nullcontext
from pathlib import Path

import pytest
from support.agent_cli import Recorder

from kraft import agent_setup, init, plugin_home

SKILL_NAMES = ("handoff", "board", "gates", "status")


def _plugin_root(base):
    return base / "skills" / "kraft"


@pytest.mark.parametrize("channel", [False, True], ids=["without-channel", "with-channel"])
def test_repo_scope_writes_mcp_json_and_the_plugin(tmp_path, channel):
    written = init.install_repo(tmp_path, channel=channel)

    config = json.loads((tmp_path / ".mcp.json").read_text())
    assert config["mcpServers"]["kraft"]["command"] == "kraft"
    assert config["mcpServers"]["kraft"]["args"] == ["admin", "mcp"]
    assert config["mcpServers"].get("kraft-channel") == (
        {"command": "kraft", "args": ["agent", "channel"]} if channel else None
    )
    assert _plugin_root(tmp_path / ".claude").is_dir()
    assert str(tmp_path / ".mcp.json") in written


def test_the_manifest_is_what_makes_the_directory_a_namespace(tmp_path):
    """A skills directory without .claude-plugin/plugin.json loads unprefixed.
    The manifest's `name` IS the slash-command prefix, so if it drifts every
    /kraft:* invocation silently becomes something else."""
    init.install_repo(tmp_path)

    manifest = json.loads(
        (_plugin_root(tmp_path / ".claude") / ".claude-plugin" / "plugin.json").read_text()
    )
    assert manifest["name"] == "kraft"
    assert manifest["skills"] == ["./"]
    assert manifest["version"]


def test_every_skill_is_installed_and_names_itself_after_its_directory(tmp_path):
    """Claude matches the frontmatter `name`, not the path. A mismatch means the
    skill is invoked as something other than its directory suggests."""
    init.install_repo(tmp_path)

    for skill in SKILL_NAMES:
        path = _plugin_root(tmp_path / ".claude") / "skills" / skill / "SKILL.md"
        assert path.is_file(), f"{skill} not installed"
        assert f"name: {skill}\n" in path.read_text()


def test_every_skill_says_when_to_use_it(tmp_path):
    """`description` is what the model matches a request against. An empty or
    stub one means the skill never fires."""
    init.install_repo(tmp_path)

    for skill in SKILL_NAMES:
        text = (_plugin_root(tmp_path / ".claude") / "skills" / skill / "SKILL.md").read_text()
        description = text.split("description:", 1)[1].split("---", 1)[0]
        assert len(description.strip()) > 40, f"{skill} description is too thin to match on"
        assert "TODO" not in description


def test_a_stale_flat_skill_is_removed(tmp_path):
    """`kraft init` used to write a single SKILL.md at the plugin root. Left in
    place it shadows nothing but lingers as a second, unprefixed /kraft."""
    stale = _plugin_root(tmp_path / ".claude")
    stale.mkdir(parents=True)
    (stale / "SKILL.md").write_text("---\nname: kraft\n---\nold\n")

    init.install_repo(tmp_path)
    assert not (stale / "SKILL.md").exists()


def test_repo_scope_does_not_touch_claude_md(tmp_path):
    """Design §1.4: Kraft's process never lands in an ambient, repo-owned file.
    `kraft init` writes files a human opted into, and CLAUDE.md is not one."""
    (tmp_path / "CLAUDE.md").write_text("# mine\n")
    init.install_repo(tmp_path)
    assert (tmp_path / "CLAUDE.md").read_text() == "# mine\n"


CHANNEL_ENTRY = {"command": "kraft", "args": ["agent", "channel"], "env": {"KRAFT_PORT": "9"}}


@pytest.mark.parametrize(
    ("existing", "channel"),
    [
        pytest.param({"other": {"command": "other-server"}}, False, id="other-server"),
        pytest.param({"kraft-channel": CHANNEL_ENTRY}, True, id="a-channel-entry-a-person-edited"),
    ],
)
def test_repo_scope_preserves_other_servers_in_an_existing_mcp_json(tmp_path, existing, channel):
    (tmp_path / ".mcp.json").write_text(json.dumps({"mcpServers": existing}))
    init.install_repo(tmp_path, channel=channel)

    servers = json.loads((tmp_path / ".mcp.json").read_text())["mcpServers"]
    assert servers == {**existing, "kraft": {"command": "kraft", "args": ["admin", "mcp"]}}


def test_the_status_skill_carries_the_phase_line_and_a_bounded_follow(tmp_path):
    """Two things make this skill worth installing: a one-line phase report that
    says what comes *next* (which needs `next_node_id`, Kraft-9rs), and a follow
    that ends itself. An unfiltered `-f` stops on work_item_completed /
    work_item_abandoned; a `--type` filter would go silent through exactly the
    escalation a person needs to hear about."""
    init.install_repo(tmp_path)

    body = (_plugin_root(tmp_path / ".claude") / "skills" / "status" / "SKILL.md").read_text()
    assert "next_node_id" in body
    assert "kraft view events ID -f" in body
    assert "Do not pass `--type`" in body


CLAUDE = {"claude": "/usr/bin/claude"}.get


def _init(run=None, *, which=CLAUDE, answers=("y",), **kw) -> int:
    """`kraft admin init` at user scope, with a terminal and scripted answers."""
    replies = iter(answers)

    def ask(_prompt):
        answer = next(replies)
        if isinstance(answer, type):  # Ctrl-D or Ctrl-C at the prompt
            raise answer
        return answer

    kw.setdefault("tty", True)
    return init.install(False, run=run or Recorder(), which=which, ask=ask, **kw)


def _github_install_and_old_skills() -> Path:
    plugins = Path.home() / ".claude" / "plugins"
    plugins.mkdir(parents=True)
    (plugins / "installed_plugins.json").write_text(
        json.dumps({"version": 2, "plugins": {"kraft@kraft": [{"scope": "user"}]}})
    )
    (plugins / "known_marketplaces.json").write_text(
        json.dumps({"kraft": {"source": {"source": "github", "repo": "itsOmidKarami/kraft"}}})
    )
    old = Path.home() / ".claude" / "skills" / "kraft"
    (old / ".claude-plugin").mkdir(parents=True)
    (old / ".claude-plugin" / "plugin.json").write_text('{"name": "kraft"}')
    return old


def test_a_worker_is_refused_even_with_yes(monkeypatch):
    monkeypatch.setenv("KRAFT_WORK_ITEM_ID", "abc")
    run = Recorder()

    with pytest.raises(SystemExit, match="a worker does not set up agents"):
        _init(run, assume_yes=True)

    assert run.calls == []


def test_no_terminal_needs_yes():
    run = Recorder()

    with pytest.raises(SystemExit, match="pass -y to set them up"):
        _init(run, tty=False)

    assert run.calls == []
    assert not plugin_home.home().is_symlink()


def test_no_agent_found_names_every_program():
    with pytest.raises(SystemExit) as exc:
        _init(which=lambda _: None)

    for program in ("claude", "codex", "gemini", "opencode", "amp", "agent", "agy"):
        assert program in str(exc.value)


@pytest.mark.parametrize(
    ("reply", "code"),
    [("n", 1), (EOFError, 1), (KeyboardInterrupt, 130)],
    ids=["no", "ctrl-d", "ctrl-c"],
)
def test_answering_no_runs_nothing(reply, code):
    run = Recorder()

    with pytest.raises(SystemExit) if code == 130 else nullcontext() as stopped:
        assert _init(run, answers=(reply,)) == code
    if stopped:
        assert stopped.value.code == code

    assert run.calls == []
    assert not plugin_home.home().is_symlink()


@pytest.mark.parametrize("install_fails", [True, False], ids=["install-fails", "install-works"])
def test_the_old_setup_goes_only_once_the_install_works(capsys, install_fails):
    old = _github_install_and_old_skills()
    failing = {("claude", "plugin", "install", "kraft@kraft-local"): (1, "", "boom")}
    run = Recorder(failing if install_fails else {})

    assert _init(run) == (1 if install_fails else 0)

    uninstall = ["claude", "plugin", "uninstall", "kraft@kraft"]
    assert (uninstall in run.calls) is not install_fails
    assert old.is_dir() is install_fails
    if install_fails:
        out = capsys.readouterr().out
        assert "boom" in out
        assert "claude plugin install kraft@kraft-local" in out


@pytest.mark.parametrize(
    "reply", [KeyboardInterrupt, "y", "n", ""], ids=["ctrl-c", "yes", "no", "blank"]
)
def test_a_steps_own_question(tmp_path, reply):
    """Moving off a home that still exists defaults to no. Ctrl-C means stop:
    nothing after the question runs, uninstalls included."""
    old = _github_install_and_old_skills()
    other = tmp_path / "real-home" / "plugins"
    other.mkdir(parents=True)
    known = Path.home() / ".claude" / "plugins" / "known_marketplaces.json"
    known.write_text(
        json.dumps(
            {
                "kraft-local": {"source": {"path": str(other)}},
                "kraft": {"source": {"source": "github", "repo": "itsOmidKarami/kraft"}},
            }
        )
    )
    run = Recorder()

    if reply is KeyboardInterrupt:
        with pytest.raises(SystemExit) as stopped:
            _init(run, answers=("y", reply))
        assert stopped.value.code == 130
    else:
        assert _init(run, answers=("y", reply)) == 0

    moved = reply == "y"
    add = ["claude", "plugin", "marketplace", "add", str(plugin_home.home())]
    assert (add in run.calls) is moved
    assert (["claude", "plugin", "install", "kraft@kraft-local"] in run.calls) is moved
    assert old.is_dir() is not moved


@pytest.mark.parametrize("harness", ["claude", "gemini"])
def test_yes_skips_the_repoint_question(tmp_path, harness):
    other = tmp_path / "real-home" / "plugins"
    (other / "kraft").mkdir(parents=True)
    if harness == "claude":
        known = Path.home() / ".claude" / "plugins" / "known_marketplaces.json"
        known.parent.mkdir(parents=True)
        known.write_text(json.dumps({"kraft-local": {"source": {"path": str(other)}}}))
    else:
        install = Path.home() / ".gemini" / "extensions" / "kraft"
        install.mkdir(parents=True)
        (install / ".gemini-extension-install.json").write_text(
            json.dumps({"source": str(other / "kraft"), "type": "link"})
        )
    run = Recorder()

    assert _init(run, which={harness: f"/usr/bin/{harness}"}.get, answers=(), assume_yes=True) == 0

    assert plugin_home.home().is_symlink()
    if harness == "claude":
        assert not any(call[:3] == ["claude", "plugin", "marketplace"] for call in run.calls)
        # Installing would take the plugins from the other home the marketplace kept.
        assert ["claude", "plugin", "install", "kraft@kraft-local"] not in run.calls
    else:
        # Each extension is linked on its own: kraft-lite's has no other home to keep.
        assert not any(call[:3] == ["gemini", "extensions", "uninstall"] for call in run.calls)
        lite = ["gemini", "extensions", "link", f"{plugin_home.home()}/kraft-lite", "--consent"]
        assert lite in run.calls


def test_printed_steps_come_last(capsys):
    which = {"claude": "/usr/bin/claude", "agent": "/usr/bin/agent"}.get

    assert _init(which=which) == 0

    out = capsys.readouterr().out
    tail = out[out.index("Do these yourself:") :]
    assert "Cursor:" in tail
    assert "install kraft-lite@kraft-local" not in tail
    assert out.index("install kraft-lite@kraft-local") < out.index("Do these yourself:")


def test_repo_scope_prints_each_path_written(tmp_path, capsys):
    assert init.install(True, cwd=tmp_path) == 0

    assert f"kraft: wrote {tmp_path / '.mcp.json'}" in capsys.readouterr().out


def test_a_change_that_cannot_apply_fails_its_agent(monkeypatch, capsys):
    def apply():
        raise ValueError("opencode.json is no longer plain JSON; left as it is")

    broken = agent_setup.Action("list the skills", apply=apply, on_failure="put it back")
    monkeypatch.setattr(agent_setup, "actions", lambda *_args, **_kw: [broken])

    assert _init() == 1

    out = capsys.readouterr().out
    assert "no longer plain JSON" in out
    assert "put it back" in out, "how to restore the old setup"


CHANNEL_ADD = ["claude", "mcp", "add", "--scope", "user", "kraft-channel", "--"]
CHANNEL_ADD += ["kraft", "agent", "channel"]


@pytest.mark.parametrize(
    ("registered", "fails", "code"),
    [
        pytest.param(False, False, 0, id="registers"),
        pytest.param(True, False, 0, id="already-registered"),
        pytest.param(False, True, 1, id="refused"),
    ],
)
def test_channel_registers_kraft_channel_with_claude_code(capsys, registered, fails, code):
    if registered:
        servers = {"kraft-channel": {"command": "kraft", "args": ["agent", "channel"]}}
        (Path.home() / ".claude.json").write_text(json.dumps({"mcpServers": servers}))
    run = Recorder({tuple(CHANNEL_ADD): (1, "", "boom")} if fails else {})

    assert _init(run, channel=True) == code

    assert (CHANNEL_ADD in run.calls) is not registered
    out = capsys.readouterr().out
    assert ("kraft-channel is registered" in out) is registered
    if fails:
        assert f"kraft: failed: {' '.join(CHANNEL_ADD)}" in out


def test_channel_without_claude_code_is_refused():
    run = Recorder()

    with pytest.raises(SystemExit, match="a channel is Claude Code's"):
        _init(run, which={"codex": "/usr/bin/codex"}.get, channel=True)

    assert run.calls == []


def test_no_channel_leaves_it_unregistered():
    run = Recorder()

    assert _init(run) == 0

    assert not any("kraft-channel" in call for call in run.calls)
