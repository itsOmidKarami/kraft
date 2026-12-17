"""The route a person answers an ask through: browser-only, first answer wins, late ones refused."""

from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from support.permissions import (
    events_of,
    seed_message,
    seed_session,
    templates_dir,  # noqa: F401 -- the fixture
)

from kraft import asks as asks_mod
from kraft import store
from kraft.remote.local_link import SendResult
from kraft.worker import callback

_BROWSER = {"sec-fetch-site": "same-origin", "user-agent": "Mozilla/5.0 (test)"}
_DEVICE = "device-0001"


class _Link:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    def has_control(self, ref: str) -> bool:
        return True

    async def send(self, ref: str, body: dict) -> SendResult:
        self.sent.append(body)
        return SendResult(True)


@pytest.fixture
def pending(client):
    """Item `w1` with an escalation turn `s1`, one ask in it, and a desk to carry the answer."""
    seed_session(hook_point="escalation")
    seed_message()
    link = _Link()
    asks_mod.open_desk(client.app.state.db, link, "w1", "s1")

    def make(ask_s: float = 300.0) -> str:
        with (
            closing(sqlite3.connect(Path(os.environ["KRAFT_RUN_DIR"]) / "orchestrator.db")) as c,
            c,
        ):
            c.row_factory = sqlite3.Row
            return store.asks.create(
                c,
                "w1",
                session_id="s1",
                node_id="implementation",
                frame_id="ask-1",
                call_id="c1",
                tools=["Bash"],
                title="ls",
                text='{"command":"ls"}',
                sha="sha",
                why="Bash is not in the allowed tools",
                ask_s=ask_s,
            )

    yield make, link
    asks_mod.drop_all()


def _answer(client, ask_id, *, allow=True, wid="w1", headers=_BROWSER, device=_DEVICE, sha="sha"):
    return client.post(
        f"/api/work-items/{wid}/asks/{ask_id}/answer",
        json={"allow": allow, "device": device, "sha": sha},
        headers=headers,
    )


def _row(ask_id):
    with closing(sqlite3.connect(Path(os.environ["KRAFT_RUN_DIR"]) / "orchestrator.db")) as c:
        c.row_factory = sqlite3.Row
        return dict(c.execute("SELECT * FROM agent_asks WHERE id = ?", (ask_id,)).fetchone())


def test_a_browser_answers_and_the_driver_is_told_what_the_person_saw(client, pending):
    make, link = pending
    ask_id = make()
    got = _answer(client, ask_id, allow=True)
    assert got.status_code == 200 and got.json() == {"id": ask_id, "state": "allowed"}
    row = _row(ask_id)
    assert (row["state"], row["decided_by"], row["device_id"]) == ("allowed", "person", _DEVICE)
    assert row["device_agent"] == "Mozilla/5.0 (test)"
    assert link.sent == [
        {"t": "answer", "id": "ask-1", "allow": True, "sha": "sha", "by": "person"}
    ]
    [decision] = events_of(client, "permission_decision")
    assert (decision["decision"], decision["decided_by"]) == ("allow", "person")


@pytest.mark.parametrize(
    "headers",
    [
        pytest.param({**_BROWSER, "x-kraft-session-id": "w1/s1"}, id="a-worker-session"),
        pytest.param({**_BROWSER, "x-kraft-client": "mcp"}, id="a-client"),
        pytest.param({**_BROWSER, "x-kraft-client": "agent-shell"}, id="an-agents-shell"),
        pytest.param({**_BROWSER, "x-kraft-agent": "harness=claude"}, id="a-named-agent"),
        pytest.param({}, id="nothing-a-browser-sends"),
        pytest.param({"user-agent": "curl/8"}, id="curl"),
    ],
)
def test_only_a_browser_answers(client, pending, headers):
    make, link = pending
    ask_id = make()
    assert _answer(client, ask_id, headers=headers).status_code == 403
    assert _row(ask_id)["state"] == "pending" and link.sent == []


def test_a_cross_site_page_cannot_answer(client, pending):
    make, link = pending
    ask_id = make()
    got = _answer(client, ask_id, headers={**_BROWSER, "origin": "https://evil.example"})
    assert got.status_code == 403 and _row(ask_id)["state"] == "pending"


def test_the_first_answer_wins_and_the_second_is_told_the_state(client, pending):
    make, link = pending
    ask_id = make()
    assert _answer(client, ask_id, allow=False).status_code == 200
    late = _answer(client, ask_id, allow=True)
    assert late.status_code == 409 and "denied" in late.json()["detail"]
    assert _row(ask_id)["state"] == "denied" and len(link.sent) == 1


def test_a_late_answer_is_refused_as_expired(client, pending):
    make, link = pending
    ask_id = make(ask_s=-1.0)
    got = _answer(client, ask_id)
    assert got.status_code == 409 and "expired" in got.json()["detail"]
    assert (_row(ask_id)["state"], _row(ask_id)["decided_by"]) == ("expired", "timeout")
    # The answer lost to the clock, and no timer ran: the driver is told, as `_lapse` would.
    assert [(f["allow"], f["by"]) for f in link.sent] == [(False, "timeout")]


def test_an_ask_of_another_item_or_no_ask_is_not_found(client, pending):
    make, link = pending
    ask_id = make()
    seed_session(wid="w2", sid="s9", hook_point="escalation")
    assert _answer(client, ask_id, wid="w2").status_code == 404
    assert _answer(client, "nope").status_code == 404
    assert _row(ask_id)["state"] == "pending"


@pytest.mark.parametrize("device", ["", "short", "has space!!", "x" * 65])
def test_the_device_is_a_browsers_own_id(client, pending, device):
    make, _ = pending
    assert _answer(client, make(), device=device).status_code == 422


def test_the_answer_route_is_not_one_a_worker_can_reach():
    scope = callback.SessionScope("s1", "w1")
    path = "/api/work-items/w1/asks/abc/answer"
    assert not callback.allowed(scope, "POST", path, thread_owner=lambda _: None)
    assert not any(p.fullmatch(path) for _, p, _ in callback.ROUTES)


def test_an_answer_for_other_arguments_than_the_ask_holds_decides_nothing(client, pending):
    make, link = pending
    ask_id = make()
    got = _answer(client, ask_id, sha="not-the-digest")
    assert got.status_code == 409 and "arguments" in got.json()["detail"]
    assert _row(ask_id)["state"] == "pending" and link.sent == []


def _shown(client):
    [listed] = [i for i in client.get("/api/work-items").json()["items"] if i["id"] == "w1"]
    detail = client.get("/api/work-items/w1").json()
    return (listed["display_status"], detail["display_status"], listed["chat_state"])


def test_a_pending_ask_counts_under_needs_you_on_the_list_and_the_detail_until_it_is_answered(
    client, pending
):
    make, _ = pending
    before = _shown(client)
    assert before[:2] == ("running", "running")  # nothing is asked: the item is just running
    ask_id = make()
    assert _shown(client) == ("needs_you", "needs_you", "asking")
    assert _answer(client, ask_id).status_code == 200
    assert _shown(client)[:2] == before[:2] and _shown(client)[2] != "asking"
