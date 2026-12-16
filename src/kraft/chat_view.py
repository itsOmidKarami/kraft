"""The item's chat with its escalation agent, as `GET /work-items/{id}` shows it.

Everything here comes from the database and the turns' own logs, read by the
log's schema: the chat's state (`api.routes.board.chat_state`), the agent it
talks to, the person's message records (`store.chat`) and each turn under the
message it answers, with its cost and, once it ends, its final answer.
"""

from __future__ import annotations

import json
import math
from datetime import datetime, timedelta
from pathlib import Path

from kraft import config, escalate, events, executor, item_paths, store, supervisor, usage
from kraft.adapters import agent as _agent
from kraft.addons import fetch, inherit, manifest
from kraft.index import ingest
from kraft.store import chat
from kraft.vocab import (
    LIVE,
    ChainEvent,
    EscalationEvent,
    GateEvent,
    RemoteEvent,
    SessionEvent,
    StopKind,
    WorkItemEvent,
    WorkItemStatus,
)

#: How much of a session summary stands in for a turn's answer.
_SUMMARY_MAX = 64 * 1024

#: The turn statuses that read as a turn that ended badly, and how a failed
#: chat says its last turn ended.
FAILED_TURNS = frozenset({"failed", "config_error"})
_ENDED = {
    "failed": "The agent's last turn failed.",
    "config_error": "The agent's last turn couldn't start.",
}
#: How a failed chat says an open agent's close ended its last turn, by the `open_agent_closed`
#: event's reason. The watchdog's turn ends `capped_out`, which no chat reads as failed, so its
#: divider alone says it.
_ENDED_BY_CLOSE = {"job": "it left a background job running"}
#: The divider for each reason an open agent closed (`open_agent_closed`'s `reason`).
_CLOSED = {
    "restart": "Kraft restarted",
    "watchdog": "Closed: the agent stopped responding",
    "job": "Closed: a background job was left running",
    "exit": "Closed: the agent exited",
}
REOPENED_RULES = "Reopened under changed rules"
CLOSING_WHY = "Closing the agent…"
STUCK_WHY = "Couldn't stop the agent: restart Kraft"


def closed_text(reason: str | None) -> str | None:
    """The divider an `open_agent_closed` event draws, or None for a reason it has no words for.
    The idle close names the time it waited, read when the divider is drawn."""
    if reason == "idle":
        return f"Closed: idle for {max(1, round(supervisor.IDLE_CLOSE_S / 60))} minutes"
    return _CLOSED.get(reason or "")


def closing_why(rec: store.agents.AgentRecord, *, limit: float, now: datetime) -> str:
    """What a closing agent says: it is closing, or, once it has taken longer than the door
    waits for (`deps.STOPPED_EXIT_S`, which the caller passes), that only a restart ends it."""
    began = datetime.fromisoformat(rec.closing_at) if rec.closing_at else now
    return STUCK_WHY if (now - began).total_seconds() > limit else CLOSING_WHY


def _exit_reason(db, wid: str, session_id: str | None) -> str | None:
    """Why the turn ended, when something other than the session decided ("Kraft restarted")."""
    if session_id is None:
        return None
    row = db.read(
        lambda c: c.execute(
            "SELECT payload FROM events WHERE work_item_id = ? AND type = ? "
            "AND json_extract(payload, '$.session_id') = ? ORDER BY seq DESC LIMIT 1",
            (wid, SessionEvent.WORKER_SESSION_EXITED, session_id),
        ).fetchone()
    )
    return json.loads(row["payload"]).get("reason") if row is not None else None


def _closed_reason(db, wid: str, since: str) -> str | None:
    """How the agent's own close ended the turn that began at `since`, when it left a job running
    or the watchdog cut it off."""
    row = db.read(
        lambda c: c.execute(
            "SELECT payload FROM events WHERE work_item_id = ? AND type = ? AND created_at >= ? "
            "ORDER BY seq DESC LIMIT 1",
            (wid, EscalationEvent.OPEN_AGENT_CLOSED, since),
        ).fetchone()
    )
    return _ENDED_BY_CLOSE.get(json.loads(row["payload"]).get("reason")) if row else None


def _harnesses(row):
    try:
        return _agent.item_harnesses(executor.frozen_steering(row)["addons"], None)
    except (
        OSError,
        ValueError,
        config.ConfigError,
        fetch.FetchError,
        manifest.ManifestError,
        inherit.InheritanceError,
    ):
        # A broken add-on store shows no answers, never a 500.
        return None


#: Answers read from a log, by (reader, path, size, mtime_ns): a finished
#: turn's log no longer changes, and each read takes up to 1 MiB of its tail,
#: which every detail GET would otherwise repeat for every turn.
_ANSWERS: dict[tuple, str | None] = {}
_ANSWERS_MAX = 256


def _log_answer(reader: str, path: Path) -> str | None:
    try:
        st = path.stat()
    except OSError:
        return usage.READERS[reader].answer(path)
    key = (reader, str(path), st.st_size, st.st_mtime_ns)
    if key not in _ANSWERS:
        if len(_ANSWERS) >= _ANSWERS_MAX:
            _ANSWERS.pop(next(iter(_ANSWERS)))
        _ANSWERS[key] = usage.READERS[reader].answer(path)
    return _ANSWERS[key]


def _answer(run_dirs, row, session, harnesses) -> str | None:
    """A finished turn's final answer: what its log's schema says it concluded,
    else its session summary."""
    h = harnesses.valid.get(session["harness"]) if harnesses and session["harness"] else None
    reader = escalate.reader_of(h)
    if reader is not None and session["log_path"]:
        text = _log_answer(reader, Path(session["log_path"]))
        if text:
            return text
    ref = session["session_summary_ref"]
    if not ref:
        return None
    summary = item_paths.read_document(run_dirs, row["id"], ref, limit=_SUMMARY_MAX)
    if summary is None:
        return None
    # The front matter is what Kraft indexes the summary by, not what it says.
    return ingest.split_front_matter(summary)[1].strip() or None


def turns(db, run_dirs, row) -> list[dict]:
    """Every escalation turn, oldest first: the message it answered (marked
    `auto` when Kraft sent it), its node, status, cost and, once it ended, its
    answer. A turn refused before its session row has no status."""
    wid = row["id"]
    sessions = {
        s["id"]: s
        for s in db.read(
            lambda c: c.execute(
                "SELECT * FROM worker_sessions "
                "WHERE work_item_id = ? AND hook_point = 'escalation'",
                (wid,),
            ).fetchall()
        )
    }
    harnesses = _harnesses(row) if sessions else None
    out = []
    timeline = db.read(lambda c: events.read_after(c, 0, wid))
    stopped = {
        e["payload"].get("session_id")
        for e in timeline
        if e["type"] == SessionEvent.WORKER_SESSION_PAUSED
        and e["payload"].get("stopped") == "person"
    }
    asked = _asks_by_turn(db, wid)
    for e in timeline:
        if e["type"] != EscalationEvent.ESCALATION_MESSAGE:
            continue
        p = e["payload"]
        s = sessions.get(p.get("session_id"))
        status = s["status"] if s is not None else None
        known = harnesses is not None and s is not None and s["harness"]
        h = harnesses.valid.get(s["harness"]) if known else None
        out.append(
            {
                "session_id": p.get("session_id"),
                "thread": p.get("thread") or 1,
                "turn": p.get("turn") or 1,
                "auto": bool(p.get("auto")),
                "message": p.get("message") or "",
                "at": e["created_at"],
                "node": (s["node_id"] if s is not None else None) or e.get("node_id"),
                "status": status,
                "cost_usd": s["cost_usd"] if s is not None else None,
                "answer": _answer(run_dirs, row, s, harnesses)
                if s is not None and status not in LIVE
                else None,
                "streams": escalate.reader_of(h) in escalate.STREAMING_READERS,
                # A person's Stop ended it (`escalate/stop`), Kraft's own turn's included.
                "stopped_by_you": p.get("session_id") in stopped,
                # Only a turn the agent asked in has the key: no ask, no change to the shape.
                # The frontend's `ChatState` `asking` and the turn's `asks` type come with 5-3,
                # which is also what turns asking on: nothing asks before then.
                **({"asks": asked[p["session_id"]]} if p.get("session_id") in asked else {}),
            }
        )
    return out


def _asks_by_turn(db, wid: str) -> dict[str, list[dict]]:
    """The item's asks as the chat shows them, by the turn they were put in. What a card says
    and which buttons it has come from these rows, never from a log."""
    out: dict[str, list[dict]] = {}
    for a in db.read(lambda c: store.asks.for_item(c, wid)):
        out.setdefault(a["session_id"], []).append(
            {
                "id": a["id"],
                "tools": a["tools"],
                "title": a["title"],
                "input": a["input"],
                "sha": a["input_sha"],
                "why": a["why"],
                "state": a["state"],
                "decided_by": a["decided_by"],
                "reason": a["reason"],
                "device": a["device_id"],
                "device_agent": a["device_agent"],
                "created_at": a["created_at"],
                "expires_at": a["expires_at"],
            }
        )
    return out


#: Events that close the conversation for good (a person's retry: the agent's
#: own, `escalated`, keeps it), and those that take the item out of the
#: `escalate` door, after which the chat reads as it stood.
_CLOSES = {WorkItemEvent.RETRIED: "Closed: you retried the item"}
_LEAVES = (
    GateEvent.APPROVED,
    WorkItemEvent.RESUMED,
    ChainEvent.NODE_SKIPPED,
    ChainEvent.SCOPE_SKIPPED,
    WorkItemEvent.COMPLETED,
    WorkItemEvent.CANCELLED,
    WorkItemEvent.ABANDONED,
)
READ_ONLY = "Read-only from here"


def dividers(db, row) -> list[dict]:
    """The changes to the conversation, in order, each `{at, text}`: a retry
    after a turn closes it; the item leaving the `escalate` door after one
    makes the chat read-only from there (once, until the next turn); a new
    thread starts; and an open agent's own closes (idle, Kraft's restart, the watchdog, a job it
    left, its exit) and its reopening under changed rules."""
    out: list[dict] = []
    turned = False  # a turn since the last divider
    thread = None
    for e in db.read(lambda c: events.read_after(c, 0, row["id"])):
        if e["type"] == EscalationEvent.ESCALATION_MESSAGE:
            now = e["payload"].get("thread") or 1
            if thread is not None and now != thread:
                out.append({"at": e["created_at"], "text": f"Thread {now}: a new conversation"})
            thread, turned = now, True
        elif turned and e["type"] in _CLOSES and not e["payload"].get("escalated"):
            out.append({"at": e["created_at"], "text": _CLOSES[e["type"]]})
            turned = False
        elif e["type"] == EscalationEvent.OPEN_AGENT_CLOSED:
            text = closed_text(e["payload"].get("reason"))
            if text is not None:
                out.append({"at": e["created_at"], "text": text})
        elif e["type"] == EscalationEvent.OPEN_AGENT_REOPENED:
            out.append({"at": e["created_at"], "text": REOPENED_RULES})
        elif turned and e["type"] in _LEAVES:
            out.append({"at": e["created_at"], "text": READ_ONLY})
            turned = False
    return out


def binding_cap(db, row, budget) -> dict | None:
    """The dollar cap a turn spends against that has least left: the node's
    own `budget_usd`, or the item's effective one (its own cap, else the
    policy's `work_item_usd`). None when neither is set."""
    wid, node = row["id"], row["current_node_id"]
    found = []
    item_cap, _source = store.effective_work_item_cap(row, budget)
    if item_cap is not None and not math.isinf(item_cap):
        item_spent, _ = db.read(lambda c: store.budget_spend(c, wid))
        found.append({"scope": "item", "cap_usd": item_cap, "spent_usd": item_spent})
    snapshot = store.materialized_chain_of(row)
    node_cap = None
    if snapshot is not None and node in {n.id for n in snapshot.chain.nodes}:
        node_cap = snapshot.policy_at(node).budget_usd
    if node_cap is not None and not math.isinf(node_cap):
        spent = db.read(
            lambda c: c.execute(
                "SELECT COALESCE(SUM(cost_usd), 0) FROM worker_sessions WHERE work_item_id = ? "
                "AND (hook_point = ? OR hook_point LIKE ? "
                "OR (hook_point = 'escalation' AND node_id = ?))",
                (wid, node, f"{node}.%", node),
            ).fetchone()[0]
        )
        found.append({"scope": "node", "cap_usd": node_cap, "spent_usd": spent})
    return min(found, key=lambda f: f["cap_usd"] - f["spent_usd"], default=None)


def _waiting_why(db, row, record: dict) -> str:
    """What a message waiting to start waits for."""
    if row["status"] in (WorkItemStatus.QUEUED, WorkItemStatus.BLOCKED):
        return "waiting for the checkout"
    said = [
        e
        for e in db.read(lambda c: events.read_after(c, 0, row["id"]))
        if e["type"] == RemoteEvent.STEP_WAITING
        and e["created_at"] >= record["created_at"]
        and e["payload"].get("task") == "escalation"
    ]
    if said:
        return said[-1]["payload"].get("reason") or "waiting for a free slot"
    return "starting"


def read_only_why(row, *, cap: str | None, walk_live: bool) -> str:
    """One line saying why the item takes no message now. `cap`: where to
    change the spend cap the pre-turn check finds reached, if one is."""
    status = row["status"]
    if row["archived_at"] is not None:
        return "The item is archived."
    if status in (WorkItemStatus.COMPLETED, WorkItemStatus.ABANDONED):
        return f"The item is {'done' if status == WorkItemStatus.COMPLETED else 'cancelled'}."
    if row["current_node_id"] is None:
        return "The item hasn't started."
    if cap is not None:
        if row["stop_kind"] == StopKind.BUDGET:
            return "A spend cap stopped the item, and it still binds: raise it first."
        return f"A spend cap is reached: to talk to the agent, {cap}."
    if status not in (WorkItemStatus.NEEDS_HUMAN, WorkItemStatus.PAUSED):
        return "The item is running: talk to the agent when it stops or you pause it."
    if walk_live:
        return "Kraft is working on the item."
    return "The item takes no message now."


def payload(
    db,
    run_dirs,
    row,
    launch,
    *,
    state: str,
    why: str | None,
    agent: store.agents.AgentRecord | None = None,
    closing_wait_s: float | None = None,
) -> dict:
    """The detail's `chat`. `agent`: the item's open-agent record, if it has one. `closing_wait_s`:
    how long a close may take before it reads as stuck (`closing_why`'s limit), which the page
    counts from `closing_since` itself, as its clock keeps running between fetches."""
    wid = row["id"]
    records = db.read(lambda c: chat.messages(c, wid))
    turn_list = turns(db, run_dirs, row)
    since = None
    if state == "working":
        live = db.read(
            lambda c: c.execute(
                "SELECT started_at, created_at FROM worker_sessions WHERE work_item_id = ? "
                f"AND hook_point = 'escalation' AND status IN ({', '.join('?' * len(LIVE))}) "
                "ORDER BY rowid DESC LIMIT 1",
                (wid, *LIVE),
            ).fetchone()
        )
        since = (live["started_at"] or live["created_at"]) if live else None
    waiting = next((r for r in records if r["state"] == chat.WAITING), None)
    if state == "not_started" and waiting is not None:
        since = waiting["created_at"]
        why = _waiting_why(db, row, waiting)
    if state == "taken_over":
        why = "A person has the item's session open."
    if state == "failed" and turn_list and why is None:
        why = _ENDED.get(turn_list[-1]["status"], _ENDED["failed"])
        reason = _exit_reason(db, wid, turn_list[-1]["session_id"]) or _closed_reason(
            db, wid, turn_list[-1]["at"]
        )
        if reason:
            why = f"{why.rstrip('.')}: {reason}."
    warning = None
    if row["current_node_id"] is not None and row["status"] not in (
        WorkItemStatus.COMPLETED,
        WorkItemStatus.ABANDONED,
    ):
        refusal = escalate.turn_refusal(db, row, launch)
        scope = (refusal.breach or {}).get("scope") if refusal is not None else None
        if scope in ("uncountable", "unknown_today"):
            warning = (
                f"{refusal.reason.rstrip('.')}. To talk to this agent, {refusal.breach['where']}."
            )
    latest = db.read(lambda c: store.latest_escalation_thread(c, wid))
    closes_at = None
    if agent is not None and agent.idle and not agent.closing:
        # Read at call time: a test patches the supervisor's constant.
        idle_from = datetime.fromisoformat(agent.last_turn_at or agent.created_at)
        closes_at = (idle_from + timedelta(seconds=supervisor.IDLE_CLOSE_S)).isoformat()
    return {
        "state": state,
        "why": why,
        "since": since,
        "closes_at": closes_at,
        "closing_since": agent.closing_at if agent is not None else None,
        "closing_wait_s": closing_wait_s if agent is not None and agent.closing else None,
        "thread": latest or 1,
        "agent": escalate.chat_agent(db, row, launch),
        "spend_warning": warning,
        "records": [
            {
                "id": r["id"],
                "thread": r["thread"],
                "text": r["text"],
                "state": r["state"],
                "reason": r["reason"],
                "new_thread": r["new_thread"],
                "created_at": r["created_at"],
                "breach": r["breach"],
            }
            for r in records
        ],
        "turns": turn_list,
        "dividers": dividers(db, row),
        "cap": binding_cap(db, row, launch.budget),
    }
