"""`kraft.identity`: the `X-Kraft-Agent` header and harness slugs."""

from __future__ import annotations

import re

import pytest

from kraft import identity
from kraft.identity import AgentIdentity


@pytest.mark.parametrize(
    ("label", "want"),
    [
        ("claude-code", "claude-code"),
        ("Claude Code", "claude-code"),
        ("Cursor", "cursor"),
        ("My Client/1.0 (beta)", "my-client-1-0-beta"),
        ("x; name=evil\r\n", "x-name-evil"),
        ("ééé", ""),
        ("a" * 10_000, "a" * 40),
    ],
    ids=[
        "mcp-name",
        "shell-label",
        "unknown",
        "punctuation",
        "header-smuggling",
        "nothing-left",
        "too-long",
    ],
)
def test_slug(label, want):
    got = identity.slug(label)
    assert got == want
    assert got == "" or re.fullmatch(identity.NAME_PATTERN, got)


@pytest.mark.parametrize(
    "ident",
    [
        AgentIdentity("claude-code"),
        AgentIdentity("codex", "rev-1"),
        AgentIdentity("claude-code", "rev-1", "3f2a-9c"),
    ],
    ids=["harness", "named", "full"],
)
def test_parse_reads_what_format_writes(ident):
    assert identity.parse(identity.format(ident)) == ident


def test_a_harness_alone_formats_as_one_part():
    assert identity.format(AgentIdentity("claude-code")) == "harness=claude-code"


@pytest.mark.parametrize(
    ("value", "says"),
    [
        ("name=rev-1", "harness"),
        ("harness=a; role=x", "role"),
        ("harness=a; harness=b", "harness"),
        ("harness=Claude Code", "harness"),
        ("harness=a; name=Rev 1", "name"),
        ("harness=a; session=a b", "session"),
        ("harness", "harness"),
        ("harness=", "harness"),
    ],
    ids=[
        "no-harness",
        "unknown-part",
        "repeated-part",
        "harness-not-a-slug",
        "bad-name",
        "bad-session",
        "no-equals",
        "empty-harness",
    ],
)
def test_parse_refuses_a_malformed_header(value, says):
    with pytest.raises(ValueError, match=says):
        identity.parse(value)


@pytest.mark.parametrize(
    "value",
    ["harness=a; name=" + "X" * 5000, "harness=a; " + "y" * 5000 + "=1"],
    ids=["long-value", "long-key"],
)
def test_a_refusal_repeats_at_most_60_characters_of_the_value(value):
    with pytest.raises(ValueError) as caught:
        identity.parse(value)
    assert len(str(caught.value)) < 100


@pytest.mark.parametrize("value", [None, ""], ids=["absent", "empty"])
def test_no_header_is_no_identity(value):
    assert identity.parse(value) is None


@pytest.mark.parametrize(
    ("agent", "words"),
    [
        (
            {"harness": "claude-code", "name": None, "session": None},
            "an assistant that says it is Claude Code",
        ),
        (
            {"harness": "claude-code", "name": "payments-reviewer", "session": "s"},
            "payments-reviewer (says it is Claude Code)",
        ),
        (
            {"harness": "my-client", "name": None, "session": None},
            "an assistant that says it is My Client",
        ),
    ],
    ids=["nameless", "named", "unknown-harness"],
)
def test_describe(agent, words):
    assert identity.describe(agent) == words
