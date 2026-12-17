"""Helpers for tests that sign in over the API or answer a client's HTTP by hand."""

from __future__ import annotations

import httpx

from kraft import auth as auth_mod
from kraft import client


def set_password(client_, monkeypatch) -> None:
    """Turn the auth gate on with the password `hunter2`."""
    st = client_.app.state
    monkeypatch.setattr(
        st, "access", {**st.access, "password_hash": auth_mod.hash_password("hunter2")}
    )


def mock_http(monkeypatch, handler) -> None:
    """Every `httpx.AsyncClient` the client transport makes answers through `handler`."""
    real = httpx.AsyncClient
    monkeypatch.setattr(
        client.transport.httpx,
        "AsyncClient",
        lambda **kw: real(**{**kw, "transport": httpx.MockTransport(handler)}),
    )
