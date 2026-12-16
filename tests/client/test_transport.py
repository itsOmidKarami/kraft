"""The wire's envelope: what a refused call reads as at either front door."""

from __future__ import annotations

import ast
import asyncio
from pathlib import Path

import httpx
import pytest

from kraft import client


@pytest.mark.parametrize(
    "exc, line",
    [
        (ValueError("kraft 404: unknown work item"), "kraft: 404: unknown work item"),
        (ValueError("kraft: no gate is pending on w1"), "kraft: no gate is pending on w1"),
        (
            PermissionError("a worker session cannot act on its own work item (w1)."),
            "kraft: a worker session cannot act on its own work item (w1).",
        ),
    ],
    ids=["api-status", "client-check", "worker-guard"],
)
def test_a_refusal_reads_kraft_once(exc, line):
    """The CLI prints this line and MCP hands it to the agent. A message that
    already led with `kraft` once printed as `kraft: kraft 404: ...`."""
    assert client.refusal(exc) == line


@pytest.mark.parametrize(
    "body, line",
    [
        ({"detail": "unknown work item"}, "unknown work item"),
        (
            {
                "detail": [
                    {
                        "type": "literal_error",
                        "loc": ["body", "label"],
                        "msg": "Input should be 'nit'",
                    },
                    {"type": "missing", "loc": ["body", "body"], "msg": "Field required"},
                    {
                        "type": "int_parsing",
                        "loc": ["query", "after"],
                        "msg": "Input should be an int",
                    },
                ]
            },
            "label: Input should be 'nit'; body: Field required; after: Input should be an int",
        ),
        ("plain text", "plain text"),
    ],
    ids=["kraft-detail", "pydantic-list", "not-json-object"],
)
def test_an_answers_reason_is_one_line(body, line):
    """FastAPI's 422 for a body that does not fit is a list of pydantic
    errors; it reached the CLI and MCP as a Python repr."""
    assert client.detail_of(body) == line


def test_a_models_own_refusal_reads_without_pydantics_prefix():
    """`kraft item comment --lines 4-2` printed `422: Value error, start_line
    must be ...`: the sentence is Kraft's, the "Value error, " pydantic's."""
    body = {
        "detail": [
            {
                "type": "value_error",
                "loc": ["body"],
                "msg": "Value error, start_line must be >= 1 and <= end_line",
            }
        ]
    }
    assert client.detail_of(body) == "start_line must be >= 1 and <= end_line"


def test_a_connect_the_server_has_not_answered_in_time_says_it_may_still_save(monkeypatch):
    """The client gave up at 30 s while the probe ran on for up to 120, then
    saved: a raw ReadTimeout, then "already connected"."""
    from kraft import detect
    from kraft.client import actions

    async def slow(self, method, url, **kw):
        assert kw["timeout"] > detect._PROBE_TIMEOUT_S * 2
        raise httpx.ReadTimeout("slow", request=httpx.Request(method, url))

    monkeypatch.setattr(httpx.AsyncClient, "request", slow)
    with pytest.raises(ValueError, match="check `kraft repo list`"):
        asyncio.run(actions.ensure_repo("/tmp"))
    with pytest.raises(ValueError, match="did not answer POST /repos/probe in time"):
        asyncio.run(actions.probe_repo("/tmp"))


HOSTILE = "../../etc/passwd"
ENCODED = "..%2F..%2Fetc%2Fpasswd"


def _serve(monkeypatch, handler) -> None:
    """Point the client at `handler` instead of a server."""
    monkeypatch.setattr(
        client.transport,
        "http",
        lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://k"),
    )


@pytest.fixture
def sent(monkeypatch):
    """Every request path the client puts on the wire, as sent, each one
    answered `{}`."""
    paths = []

    def answer(request):
        paths.append(request.url.raw_path.decode())
        return httpx.Response(200, json={})

    monkeypatch.delenv("KRAFT_WORK_ITEM_ID", raising=False)
    monkeypatch.setenv("KRAFT_CLIENT", "cli")
    _serve(monkeypatch, answer)
    return paths


@pytest.mark.parametrize(
    ("call", "path"),
    [
        (lambda: client.get_work_item(HOSTILE), f"/api/work-items/{ENCODED}"),
        (lambda: client.pause(work_item_id=HOSTILE), f"/api/work-items/{ENCODED}/pause"),
        (lambda: client.events(HOSTILE), f"/api/work-items/{ENCODED}/events"),
        (
            lambda: client.approve_gate(work_item_id=HOSTILE, gate=".."),
            f"/api/work-items/{ENCODED}/gates/%2E%2E/approve",
        ),
        (lambda: client.reply_to_thread(HOSTILE, "b"), f"/api/threads/{ENCODED}/replies"),
        (lambda: client.resolve_thread(".."), "/api/threads/%2E%2E/resolve"),
        (lambda: client.document("attachment:w1:spec"), "/api/documents/attachment%3Aw1%3Aspec"),
        (lambda: client.harness(HOSTILE), f"/api/harnesses/profiles/{ENCODED}"),
        (
            lambda: client.cancel_preview(HOSTILE),
            f"/api/work-items/{ENCODED}/cancel-preview",
        ),
    ],
    ids=[
        "item",
        "action",
        "events",
        "gate",
        "thread",
        "dot-segment",
        "doc",
        "profile",
        "cancel-preview",
    ],
)
def test_an_id_is_one_path_segment_whatever_it_holds(sent, call, path):
    """Unencoded, httpx resolved the dot segments before sending: MCP's
    `get_work_item("../../etc/passwd")` became `GET /etc/passwd`, and
    `x/../<other>` reached another item's route."""
    asyncio.run(call())
    assert sent[0].split("?")[0] == path


@pytest.mark.parametrize(
    ("status", "kind"),
    [
        (401, client.Failure.UNAUTHORIZED),
        (404, client.Failure.NOT_FOUND),
        (409, client.Failure.REFUSED),
        (422, client.Failure.REFUSED),
        (500, client.Failure.SERVER_ERROR),
    ],
    ids=["401", "404", "409", "422", "500"],
)
def test_a_refused_call_says_what_kind_of_refusal_it_is(monkeypatch, status, kind):
    """The console tells gone from refused from broken by kind, never by
    parsing the sentence; the sentence is the one the CLI always printed."""
    _serve(monkeypatch, lambda request: httpx.Response(status, json={"detail": "no"}))
    with pytest.raises(client.ClientError) as caught:
        asyncio.run(client.get_work_item("w1"))
    assert (caught.value.kind, caught.value.status, str(caught.value)) == (
        kind,
        status,
        f"kraft {status}: no",
    )


def _raising(exc_type):
    def handler(request):
        raise exc_type("down", request=request)

    return handler


@pytest.mark.parametrize(
    ("handler", "kind", "said"),
    [
        (_raising(httpx.ConnectError), client.Failure.UNREACHABLE, "no Kraft server at "),
        (
            _raising(httpx.ReadTimeout),
            client.Failure.INTERRUPTED,
            "Kraft did not answer GET /work-items/w1 in time; it may still finish it",
        ),
        (
            _raising(httpx.ReadError),
            client.Failure.INTERRUPTED,
            "lost the connection to Kraft during GET /work-items/w1; it may still finish it",
        ),
        (
            _raising(httpx.RemoteProtocolError),
            client.Failure.INTERRUPTED,
            "lost the connection to Kraft during GET /work-items/w1; it may still finish it",
        ),
        (
            lambda request: httpx.Response(200, text="<html>proxy</html>"),
            client.Failure.BAD_RESPONSE,
            "kraft 200: the answer was not JSON",
        ),
    ],
    ids=["connect", "timeout", "dropped", "protocol", "not-json"],
)
def test_a_call_with_no_usable_answer_is_one_sentence(monkeypatch, handler, kind, said):
    """A server restarting under a call, or a proxy answering for it, reached
    the CLI and MCP as an httpx or JSON traceback."""
    _serve(monkeypatch, handler)
    with pytest.raises(client.ClientError) as caught:
        asyncio.run(client.get_work_item("w1"))
    assert caught.value.kind == kind
    assert said in str(caught.value)


def test_the_client_raises_no_bare_value_error():
    """The console catches `ClientError` and lets anything else crash as a
    bug, so a refusal raised as a plain ValueError would crash it. It pins
    literal raises only; an implicit ValueError from json parsing is not caught."""
    bare = [
        f"{path.name}:{node.lineno}"
        for path in sorted(Path(client.__file__).parent.glob("*.py"))
        for node in ast.walk(ast.parse(path.read_text()))
        if isinstance(node, ast.Raise)
        and isinstance(node.exc, ast.Call)
        and getattr(node.exc.func, "id", None) == "ValueError"
    ]
    assert bare == []


_ELSEWHERE = httpx.Response(200, json={"run_dir": "/elsewhere"})


@pytest.mark.parametrize(
    ("call", "kind", "answer"),
    [
        (lambda: client.health(), client.Failure.OTHER_INSTANCE, _ELSEWHERE),
        (
            lambda: client.reject_gate("  ", "spec_approval", "w1"),
            client.Failure.REFUSED,
            _ELSEWHERE,
        ),
        (lambda: client.get_work_item(), client.Failure.REFUSED, _ELSEWHERE),
        (
            lambda: client.update_repo("/r", {}),
            client.Failure.SERVER_ERROR,
            httpx.Response(500, text="Internal Server Error"),
        ),
        (
            lambda: client.update_repo("/r", {}),
            client.Failure.BAD_RESPONSE,
            httpx.Response(200, text="<html>proxy</html>"),
        ),
        (
            lambda: client.pause(work_item_id="w1"),
            client.Failure.BAD_RESPONSE,
            httpx.Response(200, text="<html>proxy</html>"),
        ),
        (
            lambda: client.update_available(),
            client.Failure.BAD_RESPONSE,
            httpx.Response(200, json=["not", "an", "object"]),
        ),
    ],
    ids=[
        "other-instance",
        "blank-note",
        "no-item",
        "text-500",
        "text-200-patch",
        "text-200-post",
        "update-not-object",
    ],
)
def test_a_refusal_the_client_makes_itself_is_a_client_error(
    monkeypatch, tmp_path, call, kind, answer
):
    """The client's own checks refuse before or after a request; the console
    tells them from a crash the same way it does a server's refusal."""
    monkeypatch.delenv("KRAFT_WORK_ITEM_ID", raising=False)
    monkeypatch.chdir(tmp_path)  # not a Kraft worktree, so no item to default to
    _serve(monkeypatch, lambda request: answer)
    with pytest.raises(client.ClientError) as caught:
        asyncio.run(call())
    assert caught.value.kind == kind


def test_update_available_asks_for_the_channel_given(sent):
    """The console's top line names a waiting release; with no channel the
    server answers for the installed one's."""
    asyncio.run(client.update_available())
    asyncio.run(client.update_available("beta"))
    assert sent == ["/api/update", "/api/update?channel=beta"]


def test_a_remote_client_sends_the_session_cookie_and_never_reads_the_token(
    remote_server, tmp_path, monkeypatch
):
    """Anti-goal: the mcp-token never reaches a server given by --server."""
    from kraft import auth

    monkeypatch.setenv("KRAFT_RUN_DIR", str(tmp_path))
    auth.ensure_mcp_token(tmp_path)  # there is a token on this machine

    def forbidden(*_):
        raise AssertionError("a remote client must not read the mcp-token")

    monkeypatch.setattr(auth, "read_mcp_token", forbidden)
    session = client.transport.http()
    # httpx drops a scheme's default port from the URL it sends to
    assert str(session.base_url).rstrip("/") == "https://kraft.example"
    assert session.headers["cookie"] == "kraft_session=tok-1"
    assert "authorization" not in session.headers
    assert session.follow_redirects is False


def test_a_local_client_still_sends_the_token(tmp_path, monkeypatch):
    from kraft import auth

    monkeypatch.setenv("KRAFT_RUN_DIR", str(tmp_path))
    token = auth.ensure_mcp_token(tmp_path)
    session = client.transport.http()
    assert session.headers["authorization"] == f"Bearer {token}"
    assert "cookie" not in session.headers


def _mock_http(monkeypatch, handler):
    real = httpx.AsyncClient
    monkeypatch.setattr(
        client.transport.httpx,
        "AsyncClient",
        lambda **kw: real(**{**kw, "transport": httpx.MockTransport(handler)}),
    )


def test_a_redirect_is_not_followed_so_the_cookie_stays_on_its_host(remote_server, monkeypatch):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(302, headers={"location": "https://elsewhere.example/api/work-items"})

    _mock_http(monkeypatch, handler)
    with pytest.raises(client.ClientError) as caught:
        asyncio.run(client.transport._get("/work-items"))
    assert seen == ["https://kraft.example/api/work-items"]
    assert caught.value.status == 302


def test_a_certificate_that_is_not_trusted_names_the_variable_to_set(remote_server, monkeypatch):
    import ssl

    def handler(request):
        raise httpx.ConnectError("tls") from ssl.SSLCertVerificationError("self signed")

    _mock_http(monkeypatch, handler)
    with pytest.raises(client.ClientError) as caught:
        asyncio.run(client.transport._get("/work-items"))
    assert "certificate is not trusted" in str(caught.value)
    assert "SSL_CERT_FILE" in str(caught.value)
    assert caught.value.kind == client.Failure.REFUSED


def test_a_remote_server_that_is_not_there_says_so_without_advice_for_this_machine(
    remote_server, monkeypatch
):
    def handler(request):
        raise httpx.ConnectError("refused")

    _mock_http(monkeypatch, handler)
    with pytest.raises(client.ClientError) as caught:
        asyncio.run(client.transport._get("/work-items"))
    assert str(caught.value) == "no Kraft server at https://kraft.example:443"


_DROPPED = ("CLAUDECODE", "AGENT", "AI_AGENT", "CURSOR_AGENT", "GEMINI_CLI", "CODEX_SANDBOX")


@pytest.fixture
def plain_env(monkeypatch):
    """No KRAFT_CLIENT/KRAFT_SESSION_ID and none of the dropped variables, `CLAUDECODE` among
    them: an IDE's terminal sets it for a person. The autouse fixture in `support.agent_shell`
    clears it for every test too."""
    for name in ("KRAFT_CLIENT", "KRAFT_SESSION_ID", "KRAFT_AGENT", *_DROPPED):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


@pytest.mark.parametrize(
    "variable", ["CLAUDE_CODE_CHILD_SESSION"], ids=["claude-code-child-session"]
)
def test_agent_shell_environments_tag_the_call(plain_env, variable):
    plain_env.setenv(variable, "1")
    headers = client.transport.http().headers
    assert headers["X-Kraft-Client"] == "agent-shell"
    assert headers["X-Kraft-Agent"] == "harness=claude-code"


@pytest.mark.parametrize(("explicit", "sent"), [("cli", "cli"), ("mcp", "mcp")], ids=["cli", "mcp"])
def test_an_explicit_kraft_client_outranks_shell_detection(plain_env, explicit, sent):
    plain_env.setenv("CLAUDE_CODE_CHILD_SESSION", "1")
    plain_env.setenv("KRAFT_CLIENT", explicit)
    headers = client.transport.http().headers
    assert headers["X-Kraft-Client"] == sent
    assert "X-Kraft-Agent" not in headers


def test_a_plain_terminal_sends_no_client_header(plain_env):
    headers = client.transport.http().headers
    assert "X-Kraft-Client" not in headers
    assert "X-Kraft-Agent" not in headers


@pytest.mark.parametrize("variable", _DROPPED)
def test_dropped_agent_variables_do_not_tag_the_call(plain_env, variable):
    plain_env.setenv(variable, "1")
    assert "X-Kraft-Client" not in client.transport.http().headers


def test_a_workers_session_id_is_sent_beside_shell_detection(plain_env):
    plain_env.setenv("KRAFT_SESSION_ID", "w1/s1")
    plain_env.setenv("CLAUDE_CODE_CHILD_SESSION", "1")
    headers = client.transport.http().headers
    assert headers["X-Kraft-Session-Id"] == "w1/s1"
    assert headers["X-Kraft-Client"] == "agent-shell"


@pytest.mark.parametrize(
    ("extra", "sent_client"),
    [
        ({}, None),
        ({"KRAFT_CLIENT": "cli"}, "cli"),
        ({"CLAUDE_CODE_CHILD_SESSION": "1"}, "agent-shell"),
    ],
    ids=["alone", "with-cli-client", "in-a-shell"],
)
def test_kraft_agent_is_sent_as_it_is(plain_env, extra, sent_client):
    plain_env.setenv("KRAFT_AGENT", "harness=codex; name=rev-1")
    for name, value in extra.items():
        plain_env.setenv(name, value)
    headers = client.transport.http().headers
    assert headers["X-Kraft-Agent"] == "harness=codex; name=rev-1"
    assert headers.get("X-Kraft-Client") == sent_client


@pytest.mark.parametrize(
    ("env", "sent"),
    [
        ({}, {}),
        (
            {"CLAUDE_CODE_CHILD_SESSION": "1"},
            {"x-kraft-client": "agent-shell", "x-kraft-agent": "harness=claude-code"},
        ),
        ({"KRAFT_SESSION_ID": "w1/s1"}, {"x-kraft-session-id": "w1/s1"}),
    ],
    ids=["plain", "agent-shell", "worker"],
)
def test_a_remote_client_says_who_is_calling(remote_server, plain_env, env, sent):
    for name, value in env.items():
        plain_env.setenv(name, value)
    headers = client.transport.http().headers
    assert {k: v for k, v in headers.items() if k.startswith("x-kraft-")} == sent
    assert "authorization" not in headers
    assert headers["cookie"] == "kraft_session=tok-1"


def test_a_malformed_kraft_agent_is_left_off_with_one_warning(plain_env, capsys):
    """The API refuses a malformed header with a 400, so sending it would fail
    every call; the client sends none and says why, once."""
    plain_env.setenv("KRAFT_AGENT", "name=no-harness")
    plain_env.setattr(client.transport, "_warned_kraft_agent", set())
    for _ in range(2):
        assert "X-Kraft-Agent" not in client.transport.http().headers
    err = capsys.readouterr().err
    assert err.count("KRAFT_AGENT is ignored") == 1
    assert "harness is required" in err
