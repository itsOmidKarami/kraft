"""The chain-review skill: what it tells the agent that writes a
`chain_revision` change set (Kraft-oydes). Its examples are held to the parser
that reads the agent's output, so the two cannot drift apart."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from kraft.templates import revision

SKILLS = Path(__file__).resolve().parents[2] / "src" / "kraft" / "skills"


@pytest.fixture(scope="module")
def text() -> str:
    return (SKILLS / "chain-review" / "SKILL.md").read_text()


def _examples(text: str) -> list[str]:
    return re.findall(r"^```json\n(.*?)\n```$", text, re.DOTALL | re.MULTILINE)


def test_the_skill_exists_and_has_frontmatter(text):
    assert text.startswith("---\n")
    head = text.split("---", 2)[1]
    assert "name: chain-review" in head
    assert "description:" in head


def test_its_no_change_example_is_the_empty_change_set_kraft_accepts(text):
    no_change = _examples(text)[-1]

    changes = revision.parse(f"---\nwork_item_ids: [w1]\n---\n```json\n{no_change}\n```\n")

    assert changes.empty


def test_its_full_example_uses_exactly_the_keys_kraft_reads(text):
    full = json.loads(_examples(text)[0])

    # `slice` and `unslice` are Kraft's own entries; the agent never writes them.
    assert set(full) == set(revision.ChangeSet.model_fields) - {"slice", "unslice"}
    assert set(full["skip"][0]) == set(revision.Skip.model_fields)
    assert set(full["add"][0]) == set(revision.Add.model_fields)


def test_it_names_every_override_value_kraft_accepts_and_no_other(text):
    bullet = text[text.index("- **`overrides`**") : text.index("| Evidence")]
    named = set(re.findall(r"`([a-z_]+)`", bullet)) - {"overrides", "rationale"}

    assert named == set(revision.Override.model_fields) - {"evidence"}


def test_it_keeps_the_change_nothing_and_tail_only_rules(text):
    assert "## The default is to change nothing" in text
    assert "## The hard rule: only the tail" in text
    assert "**A gate never changes.**" in text


def test_it_speaks_no_legacy_chain_format(text):
    for legacy in (
        "hook_point",
        "registry",
        "revised_chain_nodes",
        "gate_after",
        "proposed_node_overrides",
        "chain_finalized",
    ):
        assert legacy not in text, legacy


def test_gate_review_guidance_covers_a_chain_revision_gate():
    guidance = (SKILLS / "gate-review" / "SKILL.md").read_text()

    assert "**A gate about a chain revision**" in guidance


def test_gate_review_guidance_checks_a_plan_against_the_code_and_not_only_its_spec():
    """A plan that matches its spec can still name code that isn't there."""
    guidance = " ".join((SKILLS / "gate-review" / "SKILL.md").read_text().split())
    plan = guidance.split("**A gate about a plan**", 1)[1].split("- **A gate", 1)[0]

    assert "Open what each step relies on" in plan
    assert "A claim the code contradicts is a reject: name the file and line" in plan
    assert "Code the plan itself is about to add isn't a false claim" in plan


def test_gate_review_guidance_has_a_checks_first_section_that_passes_and_never_edits():
    """It must agree with `gate_review._CHECKS_FIRST_PROMPT`: reject or `pass`,
    `pass` when unsure, and no edit. Mutate: drop the section, and this fails.
    The `undecided` rule before it is a decider's, and sends this reviewer on."""
    guidance = (SKILLS / "gate-review" / "SKILL.md").read_text()
    before, section = guidance.split("## When you check first", 1)
    section = section.split("\n## ", 1)[0]

    assert '"When you check first"' in before.split("## The default is `undecided`", 1)[1]

    assert "`pass`" in section and "`reject`" in section
    assert "Never edit" in section
    assert "`fixed`" not in section
