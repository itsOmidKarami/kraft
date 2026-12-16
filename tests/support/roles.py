"""Helpers shared by the role request and grant tests."""

from __future__ import annotations

import json
from datetime import UTC, datetime

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)


def grant(database, **cols):
    row = {
        "id": "gr_seeded",
        "name": "reviewer",
        "harness": "claude-code",
        "session": None,
        "kind": "gate_review",
        "gates": json.dumps(["default:plan_approval"]),
        "scope": "all",
        "decides": 0,
        "granted_at": NOW.isoformat(),
        "uses": 0,
    } | cols
    if isinstance(row["gates"], list):
        row["gates"] = json.dumps(row["gates"])
    keys = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    return database.write(
        lambda c: c.execute(
            f"INSERT INTO agent_grants ({keys}) VALUES ({marks})", tuple(row.values())
        )
    )
