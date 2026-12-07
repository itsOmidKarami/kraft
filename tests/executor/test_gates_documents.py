"""Which document a gate is about: the item's `docs/` copy, else the one an
older run left in its worktree's `.engineering/` (spec "Item files and IDs",
part 2). `test_gates.py` is over its line budget, so this is its own file."""

from __future__ import annotations

import pytest
from support.harness import write

from kraft import events, item_paths
from kraft.executor import gates

#: A node that writes the spec, and the gate that decides it.
_CHAIN = [
    {
        "id": "spec",
        "kind": "exec",
        "tasks": [
            {"id": "write", "kind": "agent", "harness": "fake", "prompt": "p", "produces": "spec"}
        ],
    },
    {"id": "spec_approval", "kind": "gate", "artifact": "spec"},
]


@pytest.mark.parametrize(
    ("written", "name"),
    [
        (["items/{w}/docs/spec.md", ".engineering/specs/{w}.md"], "items/{w}/docs/spec.md"),
        ([".engineering/specs/{w}.md"], ".engineering/specs/{w}.md"),
        ([], None),
    ],
    ids=["new-place", "older-worktree", "nothing-yet"],
)
async def test_the_gate_names_the_document_where_it_is(item_on, run_dirs, written, name):
    it = await item_on(_CHAIN, "spec_approval")
    for each in written:
        rel = each.format(w=it.id)
        write(*item_paths.locate(run_dirs, it.id, rel), "# spec\n")

    want = name.format(w=it.id) if name else None
    assert gates.gate_artifact(run_dirs, it.row(), "spec_approval") == want


_RESOLVED = {"node_id": "draft_merge_request", "files": ["calc.py"], "lent": True}


@pytest.mark.parametrize(
    ("history", "flagged"),
    [
        ([("gate_approved", {"gate": "spec_approval", "by": "human"}), _RESOLVED], True),
        ([_RESOLVED, ("gate_approved", {"gate": "spec_approval", "by": "human"})], False),
        ([_RESOLVED, ("gate_approved", {"gate": "spec_approval", "by": "agent"})], True),
        ([], False),
    ],
    ids=[
        "resolved-since-a-persons-approval",
        "a-person-approved-since",
        "only-an-agent-approved-since",
        "nothing-resolved",
    ],
)
async def test_the_final_review_names_a_conflict_no_approval_covers(
    item_on, run_dirs, history, flagged
):
    """Kraft-1l7se: a resolved rebase conflict since a person last approved a
    gate is named at the top of the final review's document, replacing the
    section an earlier request wrote; with none, an old one is removed."""
    it = await item_on(_CHAIN, "spec_approval")
    name = item_paths.document_name(it.id, "spec")
    stale = f"{gates._RESOLVED_OPEN}\n> old\n{gates._RESOLVED_CLOSE}\n\n"
    write(*item_paths.locate(run_dirs, it.id, name), stale + "# brief\n")
    for each in history:
        kind, payload = each if isinstance(each, tuple) else ("rebase_conflict_resolved", each)
        await it.database.write(lambda c, k=kind, p=payload: events.append(c, it.id, k, p))

    gates.flag_resolved_conflicts(it.database, run_dirs, it.id, "spec")

    text = item_paths.read_document(run_dirs, it.id, name)
    assert text.endswith("# brief\n") and "> old" not in text
    assert text.startswith(gates._RESOLVED_OPEN) == flagged
    if flagged:
        assert "node `draft_merge_request`, by the library's resolver" in text
        assert "`calc.py`" in text
