"""`kraft.plugin_home`: the copy of Kraft's plugins agents load from."""

from __future__ import annotations

import fcntl
import json
import os
import shutil
from pathlib import Path

import pytest

from kraft import paths, plugin_home


def _manifest(path: Path, **extra) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"name": path.parents[1].name, "version": "1.0.0", **extra}))


@pytest.fixture
def source(tmp_path, monkeypatch) -> Path:
    """Both plugins as a checkout holds them, test and cache folders included."""
    root = tmp_path / "src-plugins"
    for name in plugin_home.PLUGINS:
        plugin = root / name
        _manifest(plugin / ".claude-plugin" / "plugin.json")
        (plugin / "skills" / "board").mkdir(parents=True)
        (plugin / "skills" / "board" / "SKILL.md").write_text(f"---\nname: board\n---\n{name}\n")
        (plugin / "tests").mkdir()
        (plugin / "tests" / "test_x.py").write_text("")
        (plugin / "__pycache__").mkdir()
    (root / "kraft" / ".mcp.json").write_text('{"mcpServers": {"kraft": {"command": "kraft"}}}')
    (root / "kraft-lite" / "gemini-extension.json").write_text(
        json.dumps({"name": "kraft-lite", "version": "1.0.0"})
    )
    monkeypatch.setattr(plugin_home, "source", lambda: root)
    return root


def _generations() -> list[Path]:
    home = plugin_home.home()
    return sorted(p for p in home.parent.glob("plugins.*") if p.is_dir() and not p.is_symlink())


def test_refresh_copies_both_plugins_and_a_marketplace(source):
    home = plugin_home.refresh("1.2.3")

    assert home == plugin_home.home() and home.is_symlink() and home.is_absolute()
    assert (home / "kraft" / ".mcp.json").is_file()
    assert (home / "kraft-lite" / "skills" / "board" / "SKILL.md").is_file()
    assert not list(home.rglob("tests")) and not list(home.rglob("__pycache__"))
    market = json.loads((home / ".claude-plugin" / "marketplace.json").read_text())
    assert market["name"] == "kraft-local"
    assert [p["name"] for p in market["plugins"]] == ["kraft", "kraft-lite"]
    assert [p["source"] for p in market["plugins"]] == ["./kraft", "./kraft-lite"]


def test_refresh_stamps_the_running_version(source):
    plugin_home.refresh("9.9.9")

    assert plugin_home.installed_version() == "9.9.9"
    gemini = plugin_home.home() / "kraft-lite" / "gemini-extension.json"
    assert json.loads(gemini.read_text())["version"] == "9.9.9"
    assert (
        json.loads((source / "kraft-lite" / "gemini-extension.json").read_text())["version"]
        == "1.0.0"
    ), "the source is never stamped"


def test_refresh_keeps_one_previous_folder(source):
    # A refresh killed between its temp link and the swap leaves one behind.
    paths.kraft_home().mkdir(parents=True, exist_ok=True)
    (paths.kraft_home() / ".plugins-plugins.crashed").symlink_to("plugins.crashed")
    # What refresh's own refusal tells a person to do with a real `plugins` directory.
    mine = paths.kraft_home() / "plugins.bak" / "notes.txt"
    mine.parent.mkdir()
    mine.write_text("mine")
    for version in ("1.0.0", "1.0.1", "1.0.2"):
        plugin_home.refresh(version)

    assert mine.read_text() == "mine"
    kept = [p for p in _generations() if p != mine.parent]
    assert len(kept) == 2
    assert plugin_home.home().resolve() in kept
    assert plugin_home.installed_version() == "1.0.2"
    assert not list(paths.kraft_home().glob(".plugins-*"))


@pytest.mark.parametrize("codex_home", [False, True], ids=["home", "CODEX_HOME"])
def test_refresh_keeps_the_folder_codex_recorded(source, tmp_path, monkeypatch, codex_home):
    """Codex reads the folder it recorded until `codex plugin add` runs again,
    so neither an `init` nor a server start may delete it."""
    if codex_home:
        monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    plugin_home.refresh("1.0.0")
    recorded = plugin_home.home().resolve()
    _codex_config(str(recorded), tmp_path / "codex" if codex_home else None)
    for version in ("1.0.1", "1.0.2", "1.0.3"):
        plugin_home.refresh(version)

    assert recorded.is_dir()
    assert len(_generations()) == 3


@pytest.mark.parametrize("error", [OSError, KeyboardInterrupt], ids=["disk", "ctrl-c"])
def test_an_interrupted_refresh_leaves_no_folder(source, monkeypatch, error):
    plugin_home.refresh("1.0.0")
    before = _generations()

    def copytree(*_args, **_kwargs):
        raise error("stopped")

    monkeypatch.setattr(plugin_home.shutil, "copytree", copytree)
    with pytest.raises(error):
        plugin_home.refresh("1.0.1")

    assert _generations() == before
    assert plugin_home.installed_version() == "1.0.0"


def test_refresh_never_leaves_plugins_missing(source, monkeypatch):
    """Every step that removes or swaps finds `plugins` resolving to a folder."""
    seen: list[bool] = []
    swaps: list[Path] = []
    real_rmtree, real_replace = shutil.rmtree, os.replace

    def rmtree(path, *args, **kwargs):
        seen.append(plugin_home.home().resolve().is_dir())
        return real_rmtree(path, *args, **kwargs)

    def replace(src, dst, *args, **kwargs):
        if Path(dst) == plugin_home.home():
            seen.append(plugin_home.home().resolve().is_dir())
            swaps.append(Path(dst))
        return real_replace(src, dst, *args, **kwargs)

    plugin_home.refresh("1.0.0")
    monkeypatch.setattr(plugin_home.shutil, "rmtree", rmtree)
    monkeypatch.setattr(plugin_home.os, "replace", replace)
    plugin_home.refresh("1.0.1")
    plugin_home.refresh("1.0.2")

    assert seen and all(seen)
    # Each refresh swaps the link in one step, never unlink-then-create.
    assert len(swaps) == 2


def test_refresh_holds_the_lock(source, monkeypatch):
    blocked: list[bool] = []
    real_copytree = shutil.copytree

    def copytree(*args, **kwargs):
        with open(paths.kraft_home() / "plugins.lock", "w") as fh:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                blocked.append(False)
            except BlockingIOError:
                blocked.append(True)
        return real_copytree(*args, **kwargs)

    monkeypatch.setattr(plugin_home.shutil, "copytree", copytree)
    plugin_home.refresh("1.0.0")

    assert blocked and all(blocked)  # copytree recurses: one entry per folder


def test_refresh_refuses_a_real_directory(source):
    real = plugin_home.home()
    real.mkdir(parents=True)
    (real / "mine.txt").write_text("keep me")

    with pytest.raises(plugin_home.PluginHomeError, match=str(real)):
        plugin_home.refresh("1.0.0")
    assert (real / "mine.txt").read_text() == "keep me" and not real.is_symlink()


def test_a_dangling_link_is_replaced(source):
    home = plugin_home.home()
    home.parent.mkdir(parents=True, exist_ok=True)
    home.symlink_to("plugins.gone")

    plugin_home.refresh("1.0.0")
    assert (home / "kraft" / ".mcp.json").is_file()


@pytest.mark.parametrize("linked", [False, True], ids=["plain-home", "home-through-a-symlink"])
def test_kraft_folder_recognises_this_homes_copy(source, tmp_path, monkeypatch, linked):
    if linked:
        real = tmp_path / "dotfiles" / "kraft"
        real.mkdir(parents=True)
        (tmp_path / "linked-home").symlink_to(real)
        monkeypatch.setenv("KRAFT_HOME", str(tmp_path / "linked-home"))
    plugin_home.refresh("1.0.0")
    previous = plugin_home.home().resolve()
    plugin_home.refresh("1.0.1")
    home = plugin_home.home()

    assert plugin_home.kraft_folder(str(home))
    assert plugin_home.kraft_folder(str(home.resolve()))
    assert plugin_home.kraft_folder(str(previous))
    assert not plugin_home.kraft_folder(str(tmp_path / "elsewhere" / "plugins"))


@pytest.mark.parametrize(
    ("checkout", "expected"),
    [(True, "checkout"), (False, "bundled")],
    ids=["checkout", "installed"],
)
def test_source_is_the_checkout_when_plugins_exists(tmp_path, monkeypatch, checkout, expected):
    """An installed Kraft has no `plugins/` beside it: only what the wheel ships.
    A checkout's own `plugins/` wins over a `_bundled/` that `just install` left
    behind and that goes stale."""
    paths_by_name = {"checkout": tmp_path / "plugins", "bundled": tmp_path / "_bundled" / "plugins"}
    if checkout:
        (paths_by_name["checkout"] / "kraft").mkdir(parents=True)
    monkeypatch.setattr(plugin_home, "CHECKOUT", paths_by_name["checkout"])
    monkeypatch.setattr(plugin_home, "BUNDLED_PLUGINS", paths_by_name["bundled"])
    assert plugin_home.source() == paths_by_name[expected]


def test_the_real_source_holds_the_skills():
    """This checkout resolves to its own plugins, with the real skills in them."""
    assert (plugin_home.source() / "kraft" / "skills" / "board" / "SKILL.md").is_file()
    assert (plugin_home.source() / "kraft-lite" / "kl.py").is_file()


def _codex_config(source_path: str | None, folder: Path | None = None) -> None:
    config = (folder or Path.home() / ".codex") / "config.toml"
    config.parent.mkdir(parents=True, exist_ok=True)
    lines = ['[plugins."kraft@kraft-local"]', "enabled = true"]
    if source_path is not None:
        lines = ["[marketplaces.kraft-local]", f'source = "{source_path}"', *lines]
    config.write_text("\n".join(lines) + "\n")


@pytest.mark.parametrize(
    ("where", "before", "hint"),
    [
        ("here", "1.0.0", True),
        ("here", "2.0.0", False),
        ("elsewhere", "1.0.0", False),
        ("none", "1.0.0", False),
    ],
    ids=["this-home-changed", "unchanged", "another-home", "no-codex"],
)
def test_start_hints_codex_after_a_version_change(source, tmp_path, where, before, hint):
    plugin_home.refresh("2.0.0")
    if where == "here":
        _codex_config(str(plugin_home.home().resolve()))
    elif where == "elsewhere":
        _codex_config(str(tmp_path / "other" / "plugins.x"))
    assert plugin_home.codex_needs_refresh(before, "2.0.0") is hint
