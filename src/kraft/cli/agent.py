"""`kraft agent`: an agent asks Kraft for a role, reads and answers the asks
it is given, and grants are listed and revoked.

The same client functions as the MCP tools `request_role`,
`get_role_request`, `get_inbox`, `get_ask`, `decline_ask` and
`answer_question`. Approving and
rejecting a request is a person's, in the web UI, so no verb here does it."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import time

from kraft import client, identity, render, role_asks
from kraft.cli import common
from kraft.client import remote, transport

#: The watcher gives up after this long without the server (edge case 12).
RECONNECT_GIVE_UP_S = 120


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


def _refused(sentence: str) -> transport.ClientError:
    return transport.ClientError(f"kraft: {sentence}", kind=transport.Failure.REFUSED)


def _speak_as(ns: argparse.Namespace) -> None:
    """Set the identity (`--as`) and the server (`--server`) for this call."""
    if ns.as_:
        name, _, session = ns.as_.partition("/")
        if not re.fullmatch(identity.NAME_PATTERN, name) or not re.fullmatch(
            identity.SESSION_PATTERN, session
        ):
            raise _refused("--as: NAME/SESSION, as request_role returned them")
        harness = identity.slug(transport.agent_shell() or "")
        if not harness:
            raise _refused(
                "only an agent listens: run this from the agent's shell or its background monitor"
            )
        os.environ["KRAFT_AGENT"] = identity.format(identity.AgentIdentity(harness, name, session))
    elif not os.environ.get("KRAFT_AGENT"):
        raise _refused("--as NAME/SESSION: the name and session request_role returned")
    ns.server = remote.mcp_server(ns.server)
    if ns.server:
        # The MCP server's own sign-in (`kraft admin mcp --server URL --sign-in`).
        transport.set_remote(remote.mcp_target(ns.server))


def _print_frame(frame: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(frame), flush=True)
    elif (line := role_asks.inbox_line(frame)) is not None:
        print(line, flush=True)


def _inbox_lines(box: dict) -> list[str]:
    return [
        role_asks.ask_line(a["ask_id"], a["kind"], a["gate"], a["work_item"], a["answer_by"])
        for a in box["asks"]
    ] + [f"role {d['request_id']} {d['status']}" for d in box["role_decisions"]]


async def follow(
    *,
    after: int = 0,
    as_json: bool = False,
    server: str | None = None,
    clock=time.monotonic,
    sleep=asyncio.sleep,
) -> int:
    """Print every new ask and decision until the server is gone for
    `RECONNECT_GIVE_UP_S`: the exit code. Each (re)connect reads the inbox
    first, for what has no seq, then streams from the last seq it saw. With
    `server`, each one reads the stored session again, so a new sign-in
    reaches a running watcher, and a session the server rejects ends it."""
    printed: set[str] = set()
    last, first, lost, tries = after, True, None, 0
    while True:
        target = None
        try:
            if server:
                target = remote.mcp_target(server)
                transport.set_remote(target)
            box = await client.inbox()
            lost, tries = None, 0
            if as_json:
                print(json.dumps(box), flush=True)
            else:
                for line in _inbox_lines(box):
                    if line not in printed:
                        printed.add(line)
                        print(line, flush=True)
            if first:
                last, first = max(last, box["seq"]), False
            async for frame in client.stream_events(last):
                last = max(last, frame.get("seq") or 0)
                line = role_asks.inbox_line(frame)
                if not as_json and line in printed:
                    continue
                if line is not None:
                    printed.add(line)
                _print_frame(frame, as_json)
        except transport.ClientError as exc:
            if target is not None and exc.kind == transport.Failure.UNAUTHORIZED:
                print(transport.refusal(remote.mcp_session_ended(target)), file=sys.stderr)
                return 1
        now = clock()
        lost = now if lost is None else lost
        if now - lost >= RECONNECT_GIVE_UP_S:
            print(
                f"kraft: lost the Kraft server at {transport.base_url()} for 2 minutes;"
                " run `kraft agent inbox -f` again once it is back",
                file=sys.stderr,
            )
            return 1
        await sleep(min(2**tries, 15))
        tries += 1


def _cmd_inbox(ns: argparse.Namespace) -> None:
    _speak_as(ns)
    if ns.follow:
        sys.exit(asyncio.run(follow(as_json=ns.json, server=ns.server)))
    box = asyncio.run(client.inbox(ns.wait or 0))
    common.emit(box, lambda b: "\n".join(_inbox_lines(b)) or "nothing for you", ns.json)


def _render_question(a: dict) -> str:
    return "\n".join(
        [
            f"ask: {a['ask_id']}",
            f"work item: {a['work_item']}",
            f"question on: {a['node'] or '-'}",
            f"answer by: {a['answer_by']}",
            f"decides: {'yes' if a['decides'] else 'no, it advises'}",
            f"reply: {a['reply']}",
            "",
            a["instructions"],
            "",
            a["question"]["text"],
        ]
    )


def _render_ask(a: dict) -> str:
    if a.get("kind") == "questions":
        return _render_question(a)
    lines = [
        f"ask: {a['ask_id']}",
        f"work item: {a['work_item']}",
        f"gate: {a['gate']}",
        f"artifact: {a['artifact'] or '-'}",
        f"round: {a['round']}",
        f"answer by: {a['answer_by']}",
        f"decides: {'yes' if a['decides'] else 'no, it advises'}",
        f"reply: {a['reply']}",
        "",
        a["instructions"],
        "",
        (a["document"] or {}).get("text") or "",
    ]
    for r in a["previous_rounds"]:
        lines += ["", f"{r['verdict']} by {r['by']}:", r["note"]]
    return "\n".join(lines)


def _cmd_ask(ns: argparse.Namespace) -> None:
    _speak_as(ns)
    common.emit(asyncio.run(client.get_ask(ns.id)), _render_ask, ns.json)


def _cmd_decline(ns: argparse.Namespace) -> None:
    _speak_as(ns)
    common.emit(
        asyncio.run(client.decline_ask(ns.id, ns.note)),
        lambda r: f"declined {r['ask_id']}",
        ns.json,
    )


def _cmd_answer(ns: argparse.Namespace) -> None:
    _speak_as(ns)
    common.emit(
        asyncio.run(client.answer_question(ns.id, ns.answer)),
        lambda r: f"{r['outcome']} {r['ask_id']}",
        ns.json,
    )


def _cmd_channel(ns: argparse.Namespace) -> None:
    from kraft import channel

    channel.serve_stdio(server=remote.mcp_server(ns.server))


def _speaker(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--as",
        dest="as_",
        metavar="NAME/SESSION",
        help="the agent and session request_role returned (needs an agent's shell)",
    )
    parser.add_argument(
        "--server",
        metavar="URL",
        help="a remote Kraft, through `kraft admin mcp --server URL --sign-in`'s stored session",
    )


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

    inbox = subs.add_parser(
        "inbox",
        parents=[common_parser],
        help="the asks and role decisions Kraft has for this agent session",
    )
    inbox.add_argument(
        "-f",
        "--follow",
        action="store_true",
        help="keep printing one line per new ask or decision (for a background monitor)",
    )
    inbox.add_argument(
        "--wait", type=int, metavar="SECONDS", help="wait up to this long (at most 25)"
    )
    _speaker(inbox)
    inbox.set_defaults(func=_cmd_inbox)

    ask_cmd = subs.add_parser("ask", parents=[common_parser], help="read an ask, which takes it")
    ask_cmd.add_argument("id", help="the ask id, ask_...")
    _speaker(ask_cmd)
    ask_cmd.set_defaults(func=_cmd_ask)

    decline = subs.add_parser(
        "decline", parents=[common_parser], help="decline an ask: the gate goes to the person"
    )
    decline.add_argument("id", help="the ask id, ask_...")
    decline.add_argument("--note", help="why")
    _speaker(decline)
    decline.set_defaults(func=_cmd_decline)

    answer = subs.add_parser(
        "answer",
        parents=[common_parser],
        help="answer a question ask: it resumes the item, or goes to the person to send",
    )
    answer.add_argument("id", help="the ask id, ask_...")
    answer.add_argument("--answer", required=True, help="the answer")
    _speaker(answer)
    answer.set_defaults(func=_cmd_answer)

    # No `common` parent: stdout is the MCP pipe, so there is no `--json`.
    chan = subs.add_parser(
        "channel",
        help="push this Claude Code session's Kraft asks into it (run by Claude Code, not by hand)",
    )
    chan.add_argument(
        "--server",
        metavar="URL",
        help="a remote Kraft, through `kraft admin mcp --server URL --sign-in`'s stored session",
    )
    chan.set_defaults(func=_cmd_channel)
