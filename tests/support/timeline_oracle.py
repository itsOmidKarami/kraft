"""The oracle's projection: the fields a timeline frame holds, read from the item detail
and from a frame, in one shape, so the two are compared with `==`."""

from __future__ import annotations

import time

from kraft import timeline
from kraft.api.schemas import Timeline

_CONTENTS = ("review", "threads", "first_threads")


def _rounds(rounds: dict) -> dict:
    return {
        g: [{k: v for k, v in r.items() if k not in _CONTENTS} for r in rs]
        for g, rs in rounds.items()
    }


def _stop(stop: dict | None) -> dict | None:
    return (
        None
        if stop is None
        else {k: stop[k] for k in ("kind", "node", "task", "attempt", "reason")}
    )


def _sessions(sessions: list[dict]) -> list[dict]:
    return [
        {
            **{k: s[k] for k in ("id", "node_id", "hook_point", "round", "attempt", "status")},
            "pass": s.get("pass"),
            "skipped": s["skipped"],
        }
        for s in sessions
    ]


def _kids(children: list[dict] | None) -> list[dict] | None:
    return (
        None
        if children is None
        else [
            {
                **{
                    k: c[k]
                    for k in ("id", "slice_key", "status", "current_node_id", "display_status")
                },
                "taken_over": c["takeover"] is not None,
            }
            for c in children
        ]
    )


def project_detail(d: dict) -> dict:
    return {
        "status": d["status"],
        "stop_kind": d["stop_kind"],
        "current_node_id": d["current_node_id"],
        "retry_at": d["retry_at"],
        "archived": d["archived_at"] is not None,
        "taken_over": d["takeover"] is not None,
        "queued": (d["queued"] or {}).get("verb"),
        "display_status": d["display_status"],
        "stop": _stop(d["stop"]),
        "pending_gate": d["pending_gate"],
        "gate_rounds": _rounds(d["gate_rounds"]),
        "worker_sessions": _sessions(d["worker_sessions"]),
        "node_passes": d["node_passes"],
        "skipped_paths": d["skipped_paths"],
        "summary": d["summary"],
        "chain": d["chain_definition"],
        "node_overrides": d["node_overrides"],
        "policy_override": d["policy_override"],
        "agent_overrides": d["agent_overrides"],
        "slices": d["slices"],
        "children": _kids(d["children"]),
    }


def project_frame(f: dict) -> dict:
    return {
        "status": f["status"],
        "stop_kind": f["stop_kind"],
        "current_node_id": f["current_node_id"],
        "retry_at": f["retry_at"],
        "archived": f["archived_at"] is not None,
        "taken_over": f["takeover"] is not None,
        "queued": (f["queued"] or {}).get("verb"),
        "display_status": f["display_status"],
        "stop": _stop(f["stop"]),
        "pending_gate": f["pending_gate"],
        "gate_rounds": _rounds(f["gate_rounds"]),
        "worker_sessions": _sessions(f["worker_sessions"]),
        "node_passes": f["node_passes"],
        "skipped_paths": f["skipped_paths"],
        "summary": f["summary"],
        "chain": f["chain"],
        "node_overrides": f["node_overrides"],
        "policy_override": f["policy_override"],
        "agent_overrides": f["agent_overrides"],
        "slices": f.get("slices"),
        "children": _kids(f.get("children")),
    }


def settled(client, wid: str, tries: int = 50) -> tuple[dict, dict]:
    """(detail, last full frame) read with no event landing between them: the timeline is read
    before and after the detail and must name the same last event. The body is validated
    against `Timeline`: the oracle's scenarios hold sessions, gate rounds, stops and passes,
    which a bare paused item does not."""
    for _ in range(tries):
        before = client.get(f"/api/work-items/{wid}/timeline").json()
        detail = client.get(f"/api/work-items/{wid}").json()
        after = client.get(f"/api/work-items/{wid}/timeline").json()
        if before["last_seq"] == after["last_seq"]:
            Timeline.model_validate(after)  # the documented response model, on a rich body
            return detail, timeline.expand(after["frames"])[-1]
        time.sleep(0.1)
    raise AssertionError("the item kept writing events while the oracle read it")
