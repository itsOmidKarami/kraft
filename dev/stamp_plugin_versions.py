"""Write the release version into every plugin manifest.

Every manifest moves together: one release, one version, in each file.

Usage: python3 dev/stamp_plugin_versions.py <version>   # no leading v
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]

#: Every manifest a release stamps. The caller passes a version and nothing
#: else, so this list is the script's own knowledge -- a plugin added to
#: `plugins/` without a line here keeps whatever version it was committed with.
MANIFESTS = (
    _ROOT / "plugins" / "kraft" / ".claude-plugin" / "plugin.json",
    _ROOT / "plugins" / "kraft-lite" / ".claude-plugin" / "plugin.json",
    _ROOT / "plugins" / "kraft" / ".cursor-plugin" / "plugin.json",
    _ROOT / "plugins" / "kraft-lite" / ".cursor-plugin" / "plugin.json",
    # Gemini CLI's extension manifest. Antigravity's `plugins/kraft-lite/plugin.json`
    # is not here: its schema has no `version` and refuses a key it does not list.
    _ROOT / "plugins" / "kraft" / "gemini-extension.json",
    _ROOT / "plugins" / "kraft-lite" / "gemini-extension.json",
    # The VS Code extension ships in the same release at the same version.
    _ROOT / "vscode" / "package.json",
    # Its lockfile repeats the version; unstamped, it fell a release behind.
    _ROOT / "vscode" / "package-lock.json",
    # The MCP registry entry: `mcp-publisher publish` reads it, and its package
    # version must name a release that is on PyPI.
    _ROOT / "server.json",
    # Herdr's plugin manifest is TOML and requires a `version`.
    _ROOT / "plugins" / "herdr" / "herdr-plugin.toml",
)

_VERSION = re.compile(r"\d+\.\d+\.\d+")
_TOML_VERSION = re.compile(r'^version = "[^"]*"', re.MULTILINE)


def stamp(version: str, manifests=MANIFESTS) -> None:
    """Set `version` in each manifest, leaving every other field alone.

    Validates before writing anything: a half-stamped pair is a marketplace
    where one plugin claims a release the other does not.
    """
    if not _VERSION.fullmatch(version):
        raise ValueError(f"{version!r} is not a bare X.Y.Z version (strip the leading v)")
    for path in manifests:
        if path.suffix == ".toml":
            # Not parsed and rewritten: only the one top-level line moves, so
            # comments and key order survive. `[[tables]]` come after it.
            text, count = _TOML_VERSION.subn(f'version = "{version}"', path.read_text(), count=1)
            if not count:
                raise ValueError(f'{path} has no top-level `version = "..."` line')
            path.write_text(text)
            continue
        blob = json.loads(path.read_text())
        blob["version"] = version
        # A package-lock.json says it twice: at the top, and for the root
        # package under `packages[""]`.
        packages = blob.get("packages", {})
        if isinstance(packages, dict) and "" in packages:
            packages[""]["version"] = version
        # server.json says it again for each package it publishes.
        if isinstance(packages, list):
            for package in packages:
                package["version"] = version
        path.write_text(json.dumps(blob, indent=2) + "\n")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    stamp(sys.argv[1])
    for manifest in MANIFESTS:
        print(f"stamped {manifest.relative_to(_ROOT)} at {sys.argv[1]}")
