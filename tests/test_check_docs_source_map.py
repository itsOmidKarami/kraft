"""`dev/check_docs_source_map.py`: the docs' Module map names only real paths, and every package.

CI's lint job runs it over `docsite/content/6.project/6.source-map.md`. These pin each rule, so
a loosened one cannot turn that step into a pass that checks nothing.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[1] / "dev" / "check_docs_source_map.py"

AFTER = "## Workspace members\n\n| Seen | By |\n|---|---|\n| x | `gone.py` |\n"
FILES = [
    "doctor.py",
    "store/_common.py",
    "harnesses/claude.yaml",
    "worker/bin/kraft",
    "worker/env.py",
]
ROWS = (
    "| `doctor.py` | Doctor. |\n"
    "| `store/` | Queries. |\n"
    "| `harnesses/*.yaml` | Harnesses. |\n"
    "| `worker/env.py`, `worker/bin/kraft` | A worker. |\n"
)


@pytest.fixture(scope="module")
def cs():
    spec = importlib.util.spec_from_file_location("_dev_check_docs_source_map", _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _page(rows: str = ROWS, before: str = "", after: str = "") -> str:
    return (
        "## Where to change things\n\n| To | Change |\n|---|---|\n"
        f"{before}\n"
        "## Module map\n\n### Serving\n\n| Path | What it does |\n|---|---|\n"
        f"{rows}\n"
        f"{after}"
    )


@pytest.mark.parametrize(
    ("page", "files"),
    [
        (_page(), FILES),
        (_page(before="| Add a page | `docs/ci.md` and `frontend/src/ng/` |\n"), FILES),
        (_page(after=AFTER), FILES),
        (_page(rows=ROWS + "| `index/` | Search. |\n"), [*FILES, "index/__init__.py"]),
    ],
    ids=[
        "every-kind-of-path",
        "where-to-change-things-is-not-read",
        "a-table-after-the-module-map-is-not-read",
        "a-folder-with-a-tracked-file",
    ],
)
def test_a_true_module_map_passes(cs, page, files):
    assert cs.problems(page, files) == []


@pytest.mark.parametrize(
    ("rows", "files", "names"),
    [
        (ROWS + "| `gone.py` | Gone. |\n", FILES, "`gone.py`"),
        (ROWS + "| `drafts/` | Drafts. |\n", FILES, "`drafts/`"),
        (ROWS + "| `skills/*.md` | Skills. |\n", FILES, "`skills/*.md`"),
        (ROWS + "| `doctor.py`, `apply.py` | Two. |\n", FILES, "`apply.py`"),
        (ROWS, [*FILES, "vocab/__init__.py"], "the package src/kraft/vocab/"),
    ],
    ids=[
        "a-file-that-does-not-exist",
        "a-folder-with-no-tracked-file",
        "a-glob-that-matches-nothing",
        "the-second-path-of-a-cell",
        "a-package-with-no-row",
    ],
)
def test_a_wrong_module_map_is_reported(cs, rows, files, names):
    problems = cs.problems(_page(rows=rows), files)
    assert len(problems) == 1
    assert names in problems[0]


def test_the_report_names_the_line(cs):
    problems = cs.problems(_page(rows="| `gone.py` | Gone. |\n" + ROWS), FILES)
    assert problems[0].startswith("6.source-map.md:12: ")


def test_the_docs_pass(cs):
    assert cs.problems(cs.PAGE.read_text(encoding="utf-8"), cs.tracked()) == []
