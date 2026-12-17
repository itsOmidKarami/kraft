"""`/api/agents`: an agent asks for a role, a person decides, grants are listed and revoked.

Every route refuses a Kraft worker: a call carrying a worker's session never
takes a role, whatever else it says. Approving and rejecting are a person's,
in the web UI. On Kraft's own machine the caller headers are labels, so that
check is a label too (docs: Agents in Kraft, the trust model).
"""

from __future__ import annotations

import os

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict

from kraft import config as config_mod
from kraft import role_asks, store
from kraft.api import api_router, deps
from kraft.identity import AgentIdentity
from kraft.templates.models import GateNode


class AskRole(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    kind: str
    reason: str
    gates: list[str] | None = None
    repo: str | None = None
    work_item_id: str | None = None
    decides: bool = False
    session: str | None = None


class Approve(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: str = "once"
    who: str = "session"
    decides: bool = False
    gates: list[str] | None = None


class Reject(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str | None = None


def _not_a_worker(request: Request) -> deps.Caller:
    who = deps.caller(request)
    if who.worker_session is not None:
        raise HTTPException(403, "a Kraft worker never takes a role")
    return who


def _a_person(request: Request, what: str = "approves or rejects an agent's role") -> None:
    if _not_a_worker(request).by != "human":
        raise HTTPException(403, f"only a person {what}, in the web UI or a terminal of their own")


#: Off Kraft's machine a role is decided only on a session the web UI signed
#: in: the console, the MCP server and the VS Code extension can't.
BROWSER_ONLY = (
    "a role request is decided in the web UI, signed in from a browser; "
    "a browser signed in before this was recorded must sign out and in again"
)


def _from_a_browser(request: Request) -> None:
    # None: no session was checked (a loopback caller), where this is a label anyway
    if deps.session_kind(request) not in (None, "browser"):
        raise HTTPException(403, BROWSER_ONLY)


def _refused(exc: store.RoleRefused) -> HTTPException:
    return HTTPException(exc.status, str(exc))


def _gates_of(st) -> dict[str, list[GateNode]]:
    """Each chain an operator runs, with its gates."""
    if st.library is None:
        return {}
    out = {}
    for chain_id in st.library.run_chain_ids():
        resolved = deps.resolve_chain(st, chain_id)
        if resolved is not None:
            out[chain_id] = [n for n in resolved.chain.nodes if isinstance(n, GateNode)]
    return out


def _final_named(st, gates: list[str]) -> str | None:
    """The first pattern that names a chain's final review, which stays a person's."""
    for pattern in gates:
        if pattern == "*":
            continue
        for chain_id, nodes in _gates_of(st).items():
            if any(
                n.chain_finalized and store.gate_matches(pattern, chain_id, n.id) for n in nodes
            ):
                return pattern
    return None


def _gate_matches(st, gates: list[str] | None) -> list[dict]:
    """What each pattern matches today, final reviews left out, and whether
    a deciding agent can clear the gate (unset `auto_review_mode` decides)."""
    by_chain = _gates_of(st)
    return [
        {
            "pattern": pattern,
            "chains": [
                {
                    "chain": chain_id,
                    "gate": n.id,
                    "decides_effective": n.auto_review_mode != "checks_first",
                }
                for chain_id, nodes in by_chain.items()
                for n in nodes
                if not n.chain_finalized and store.gate_matches(pattern, chain_id, n.id)
            ],
        }
        for pattern in gates or ()
    ]


def _connected_repos(st) -> list[config_mod.RepoEntry]:
    try:
        return config_mod.load_repos(deps.repos_path(st))
    except config_mod.ConfigError:
        return []


def _item_repos(st, wid: str) -> list[str]:
    row = st.db.read(
        lambda c: c.execute("SELECT repo FROM work_items WHERE id = ?", (wid,)).fetchone()
    )
    members = st.db.read(lambda c: store.repos_for(c, wid))
    return [m["path"] for m in members] or ([row["repo"]] if row else [])


def _unsandboxed(st, request: dict) -> dict[str, list[str]]:
    """Per scope a person may grant, the connected repos it reaches that run unsandboxed."""
    entries = _connected_repos(st)
    bare = {os.path.realpath(os.path.expanduser(e.path)) for e in entries if e.unsandboxed}
    every = [e.path for e in entries]
    named = (
        _item_repos(st, request["work_item_id"])
        if request["work_item_id"]
        else ([request["repo"]] if request["repo"] else every)
    )
    reach = {"item": named, "repo": named, "once": named, "all": every}
    return {
        scope: [p for p in reach[scope] if os.path.realpath(os.path.expanduser(p)) in bare]
        for scope in request["scopes"]
    }


@api_router.post("/agents/role-requests")
async def ask_for_role(body: AskRole, request: Request):
    """An agent asks for a role. Answers at once: `pending`, or `granted`
    with the grant it already holds. A new request pages a person."""
    who = _not_a_worker(request)
    if who.agent is None:
        raise HTTPException(400, "only an agent asks for a role: this call names no harness")
    st = request.app.state
    repo = body.repo
    if body.work_item_id is not None:
        row = deps._work_item_row(st, body.work_item_id)
        repo = repo or row["repo"]
    if repo is not None:
        repo = deps.connected_or_422(st, repo).path
    if body.kind == "gate_review" and body.gates:
        final = _final_named(st, body.gates)
        if final is not None:
            raise HTTPException(422, f"{final} names the final review, which stays a person's")
    if body.session and who.agent.session and body.session != who.agent.session:
        raise HTTPException(
            422, f"session: the call says it is session {who.agent.session}, not {body.session}"
        )
    identity = AgentIdentity(who.agent.harness, body.name, who.agent.session or body.session)
    try:
        answer = await st.db.write(
            lambda c: store.create_role_request(
                c,
                identity=identity,
                kind=body.kind,
                gates=body.gates,
                repo=repo,
                work_item_id=body.work_item_id,
                reason=body.reason,
                decides=body.decides,
            )
        )
    except store.RoleRefused as exc:
        raise _refused(exc) from exc
    if answer.pop("new") and (notifier := getattr(st, "notifier", None)):
        notifier.send_notice(
            "agent_role_requested",
            f"An agent that says it is {identity.harness} asks for the {body.kind} role."
            " Approve or reject it on the board.",
            path="/settings/agents",
        )
    return answer


@api_router.get("/agents/role-requests")
async def list_role_requests(request: Request):
    """The pending role requests, newest first."""
    _not_a_worker(request)
    return {"requests": request.app.state.db.read(store.list_role_requests)}


@api_router.get("/agents/role-requests/{rid}")
async def get_role_request(rid: str, request: Request):
    """One role request, with what its gate patterns match today and, per
    scope a person may grant, the repos it reaches that run unsandboxed."""
    _not_a_worker(request)
    st = request.app.state
    found = st.db.read(lambda c: store.get_role_request(c, rid))
    if found is None:
        raise HTTPException(404, f"no role request {rid}")
    asker = AgentIdentity(found["harness"], found["name"], found["session"])
    return found | {
        "gate_matches": _gate_matches(st, found["gates"]),
        "unsandboxed": _unsandboxed(st, found),
        # Whether the asking session has made Kraft calls that aren't a role's own (edge case 8).
        "other_work": st.listening.other_work(asker),
    }


async def _decide(request: Request, rid: str, **decision) -> dict:
    _a_person(request)
    _from_a_browser(request)
    st = request.app.state
    try:
        answer = await st.db.write(lambda c: store.decide_role_request(c, rid, **decision))
    except store.RoleRefused as exc:
        raise _refused(exc) from exc
    # The asking session hears it now: on its event stream, and in a waiting inbox.
    q = answer["request"]
    asker = AgentIdentity(q["harness"], q["name"], q["session"])
    st.broadcaster.send_to(
        asker,
        {
            "frame": "live",
            "type": "role_decided",
            "payload": {
                "request_id": q["id"],
                "kind": q["kind"],
                "status": q["status"],
                "note": q["note"],
            },
            "created_at": q["decided_at"],
        },
    )
    st.listening.wake(asker)
    return answer


@api_router.post("/agents/role-requests/{rid}/approve")
async def approve_role_request(rid: str, body: Approve, request: Request):
    """A person grants the role, narrowing what was asked: scope, who it is
    for (this session or the agent), whether it decides, which gates."""
    return await _decide(
        request,
        rid,
        approve=True,
        scope=body.scope,
        who=body.who,
        decides=body.decides,
        gates=body.gates,
        note=None,
    )


@api_router.post("/agents/role-requests/{rid}/reject")
async def reject_role_request(rid: str, body: Reject, request: Request):
    """A person rejects the role; the agent reads the note."""
    return await _decide(
        request,
        rid,
        approve=False,
        scope="once",
        who="session",
        decides=False,
        gates=None,
        note=body.note,
    )


@api_router.get("/agents/grants")
async def list_grants(request: Request, include_revoked: bool = False):
    """Grants, newest first, each marked when a repo it reaches runs unsandboxed."""
    _not_a_worker(request)
    st = request.app.state
    grants = st.db.read(lambda c: store.list_grants(c, include_revoked=include_revoked))
    for g in grants:
        g["unsandboxed"] = any(_unsandboxed(st, g | {"scopes": [g["scope"]]}).values())
    return {"grants": grants}


@api_router.post("/agents/grants/{gid}/revoke")
async def revoke_grant(gid: str, request: Request):
    """A person revokes a grant: nothing goes to it from now on, and every
    ask it holds goes back to the person."""
    _a_person(request, "revokes a grant")

    def revoked(c):
        grant = store.revoke_grant(c, gid)
        role_asks.revoke_asks(c, gid)
        return grant

    try:
        return await request.app.state.db.write(revoked)
    except store.RoleRefused as exc:
        raise _refused(exc) from exc


def _an_agent(request: Request) -> AgentIdentity:
    """The asking agent session; a worker, or a caller naming no agent
    session, has no inbox."""
    who = deps.caller(request)
    if who.worker_session is not None:
        raise HTTPException(403, "a Kraft worker has no inbox")
    if who.agent is None or not who.agent.name or not who.agent.session:
        raise HTTPException(
            400,
            "only an agent has an inbox: send X-Kraft-Agent with a name and session"
            " (request_role returns them)",
        )
    return who.agent


def _its_open_ask(st, ask_id: str, who: AgentIdentity) -> dict:
    ask = st.db.read(lambda c: role_asks.ask_of(c, ask_id))
    if ask is None:
        raise HTTPException(404, f"no ask {ask_id}")
    if not role_asks.mine(ask, who):
        raise HTTPException(403, f"{ask_id} was given to another agent")
    if ask["outcome"] is not None:
        raise HTTPException(409, f"{ask_id} is closed: {ask['outcome']}")
    return ask


@api_router.get("/agents/inbox")
async def get_inbox(request: Request, wait_s: int = 0):
    """This session's open asks and role decisions it hasn't seen, without
    item text. With `wait_s`, waits up to that long for something to come."""
    who = _an_agent(request)
    if not 0 <= wait_s <= role_asks.WAIT_MAX_S:
        raise HTTPException(422, f"wait_s: 0 to {role_asks.WAIT_MAX_S}")
    st = request.app.state
    answer = await st.db.write(lambda c: role_asks.inbox(c, who))
    if wait_s and not answer["asks"] and not answer["role_decisions"]:
        await st.listening.wait(who, wait_s)
        answer = await st.db.write(lambda c: role_asks.inbox(c, who))
    return answer


@api_router.get("/agents/asks/{ask_id}")
async def get_ask(ask_id: str, request: Request):
    """The ask itself; reading it takes it."""
    who = _an_agent(request)
    st = request.app.state
    ask = _its_open_ask(st, ask_id, who)
    await st.db.write(lambda c: role_asks.take_ask(c, ask_id))
    return role_asks.ask_view(st, ask)


class Decline(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str | None = None


@api_router.post("/agents/asks/{ask_id}/decline")
async def decline_ask(ask_id: str, body: Decline, request: Request):
    """The agent abstains: the gate goes to the person, who is paged, unless a
    person decided it first."""
    who = _an_agent(request)
    st = request.app.state
    _its_open_ask(st, ask_id, who)
    outcome = await st.db.write(lambda c: role_asks.decline(c, ask_id, body.note))
    return {"ask_id": ask_id, "outcome": outcome}


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: str


@api_router.post("/agents/asks/{ask_id}/answer")
async def answer_question(ask_id: str, body: Answer, request: Request):
    """The agent answers the question its ask is about. Under a deciding
    grant the answer resumes the item as the agent; under an advising one
    it is shown to the person, who chooses whether to send it."""
    from kraft.api.routes import lifecycle

    text = role_asks.cut_answer(body.answer.strip())
    if not text:
        raise HTTPException(400, "an answer is required")
    st = request.app.state
    if (refused := role_asks.question_refusal(st, ask_id, deps.caller(request))) is not None:
        await role_asks.refuse(st, ask_id, refused)
    ask = st.db.read(lambda c: role_asks.ask_of(c, ask_id))
    grant = st.db.read(lambda c: store.get_grant(c, ask["grant_id"]))
    if not grant["decides"]:

        def advised(c) -> bool:
            # The advised hand-back is written even after the deadline paged:
            # it carries the answer the person may send.
            current = role_asks.ask_of(c, ask_id)
            if not role_asks.close_ask(c, ask_id, "answered"):
                return False
            role_asks.hand_answer_back(c, current, text)
            return True

        if not await st.db.write(advised):
            raise HTTPException(409, f"{ask_id} closed before the answer arrived")
        return {"ask_id": ask_id, "outcome": "advised"}
    answer = await lifecycle.resume_work_item(
        ask["work_item_id"], lifecycle.Resume(steer=text, ask_id=ask_id), request
    )
    queued = answer.get("status") in ("queued", "blocked")
    return answer | {"ask_id": ask_id, "outcome": "queued" if queued else "answered"}
