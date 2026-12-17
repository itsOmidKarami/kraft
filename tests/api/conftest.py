import pytest


@pytest.fixture
def dist(tmp_path, monkeypatch):
    """A built SPA (`index.html` and one asset), pinned as `KRAFT_FRONTEND_DIST`.
    `client` pulls this fixture itself (via `request.getfixturevalue`) before its
    lifespan starts if a test lists both, so argument order between `client` and
    `dist` no longer matters."""
    dist = tmp_path / "fe-dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>kraft</title>")
    (dist / "assets" / "app.js").write_text("console.log(1)")
    monkeypatch.setenv("KRAFT_FRONTEND_DIST", str(dist))
    return dist


@pytest.fixture
def client_factory(tmp_path, monkeypatch):
    """`client_factory()`: a started app as a context manager, for a test that needs the server
    to start and stop (and to do something to the state around that)."""
    from support.api import _client

    return lambda: _client(tmp_path, monkeypatch)


@pytest.fixture
def retried(client, monkeypatch):
    """What the route handed `executor.retry`, instead of walking it."""
    from kraft import executor

    seen = {}

    async def fake(*args, **kwargs):
        seen.update(kwargs)
        return "completed"

    monkeypatch.setattr(executor, "retry", fake)
    return seen


@pytest.fixture
def no_walk(monkeypatch):
    """The walk a door starts (an applied verdict, an answer's resume):
    recorded by its keyword arguments, never run."""
    runs = []

    async def run(*args, **kw):
        runs.append(kw)
        return "completed"

    monkeypatch.setattr("kraft.executor.run", run)
    return runs
