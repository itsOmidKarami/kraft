"""Helpers the retry route tests share."""

from __future__ import annotations

from support.api import _force_node


def _stopped_at(client, repo, node_id):
    """Stopped at `node_id`, forced there: nothing walks before the test."""
    wid = client.post(
        "/api/work-items",
        json={"title": "t", "repo": str(repo), "chain_template": "default", "autostart": False},
    ).json()["id"]
    _force_node(wid, node_id, "needs_human")
    return wid


def _wait_for(predicate, timeout=10.0):
    import time

    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline, "the retry never reached executor.retry"
        time.sleep(0.02)
