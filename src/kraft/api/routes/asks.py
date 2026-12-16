"""A person's answer to an ACP agent's ask (agent chat, part 5).

Only a browser answers. There is no MCP tool and no CLI verb for it, and it is not among the
routes a worker's channel reaches (`worker.callback.ROUTES`). A request that says it is a
worker or a client is refused here, and one with nothing a browser sends is refused too: the
perimeter only turns away a cross-site `Origin`, and a header-less call passes it.

This is a second lock, not a boundary. An agent that runs outside a sandbox can send any
header, and a person who runs one so is trusted to have decided that."""

from __future__ import annotations

import re

from fastapi import HTTPException, Request
from pydantic import BaseModel

from kraft import asks as asks_mod
from kraft import store
from kraft.api import api_router, deps, perimeter

_DEVICE = re.compile(r"[A-Za-z0-9._-]{8,64}")
_AGENT_MAX = 200


class AskAnswer(BaseModel):
    allow: bool
    #: The browser's own id (it keeps one per browser): the record names it.
    device: str
    #: The digest of the arguments the card showed (`input_sha` in the chat's ask): an answer for
    #: any other arguments is refused, so an answer is only ever to what the person saw.
    sha: str


def _refuse_non_browsers(request: Request) -> None:
    if any(request.headers.get(h) for h in deps.CALLER_HEADERS):
        raise HTTPException(403, "an ask is answered from the browser, by a person")
    if not perimeter._from_a_browser(request):
        raise HTTPException(403, "an ask is answered from the browser, by a person")


@api_router.post("/work-items/{wid}/asks/{ask_id}/answer")
async def answer_ask(wid: str, ask_id: str, body: AskAnswer, request: Request):
    """Allow or deny the tool call an agent asked about, once.

    The first answer wins. An ask that was answered, ended with its turn or ran out of time
    answers 409 with its state, and an id the item does not have answers 404."""
    _refuse_non_browsers(request)
    if not _DEVICE.fullmatch(body.device):
        raise HTTPException(
            422, "device must be 8 to 64 letters, digits, dots, dashes or underscores"
        )
    st = request.app.state
    deps._work_item_row(st, wid)
    held = st.db.read(lambda c: store.asks.get(c, wid, ask_id))
    if held is not None and held["input_sha"] != body.sha:
        raise HTTPException(409, "this answer is not for the arguments the ask holds")
    got = await asks_mod.answer(
        st.db,
        wid,
        ask_id,
        allow=body.allow,
        device_id=body.device,
        device_agent=(request.headers.get("user-agent") or "")[:_AGENT_MAX] or None,
    )
    if got.state == "unknown":
        raise HTTPException(404, f"unknown ask {ask_id!r}")
    if not got.won:
        raise HTTPException(409, got.why or f"this ask is {got.state}")
    return {"id": ask_id, "state": got.state}
