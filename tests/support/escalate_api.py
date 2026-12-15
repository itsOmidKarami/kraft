"""`/escalate` from the API: the helpers `tests/api/test_escalate.py` and
`tests/api/test_escalate_chat.py` share."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path


def _sql(sql, *args):
    """Direct SQL on the client's own database -- driving a real item to a
    state through the full machinery needs more than these route checks are
    worth exercising for."""
    conn = sqlite3.connect(Path(os.environ["KRAFT_RUN_DIR"]) / "orchestrator.db")
    try:
        rows = conn.execute(sql, args).fetchall()
        conn.commit()
        return rows
    finally:
        conn.close()


def _escalate(client, wid, message="help", **body):
    return client.post(f"/api/work-items/{wid}/escalate", json={"message": message, **body})
