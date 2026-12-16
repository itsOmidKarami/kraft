"""Agents' role requests and the grants a person makes of them.

An agent asks for a role (`create_role_request`); a person approves it into a
grant, narrowing what was asked, or rejects it (`decide_role_request`); a
grant is listed and revoked (`list_grants`, `revoke_grant`). `match_grant`
finds the grant a gate or a question goes to, and `use_grant` counts it.

Neither table is an `events` row: a role request is about no work item.
"""

from __future__ import annotations

import json
import re
import secrets
import sqlite3
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Literal

from kraft.identity import NAME_PATTERN, SESSION_PATTERN, AgentIdentity
from kraft.store._common import _now

__all__ = [
    "ASK_AGAIN_AFTER",
    "KINDS",
    "PENDING_FOR",
    "PENDING_LIMIT",
    "REASON_MAX",
    "SCOPES",
    "RoleRefused",
    "allowed_scopes",
    "create_role_request",
    "decide_role_request",
    "gate_matches",
    "get_grant",
    "get_role_request",
    "list_grants",
    "list_role_requests",
    "match_grant",
    "other_session_grants",
    "revoke_grant",
    "session_names",
    "use_grant",
]

KINDS = ("gate_review", "questions", "coordinator")
SCOPES = ("once", "item", "repo", "all")
PENDING_LIMIT = 3
PENDING_FOR = timedelta(hours=24)
ASK_AGAIN_AFTER = timedelta(hours=1)
REASON_MAX = 280

_GATE = r"[A-Za-z0-9_.-]+"
#: `*`, `*:gate` or `chain:gate`. A chain id may hold colons itself
#: (`kraft-default:default`), so the gate is what follows the last one.
_PATTERN = re.compile(rf"\*|\*:{_GATE}|[A-Za-z0-9_.-]+(?::[A-Za-z0-9_.-]+)*:{_GATE}")


class RoleRefused(ValueError):
    """A role request or decision Kraft refuses; `.status` is the HTTP answer."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def _id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(6)}"


def _at(iso: str) -> datetime:
    return datetime.fromisoformat(iso)


def _hhmm(at: datetime) -> str:
    return at.strftime("%H:%M")


def _grant(r) -> dict:
    g = dict(r)
    g["gates"] = json.loads(g["gates"]) if g["gates"] else None
    g["decides"] = bool(g["decides"])
    return g


def _request(r, now: datetime) -> dict:
    q = dict(r)
    q["gates"] = json.loads(q["gates"]) if q["gates"] else None
    q["decides"] = bool(q["decides"])
    if q["status"] == "pending" and _at(q["created_at"]) + PENDING_FOR < now:
        q["status"] = "withdrawn"
    return q


def _validate(identity: AgentIdentity, kind: str, gates: list[str] | None, reason: str) -> None:
    if not identity.name or not re.fullmatch(NAME_PATTERN, identity.name):
        raise RoleRefused(422, "name: lower-case letters, digits and hyphens, at most 40")
    if kind not in KINDS:
        raise RoleRefused(422, f"kind: one of {', '.join(KINDS)}")
    if not reason or len(reason) > REASON_MAX:
        raise RoleRefused(422, f"reason: 1 to {REASON_MAX} characters")
    if kind == "gate_review":
        if not gates:
            raise RoleRefused(422, "gates: a gate_review role names the gates it reviews")
        bad = [g for g in gates if not _PATTERN.fullmatch(g)]
        if bad:
            raise RoleRefused(422, f"gates: {bad[0]!r} is not chain:gate, *:gate or *")
    elif gates:
        raise RoleRefused(422, f"gates: only a gate_review role names gates, not {kind}")
    if identity.session is not None and not re.fullmatch(SESSION_PATTERN, identity.session):
        raise RoleRefused(422, "session: letters, digits, '.', '_' and '-', at most 128")


def _covers_pattern(granted: str, asked: str) -> bool:
    if granted in ("*", asked):
        return True
    return granted.startswith("*:") and asked != "*" and asked.rpartition(":")[2] == granted[2:]


def other_session_grants(conn: sqlite3.Connection, identity: AgentIdentity) -> list[dict]:
    """Unrevoked session grants for this name and harness held by another session."""
    rows = conn.execute(
        "SELECT * FROM agent_grants WHERE name = ? AND harness = ? AND revoked_at IS NULL"
        " AND session IS NOT NULL AND session IS NOT ? ORDER BY granted_at",
        (identity.name, identity.harness, identity.session),
    ).fetchall()
    return [_grant(r) for r in rows]


def create_role_request(
    conn: sqlite3.Connection,
    *,
    identity: AgentIdentity,
    kind: str,
    gates: list[str] | None,
    repo: str | None,
    work_item_id: str | None,
    reason: str,
    decides: bool = False,
) -> dict:
    """Ask for a role. A grant already held is returned with no new request;
    otherwise a pending request, the first one when this session asked the
    same already."""
    _validate(identity, kind, gates, reason)
    now_iso = _now()
    now = _at(now_iso)
    conn.execute(
        "UPDATE agent_role_requests SET status = 'withdrawn', decided_at = ?"
        " WHERE status = 'pending' AND created_at < ?",
        (now_iso, (now - PENDING_FOR).isoformat()),
    )
    taken = conn.execute(
        "SELECT harness FROM agent_grants WHERE name = ? AND harness != ? AND revoked_at IS NULL",
        (identity.name, identity.harness),
    ).fetchone()
    if taken:
        raise RoleRefused(
            409,
            f"the name {identity.name} is granted to an agent that says it is"
            f" {taken['harness']}; pick another name",
        )
    # With no session of its own, a caller is the same asker per name and harness:
    # it gets its pending request's session back, so the dedupe and the limit hold.
    issued = identity.session is None
    asked_before = (
        conn.execute(
            "SELECT session FROM agent_role_requests WHERE name = ? AND harness = ? AND kind = ?"
            " AND status = 'pending' ORDER BY created_at LIMIT 1",
            (identity.name, identity.harness, kind),
        ).fetchone()
        if issued
        else None
    )
    session = (
        asked_before["session"]
        if asked_before
        else identity.session or _id("kraft").replace("_", "-")
    )
    who = AgentIdentity(identity.harness, identity.name, session)
    ended = other_session_grants(conn, who)
    answer = {
        "identity": {"harness": who.harness, "name": who.name, "session": session},
        "note": (
            f"your session grant {ended[0]['id']} for {who.name} was for another session;"
            " this session needs its own"
            if ended
            else None
        ),
    }
    for r in conn.execute(
        "SELECT * FROM agent_grants WHERE name = ? AND harness = ? AND kind = ?"
        " AND revoked_at IS NULL AND (session IS NULL OR session = ?)"
        " AND NOT (scope = 'once' AND uses > 0) ORDER BY granted_at",
        (who.name, who.harness, kind, session),
    ):
        held = _grant(r)
        if kind != "gate_review" or all(
            any(_covers_pattern(g, asked) for g in held["gates"] or ()) for asked in gates or ()
        ):
            return {**answer, "request_id": None, "status": "granted", "grant": held, "new": False}
    rejected = conn.execute(
        "SELECT decided_at FROM agent_role_requests WHERE name = ? AND harness = ? AND kind = ?"
        " AND status = 'rejected' ORDER BY decided_at DESC LIMIT 1",
        (who.name, who.harness, kind),
    ).fetchone()
    if rejected and _at(rejected["decided_at"]) + ASK_AGAIN_AFTER > now:
        at = _at(rejected["decided_at"])
        raise RoleRefused(
            429,
            f"a person rejected this role at {_hhmm(at)} UTC;"
            f" ask again after {_hhmm(at + ASK_AGAIN_AFTER)} UTC",
        )
    first = conn.execute(
        "SELECT id FROM agent_role_requests WHERE name = ? AND harness = ? AND session = ?"
        " AND kind = ? AND status = 'pending'",
        (who.name, who.harness, session, kind),
    ).fetchone()
    if first:
        return {
            **answer,
            "request_id": first["id"],
            "status": "pending",
            "grant": None,
            "new": False,
        }
    (pending,) = conn.execute(
        "SELECT count(*) FROM agent_role_requests WHERE harness = ? AND status = 'pending'"
        + (" AND name = ?" if issued else " AND session = ?"),
        (who.harness, who.name if issued else session),
    ).fetchone()
    if pending >= PENDING_LIMIT:
        raise RoleRefused(
            429, f"this session has {pending} role requests waiting; wait for a person to decide"
        )
    rid = _id("rr")
    conn.execute(
        "INSERT INTO agent_role_requests (id, name, harness, session, kind, gates, repo,"
        " work_item_id, reason, decides, status, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)",
        (
            rid,
            who.name,
            who.harness,
            session,
            kind,
            json.dumps(gates) if kind == "gate_review" else None,
            repo,
            work_item_id,
            reason,
            int(decides),
            now_iso,
        ),
    )
    return {**answer, "request_id": rid, "status": "pending", "grant": None, "new": True}


def allowed_scopes(request: dict) -> list[str]:
    """The scopes a person may grant: `once`, and the widest the agent named."""
    if request.get("work_item_id"):
        scopes = ["once", "item"]
    elif request.get("repo"):
        scopes = ["once", "repo"]
    else:
        scopes = ["once", "all"]
    return scopes[1:] if request.get("kind") == "coordinator" else scopes


def _with_grant(conn: sqlite3.Connection, q: dict) -> dict:
    r = conn.execute(
        "SELECT * FROM agent_grants WHERE request_id = ? ORDER BY granted_at DESC LIMIT 1",
        (q["id"],),
    ).fetchone()
    return {**q, "grant": _grant(r) if r else None, "scopes": allowed_scopes(q)}


def get_role_request(conn: sqlite3.Connection, rid: str) -> dict | None:
    r = conn.execute("SELECT * FROM agent_role_requests WHERE id = ?", (rid,)).fetchone()
    return _with_grant(conn, _request(r, _at(_now()))) if r else None


def list_role_requests(conn: sqlite3.Connection) -> list[dict]:
    """Pending requests not yet expired, newest first."""
    now = _at(_now())
    rows = conn.execute(
        "SELECT * FROM agent_role_requests WHERE status = 'pending' AND created_at >= ?"
        " ORDER BY created_at DESC, id DESC",
        ((now - PENDING_FOR).isoformat(),),
    ).fetchall()
    return [_with_grant(conn, _request(r, now)) for r in rows]


def decide_role_request(
    conn: sqlite3.Connection,
    rid: str,
    *,
    approve: bool,
    scope: str,
    who: Literal["session", "agent"],
    decides: bool,
    gates: list[str] | None,
    note: str | None,
) -> dict:
    """Approve a pending request into a grant, or reject it. A decision
    narrows what the agent asked, never widens it."""
    q = get_role_request(conn, rid)
    if q is None:
        raise RoleRefused(404, f"no role request {rid}")
    if q["status"] != "pending":
        raise RoleRefused(409, f"role request {rid} is {q['status']}, not pending")
    now = _now()
    if not approve:
        conn.execute(
            "UPDATE agent_role_requests SET status = 'rejected', decided_at = ?, note = ?"
            " WHERE id = ?",
            (now, note, rid),
        )
        return {"request": get_role_request(conn, rid), "grant": None}
    if scope not in q["scopes"]:
        raise RoleRefused(
            422, f"scope: {scope!r} isn't one this request allows ({', '.join(q['scopes'])})"
        )
    if who not in ("session", "agent"):
        raise RoleRefused(422, "who: session or agent")
    if decides and not q["decides"]:
        raise RoleRefused(422, "decides: the agent asked only to advise")
    if q["kind"] == "gate_review":
        granted = q["gates"] if gates is None else gates
        wider = [g for g in granted if g not in q["gates"]]
        if wider:
            raise RoleRefused(422, f"gates: {wider[0]!r} wasn't asked for")
        if not granted:
            raise RoleRefused(422, "gates: grant at least one gate, or reject the request")
    elif gates:
        raise RoleRefused(422, f"gates: a {q['kind']} role names no gates")
    else:
        granted = None
    conn.execute(
        "UPDATE agent_role_requests SET status = 'approved', decided_at = ?, note = ? WHERE id = ?",
        (now, note, rid),
    )
    gid = _id("gr")
    conn.execute(
        "INSERT INTO agent_grants (id, request_id, name, harness, session, kind, gates, scope,"
        " work_item_id, repo, decides, granted_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            gid,
            rid,
            q["name"],
            q["harness"],
            q["session"] if who == "session" else None,
            q["kind"],
            json.dumps(granted) if granted is not None else None,
            scope,
            q["work_item_id"],
            q["repo"],
            int(decides),
            now,
        ),
    )
    return {"request": get_role_request(conn, rid), "grant": get_grant(conn, gid)}


def get_grant(conn: sqlite3.Connection, gid: str) -> dict | None:
    r = conn.execute("SELECT * FROM agent_grants WHERE id = ?", (gid,)).fetchone()
    return _grant(r) if r else None


def list_grants(conn: sqlite3.Connection, *, include_revoked: bool = False) -> list[dict]:
    """Grants, newest first; revoked ones only when asked."""
    where = "" if include_revoked else " WHERE revoked_at IS NULL"
    rows = conn.execute(
        f"SELECT * FROM agent_grants{where} ORDER BY granted_at DESC, id DESC"
    ).fetchall()
    return [_grant(r) for r in rows]


def revoke_grant(conn: sqlite3.Connection, gid: str) -> dict:
    g = get_grant(conn, gid)
    if g is None:
        raise RoleRefused(404, f"no grant {gid}")
    if g["revoked_at"]:
        raise RoleRefused(409, f"grant {gid} was revoked at {g['revoked_at']}")
    conn.execute("UPDATE agent_grants SET revoked_at = ? WHERE id = ?", (_now(), gid))
    return get_grant(conn, gid)


def gate_matches(pattern: str, chain: str | None, gate: str) -> bool:
    """Whether a grant's pattern names `gate` on `chain`; an item with no
    chain runs `default`. A final review is never offered to an agent, so
    `*` covers every gate a caller passes."""
    if pattern == "*":
        return True
    want_chain, _, want_gate = pattern.rpartition(":")
    return want_gate == gate and want_chain in ("*", chain or "default")


def _covers(grant: dict, wid: str, parent: str | None, repos: list[str]) -> bool:
    mine = (wid, parent)
    match grant["scope"]:
        case "all":
            return True
        case "item":
            return grant["work_item_id"] is not None and grant["work_item_id"] in mine
        case "repo":
            return set(repos) == {grant["repo"]}
    # `once` covers every round of the one gate its first use bound it to
    if grant["uses"] and (grant["kind"] != "gate_review" or grant["work_item_id"] != wid):
        return False
    if grant["work_item_id"] and grant["work_item_id"] not in mine:
        return False
    return not grant["repo"] or set(repos) == {grant["repo"]}


def match_grant(
    conn: sqlite3.Connection,
    *,
    kind: str,
    chain: str | None,
    gate: str | None,
    work_item_id: str,
    repos: list[str],
    listening: Callable[[AgentIdentity], float | None],
) -> dict | None:
    """The grant a gate or a question on this item goes to, plus `heard_at`:
    one whose holder is listening, the most recently heard first, then a
    deciding grant over an advising one, then the oldest."""
    row = conn.execute("SELECT parent_id FROM work_items WHERE id = ?", (work_item_id,)).fetchone()
    parent = row["parent_id"] if row else None
    found = []
    for r in conn.execute(
        "SELECT * FROM agent_grants WHERE kind = ? AND revoked_at IS NULL", (kind,)
    ):
        g = _grant(r)
        if kind == "gate_review" and not any(
            gate_matches(p, chain, gate or "") for p in g["gates"] or ()
        ):
            continue
        if not _covers(g, work_item_id, parent, repos):
            continue
        heard = listening(AgentIdentity(g["harness"], g["name"], g["session"]))
        if heard is not None:
            found.append({**g, "heard_at": heard})
    found.sort(key=lambda g: (-g["heard_at"], not g["decides"], g["granted_at"], g["id"]))
    return found[0] if found else None


def use_grant(
    conn: sqlite3.Connection, gid: str, *, work_item_id: str, chain: str | None, gate: str | None
) -> dict:
    """Count a use. A `once` grant's first use binds it to this item and,
    for a gate review, to this one gate."""
    g = get_grant(conn, gid)
    if g is None:
        raise RoleRefused(404, f"no grant {gid}")
    if g["scope"] == "once" and not g["uses"]:
        bound = [f"{chain or 'default'}:{gate}"] if g["kind"] == "gate_review" else g["gates"]
        conn.execute(
            "UPDATE agent_grants SET work_item_id = ?, gates = ? WHERE id = ?",
            (work_item_id, json.dumps(bound) if bound is not None else None, gid),
        )
    conn.execute("UPDATE agent_grants SET uses = uses + 1 WHERE id = ?", (gid,))
    return get_grant(conn, gid)


def session_names(conn: sqlite3.Connection, harness: str, session: str) -> list[str]:
    """The names this harness's session asked for roles under."""
    rows = conn.execute(
        "SELECT DISTINCT name FROM agent_role_requests WHERE harness = ? AND session = ?",
        (harness, session),
    ).fetchall()
    return [r["name"] for r in rows]
