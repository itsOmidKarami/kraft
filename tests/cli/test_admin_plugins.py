"""A server start refreshes `$KRAFT_HOME/plugins` (`cli.admin.prepare_home`)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from kraft import plugin_home
from kraft.cli import admin

REPO_CONFIG = Path(__file__).resolve().parents[2] / "config"


def _home(tmp_path, monkeypatch) -> Path:
    config = tmp_path / "home" / "config"
    shutil.copytree(REPO_CONFIG, config)
    monkeypatch.setenv("KRAFT_CONFIG_DIR", str(config))
    monkeypatch.setenv("KRAFT_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


def test_a_start_writes_the_plugin_copy(tmp_path, monkeypatch):
    home = _home(tmp_path, monkeypatch)

    admin.prepare_home()

    assert (home / "plugins").is_symlink()
    assert (home / "plugins" / "kraft" / "skills" / "board" / "SKILL.md").is_file()


def test_a_start_only_warns_when_the_copy_cant_be_written(tmp_path, monkeypatch, capsys):
    home = _home(tmp_path, monkeypatch)
    (home / "plugins").mkdir(parents=True)

    admin.prepare_home()

    assert "could not refresh the agent plugins" in capsys.readouterr().err
    assert not (home / "plugins").is_symlink()


def test_a_start_hints_codex_when_its_copy_is_stale(tmp_path, monkeypatch, capsys):
    _home(tmp_path, monkeypatch)
    monkeypatch.setattr(plugin_home, "codex_needs_refresh", lambda before, after: True)

    admin.prepare_home()

    assert "kraft admin init --agent codex" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("checkout", "rewritten"),
    [(False, False), (True, True)],
    ids=["installed-same-version-kept", "checkout-always-rewritten"],
)
def test_a_start_keeps_an_installed_copy_of_the_same_version(
    tmp_path, monkeypatch, checkout, rewritten
):
    """An installed Kraft's plugins change only with its version, and Codex
    records the folder a refresh replaces: a start at the same version leaves
    the copy alone. A checkout's files change between commits, so it rewrites."""
    home = _home(tmp_path, monkeypatch)
    admin.prepare_home()
    first = (home / "plugins").resolve()
    if not checkout:
        monkeypatch.setattr(plugin_home, "CHECKOUT", tmp_path / "no-checkout")
        # What an installed Kraft has: no checkout, only the copy the wheel ships.
        monkeypatch.setattr(plugin_home, "BUNDLED_PLUGINS", REPO_CONFIG.parent / "plugins")

    admin.prepare_home()

    assert ((home / "plugins").resolve() != first) is rewritten
