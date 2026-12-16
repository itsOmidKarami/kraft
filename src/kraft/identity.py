"""Who an agent says it is: the `X-Kraft-Agent` header.

`harness=<slug>; name=<name>; session=<session>`, each part optional but
`harness`. The MCP server and the `kraft` command send it
(`client.transport`), and the API reads it through `api.deps.caller`. Like
`X-Kraft-Client` it is a label an honest caller sends, not a credential: on
Kraft's own machine any process can send any value.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

HEADER = "X-Kraft-Agent"

NAME_PATTERN = r"^[a-z0-9-]{1,40}$"
SESSION_PATTERN = r"^[A-Za-z0-9._-]{1,128}$"

#: A harness's own labels (an MCP client's `clientInfo.name`, the harness
#: column of `client.transport.AGENT_SHELL_VARIABLES`) to its slug, so both
#: doors record one harness the same way. Any other label is slugged.
HARNESS_SLUGS: dict[str, str] = {"claude-code": "claude-code", "Claude Code": "claude-code"}

_TITLES = {slug: label for label, slug in HARNESS_SLUGS.items() if label != slug}

_PARTS = {"harness": NAME_PATTERN, "name": NAME_PATTERN, "session": SESSION_PATTERN}

#: How much of a caller's own value a refusal repeats back.
_SHOWN = 60


@dataclass(frozen=True)
class AgentIdentity:
    harness: str
    name: str | None = None
    session: str | None = None


def slug(label: str) -> str:
    """A harness label as a slug, or `""` for no harness. A client's name
    becomes a header value, so nothing in it may survive as `;` or `=`."""
    if label in HARNESS_SLUGS:
        return HARNESS_SLUGS[label]
    return re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")[:40].strip("-")


def parse(value: str | None) -> AgentIdentity | None:
    """The identity a header names; None for a missing or empty one. A
    malformed one is a `ValueError` naming the part at fault."""
    if value is None or not value.strip():
        return None
    parts: dict[str, str] = {}
    for part in value.strip().split(";"):
        key, eq, val = (s.strip() for s in part.partition("="))
        if key not in _PARTS:
            raise ValueError(f"unknown part {_shown(key)}")
        if key in parts:
            raise ValueError(f"{key} is given twice")
        if not eq or not re.fullmatch(_PARTS[key], val):
            raise ValueError(f"{key} {_shown(val)} is not a valid value")
        parts[key] = val
    if "harness" not in parts:
        raise ValueError("harness is required")
    return AgentIdentity(parts["harness"], parts.get("name"), parts.get("session"))


def _shown(value: str) -> str:
    return repr(value if len(value) <= _SHOWN else value[:_SHOWN] + "…")


def format(identity: AgentIdentity) -> str:  # noqa: A001 -- the name later PRs import
    parts = (("harness", identity.harness), ("name", identity.name), ("session", identity.session))
    return "; ".join(f"{key}={val}" for key, val in parts if val)


def title(harness: str) -> str:
    return _TITLES.get(harness) or " ".join(w.capitalize() for w in harness.split("-"))


def describe(agent: dict) -> str:
    """The words for a recorded `agent`. "Says it is": Kraft can't check a
    harness or a name."""
    says = f"says it is {title(agent['harness'])}"
    return f"{agent['name']} ({says})" if agent.get("name") else f"an assistant that {says}"
