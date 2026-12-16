import pytest

from kraft.acp.client import CLIENT_ENV


@pytest.fixture(autouse=True)
def _not_inside_an_acp_client(monkeypatch):
    """A test run by an ACP agent inherits the client's recursion marker; a client the test
    builds in this process must not read it as its own."""
    monkeypatch.delenv(CLIENT_ENV, raising=False)


@pytest.fixture
def asks_on(monkeypatch):
    """Asking the person on, with deadlines short enough for a test (the switch ships off)."""
    from kraft.acp import asks

    monkeypatch.setattr(asks, "ENABLED", True)
    monkeypatch.setattr(asks, "GRACE_S", 0.1)
    monkeypatch.setattr(asks, "RESEND_S", 0.05)
