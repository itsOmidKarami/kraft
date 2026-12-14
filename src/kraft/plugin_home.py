"""The copy of Kraft's agent plugins that `kraft admin init` points agents at.

`$KRAFT_HOME/plugins` holds `kraft` and `kraft-lite` exactly as this Kraft
ships them, stamped with its version, beside a `marketplace.json` named
`kraft-local`. Claude Code, Gemini CLI and OpenCode read it in place, so
rewriting it at the first server start after an upgrade (`cli.admin`) is how
an update reaches them. Codex keeps
its own copy per version, which `codex_needs_refresh` notices.

`plugins` is a symlink to a `plugins.*` folder beside it, switched with
`os.replace`, so an agent reading it never finds it missing or half written.
"""

from __future__ import annotations

import fcntl
import json
import os
import shutil
import tempfile
import time
import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
from importlib import metadata
from pathlib import Path

from kraft import paths

PLUGINS: tuple[str, str] = ("kraft", "kraft-lite")
MARKETPLACE = "kraft-local"

#: A checkout keeps the plugins at the repo root; under `uv tool install` this
#: is `lib/python3.x/plugins`, which does not exist.
CHECKOUT = Path(__file__).resolve().parents[2] / "plugins"
#: What `just bundle` copies into the wheel.
BUNDLED_PLUGINS = paths.BUNDLED / "plugins"

_MANIFESTS = (".claude-plugin/plugin.json", ".cursor-plugin/plugin.json", "gemini-extension.json")
_IGNORE = shutil.ignore_patterns(
    "tests", "evals", "__pycache__", ".pytest_cache", ".ruff_cache", ".gitignore"
)
_LOCK_WAIT_S = 30


class PluginHomeError(RuntimeError):
    """The plugin copy can't be written: a real directory sits where its link goes."""


def source() -> Path:
    """A checkout's own `plugins/` first: its gitignored `_bundled/` is whatever
    the last `just install` left, and goes stale."""
    return CHECKOUT if (CHECKOUT / "kraft").is_dir() else BUNDLED_PLUGINS


def home() -> Path:
    """The path agents are given: the link, never the folder it points at."""
    return (paths.kraft_home() / "plugins").absolute()


def kraft_folder(path: str) -> bool:
    """Whether `path` is this home's copy, however an agent recorded it: the
    link, or a `plugins.*` folder beside it (Codex records the resolved one)."""
    here = home()
    found = Path(os.path.realpath(path))
    return found == Path(os.path.realpath(here)) or (
        found.parent == Path(os.path.realpath(here.parent)) and found.name.startswith("plugins.")
    )


def codex_config() -> dict:
    """Codex's `config.toml`, from `$CODEX_HOME` as Codex itself reads it."""
    folder = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    try:
        config = tomllib.loads((folder / "config.toml").read_text())
    except (OSError, ValueError):
        return {}
    return config if isinstance(config, dict) else {}


def codex_source() -> str:
    """The folder Codex recorded for `kraft-local`, or ''."""
    markets = codex_config().get("marketplaces")
    market = markets.get(MARKETPLACE) if isinstance(markets, dict) else None
    source = market.get("source") if isinstance(market, dict) else None
    return source if isinstance(source, str) else ""


def installed_version() -> str | None:
    try:
        return json.loads((home() / "kraft" / ".claude-plugin" / "plugin.json").read_text())[
            "version"
        ]
    except (OSError, ValueError, KeyError):
        return None


def running_version() -> str:
    try:
        return metadata.version("kraft-sdlc")
    except metadata.PackageNotFoundError:
        return "0.0.0"


@contextmanager
def _locked(lock: Path) -> Iterator[None]:
    """`addons.update.write_lock`'s pattern: a server start and an `init` take
    turns rather than swap the link under each other."""
    with open(lock, "w") as fh:
        deadline = time.monotonic() + _LOCK_WAIT_S
        while True:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise PluginHomeError(f"{lock} is held by another refresh") from None
                time.sleep(0.05)
        yield


def _stamp(folder: Path, version: str) -> None:
    for plugin in PLUGINS:
        for rel in _MANIFESTS:
            path = folder / plugin / rel
            if not path.is_file():
                continue
            manifest = json.loads(path.read_text())
            if "version" in manifest:
                manifest["version"] = version
                path.write_text(json.dumps(manifest, indent=2) + "\n")


def _marketplace(folder: Path) -> None:
    path = folder / ".claude-plugin" / "marketplace.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    market = {
        "name": MARKETPLACE,
        "owner": {"name": "Kraft"},
        "plugins": [{"name": p, "source": f"./{p}"} for p in PLUGINS],
    }
    path.write_text(json.dumps(market, indent=2) + "\n")


def refresh(version: str | None = None) -> Path:
    """Write this Kraft's plugins to a new `plugins.*` folder and point
    `plugins` at it. The folder it replaces stays until the next refresh, and
    the one Codex recorded until Codex is pointed elsewhere, so an agent that
    resolved the link keeps working."""
    link = home()
    if link.exists() and not link.is_symlink():
        raise PluginHomeError(
            f"{link} is a directory, not Kraft's link; move it out of {link.parent}"
        )
    link.parent.mkdir(parents=True, exist_ok=True)
    with _locked(link.parent / "plugins.lock"):
        previous = link.resolve() if link.is_symlink() else None
        # Codex reads the folder it recorded until `codex plugin add` runs again.
        codex = codex_source()
        new = Path(tempfile.mkdtemp(prefix="plugins.", dir=link.parent))
        temp = link.parent / f".plugins-{new.name}"
        try:
            # First, so a refresh killed outright leaves a folder the next one deletes.
            _marketplace(new)
            for plugin in PLUGINS:
                shutil.copytree(source() / plugin, new / plugin, ignore=_IGNORE)
            _stamp(new, version or running_version())
            new.chmod(0o755)
            os.symlink(new.name, temp)
        except BaseException:
            shutil.rmtree(new, ignore_errors=True)
            temp.unlink(missing_ok=True)
            raise
        try:
            os.replace(temp, link)
        except OSError:
            # Only a swap that failed: a signal raised once it is done must not
            # delete the folder `plugins` now names.
            shutil.rmtree(new, ignore_errors=True)
            temp.unlink(missing_ok=True)
            raise
        keep = {os.path.realpath(k) for k in (new, previous, codex) if k}
        for old in link.parent.glob("plugins.*"):
            if old.is_symlink() or os.path.realpath(old) in keep or not _written_here(old):
                continue
            shutil.rmtree(old, ignore_errors=True)
        # A refresh killed between its temp link and the swap leaves one.
        for stale in link.parent.glob(".plugins-*"):
            if stale.is_symlink():
                stale.unlink(missing_ok=True)
    return link


def _written_here(folder: Path) -> bool:
    """A folder `refresh` wrote, by the marketplace it generates: a
    `plugins.bak` the person made beside it is never deleted."""
    try:
        market = json.loads((folder / ".claude-plugin" / "marketplace.json").read_text())
    except (OSError, ValueError):
        return False
    return isinstance(market, dict) and market.get("name") == MARKETPLACE


def codex_needs_refresh(before: str | None, after: str) -> bool:
    """True when Codex has this home's plugins installed and they changed
    version: Codex keeps its own copy, refreshed only by `codex plugin add`."""
    if before == after:
        return False
    plugins = codex_config().get("plugins")
    plugins = plugins if isinstance(plugins, dict) else {}
    enabled = any(
        isinstance(entry, dict) and entry.get("enabled")
        for entry in (plugins.get(f"{p}@{MARKETPLACE}") for p in PLUGINS)
    )
    source_path = codex_source()
    return bool(enabled and source_path and kraft_folder(source_path))
