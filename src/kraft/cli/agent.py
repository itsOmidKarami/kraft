"""`kraft agent`: an agent asks Kraft for a role, and grants are listed and revoked.

The same client functions as the MCP tools `request_role` and
`get_role_request`. Approving and rejecting a request is a person's, in the
web UI, so no verb here does it."""

from __future__ import annotations

import argparse
import asyncio

from kraft import client, render
from kraft.cli import common


def _render_asked(r: dict) -> str:
    head = (
        f"granted {r['grant']['id']}"
        if r["status"] == "granted"
        else f"request {r['request_id']} pending"
    )
    who = r["identity"]
    lines = [head, f"as: {who['name']}/{who['session']}"]
    if r.get("note"):
        lines.append(r["note"])
    return "\n".join(lines)


def _render_request(r: dict) -> str:
    line = f"{r['id']} {r['status']}"
    if r.get("grant"):
        line += f"\ngrant: {r['grant']['id']}"
    if r.get("note"):
        line += f"\nnote: {r['note']}"
    return line


_COLUMNS = [
    ("ID", "id"),
    ("NAME", "name"),
    ("HARNESS", "harness"),
    ("SESSION", "session"),
    ("KIND", "kind"),
    ("GATES", "gates"),
    ("SCOPE", "scope"),
    ("DECIDES", "decides"),
    ("USES", "uses"),
]


def _render_grants(r: dict, *, revoked: bool) -> str:
    rows = [
        g
        | {
            "session": g["session"] or "any",
            "gates": ",".join(g["gates"] or []) or "-",
            "decides": "decides" if g["decides"] else "advises",
            "revoked": (g["revoked_at"] or "-")[:19].replace("T", " "),
        }
        for g in r["grants"]
    ]
    columns = [*_COLUMNS, ("REVOKED", "revoked")] if revoked else _COLUMNS
    return render.table(rows, columns) if rows else "no grants"


def _cmd_request_role(ns: argparse.Namespace) -> None:
    result = asyncio.run(
        client.request_role(
            ns.name,
            ns.kind,
            ns.reason,
            gates=ns.gate,
            repo=ns.repo,
            work_item_id=ns.work_item,
            decides=ns.decides,
        )
    )
    common.emit(result, _render_asked, ns.json)


def _cmd_role_request(ns: argparse.Namespace) -> None:
    common.emit(asyncio.run(client.get_role_request(ns.id)), _render_request, ns.json)


def _cmd_grants(ns: argparse.Namespace) -> None:
    result = asyncio.run(client.list_grants(include_revoked=ns.all))
    common.emit(result, lambda r: _render_grants(r, revoked=ns.all), ns.json)


def _cmd_revoke(ns: argparse.Namespace) -> None:
    common.emit(asyncio.run(client.revoke_grant(ns.id)), lambda g: f"revoked {g['id']}", ns.json)


def _add_agent(subs, common_parser: argparse.ArgumentParser) -> None:
    ask = subs.add_parser(
        "request-role",
        parents=[common_parser],
        help="ask Kraft for a role; a person approves or rejects it in the web UI",
    )
    ask.add_argument("name", help="the agent's name: lower-case letters, digits and hyphens")
    ask.add_argument("--kind", required=True, choices=["gate_review", "questions", "coordinator"])
    ask.add_argument("--reason", required=True, help="shown to the person, at most 280 characters")
    ask.add_argument(
        "--gate",
        action="append",
        metavar="PATTERN",
        help="a gate to review: chain:gate, *:gate or * (repeatable; gate_review only)",
    )
    ask.add_argument("--repo", metavar="PATH", help="ask for this repo only")
    ask.add_argument("--work-item", metavar="ID", help="ask for this work item only")
    ask.add_argument("--decides", action="store_true", help="ask to decide rather than advise")
    ask.set_defaults(func=_cmd_request_role)

    read = subs.add_parser(
        "role-request", parents=[common_parser], help="a role request as a person decided it"
    )
    read.add_argument("id", help="the request id, rr_...")
    read.set_defaults(func=_cmd_role_request)

    grants = subs.add_parser("grants", parents=[common_parser], help="the grants agents hold")
    grants.add_argument("--all", action="store_true", help="revoked grants too")
    grants.set_defaults(func=_cmd_grants)

    revoke = subs.add_parser("revoke", parents=[common_parser], help="revoke a grant")
    revoke.add_argument("id", help="the grant id, gr_...")
    revoke.set_defaults(func=_cmd_revoke)
