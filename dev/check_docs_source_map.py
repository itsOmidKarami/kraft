"""Fail if the docs' Source map names a path that doesn't exist, or leaves a package out.

The contributor page `docsite/content/6.project/6.source-map.md` lists what each part of
`src/kraft/` holds, in the tables under its "Module map" heading. Nothing else ties those
tables to the tree, so a renamed module or a new package would leave them wrong.

Reads the first column of every table under "Module map" (not "Where to change things", which
names paths outside `src/kraft/` too). Each code span there is a path under `src/kraft/`: a
file (`doctor.py`, `worker/bin/kraft`), a folder (`store/`) or a glob (`harnesses/*.yaml`). It
fails if one matches no tracked file. It also fails if a package, a folder directly under
`src/kraft/` with tracked files, has no row that names it or a path inside it. A folder only a
build leaves behind (`_bundled/`) has no tracked files, so it is not a package here.

Run directly: `uv run python dev/check_docs_source_map.py`. Exits 1 on any finding.
"""

from __future__ import annotations

import fnmatch
import re
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

ROOT = Path(__file__).parent.parent
PAGE = ROOT / "docsite" / "content" / "6.project" / "6.source-map.md"
SRC = "src/kraft"

_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
_CODE = re.compile(r"`([^`]+)`")
_SEPARATOR = re.compile(r"^\|[\s:|-]+\|$")


def module_map_paths(text: str) -> list[tuple[int, str]]:
    """The paths in the first column of the tables under "Module map", with their line numbers."""
    found = []
    level = 0  # the level of the "Module map" heading while we are under it, else 0
    for number, line in enumerate(text.splitlines(), 1):
        heading = _HEADING.match(line)
        if heading:
            depth = len(heading.group(1))
            if heading.group(2) == "Module map":
                level = depth
            elif level and depth <= level:
                level = 0
            continue
        if not level or not line.startswith("|") or _SEPARATOR.match(line.strip()):
            continue
        first = line.strip().strip("|").split("|")[0]
        found.extend((number, path) for path in _CODE.findall(first))
    return found


def _matches(path: str, files: Iterable[str]) -> bool:
    if path.endswith("/"):
        return any(name.startswith(path) for name in files)
    if any(char in path for char in "*?["):
        return any(fnmatch.fnmatchcase(name, path) for name in files)
    return path in files


def problems(text: str, files: Iterable[str]) -> list[str]:
    """`files` are the tracked files under `src/kraft/`, relative to it."""
    files = sorted(files)
    paths = module_map_paths(text)
    found = [
        f"{PAGE.name}:{number}: `{path}` is in the Module map but matches no tracked file "
        f"under {SRC}/"
        for number, path in paths
        if not _matches(path, files)
    ]
    named = {path.split("/")[0] for _, path in paths if "/" in path}
    packages = sorted({name.split("/")[0] for name in files if "/" in name})
    found.extend(
        f"{PAGE.name}: the package {SRC}/{package}/ has no row in the Module map"
        for package in packages
        if package not in named
    )
    return found


def tracked(root: Path = ROOT) -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z", "--", SRC],
        cwd=root,
        capture_output=True,
        check=True,
        text=True,
    ).stdout
    prefix = f"{SRC}/"
    return [name.removeprefix(prefix) for name in out.split("\0") if name.startswith(prefix)]


def main() -> int:
    found = problems(PAGE.read_text(encoding="utf-8"), tracked())
    for problem in found:
        print(problem)
    if found:
        print(f"{len(found)} problem(s) in the docs' Source map", file=sys.stderr)
        return 1
    print("ok: every Module map path exists and every package has a row")
    return 0


if __name__ == "__main__":
    sys.exit(main())
