"""A sign-in's kind: what the server records, and what it lets that session do."""

from __future__ import annotations

import pytest
from support.sign_in import set_password

from kraft import auth as auth_mod

pytestmark = pytest.mark.api_client(peer=("10.0.0.5", 54321))


def _kinds(client) -> list[str]:
    return client.portal.call(
        lambda: client.app.state.db.read(
            lambda c: [r[0] for r in c.execute("SELECT kind FROM auth_sessions")]
        )
    )


@pytest.mark.parametrize(
    ("body", "kind"),
    [
        ({}, "unknown"),
        ({"kind": "browser"}, "browser"),
        ({"kind": "console"}, "console"),
        ({"kind": "mcp"}, "mcp"),
    ],
    ids=["none-sent-is-unknown", "web-ui", "console", "mcp"],
)
def test_a_sign_in_stores_the_kind_it_names(client, monkeypatch, body, kind):
    set_password(client, monkeypatch)
    assert client.post("/api/login", json={"password": "hunter2", **body}).status_code == 200
    assert _kinds(client) == [kind]


@pytest.mark.parametrize("kind", ["root", "unknown"], ids=["made-up", "claims-unknown"])
def test_an_unnamed_kind_is_refused_and_stores_nothing(client, monkeypatch, kind):
    set_password(client, monkeypatch)
    resp = client.post("/api/login", json={"password": "hunter2", "kind": kind})
    assert resp.status_code == 422
    assert _kinds(client) == []


async def test_touch_session_answers_a_live_sessions_kind_and_none_for_an_unknown_token(
    database,
):
    await database.write(
        lambda c: auth_mod.create_session(c, "t", label="l", ip="", expiry_days=1, kind="mcp")
    )
    assert await database.write(lambda c: auth_mod.touch_session(c, "t")) == "mcp"
    assert await database.write(lambda c: auth_mod.touch_session(c, "other")) is None
