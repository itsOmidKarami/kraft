"""What the console (and later the VS Code extension) needs to use a Kraft on
another machine: the URL that keys a stored session, the sessions themselves,
and the password sign-in that makes one. A remote client authenticates with
the session cookie only; `transport.target()` carries it (see `transport.http`)."""

from __future__ import annotations

import json
import math
import os
import socket
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from kraft import auth, config
from kraft.client import transport as transport_module
from kraft.paths import default_run_dir


@dataclass(frozen=True)
class Target:
    """The server a remote client talks to: its normalized base URL and the
    `kraft_session` value it signed in with."""

    base: str
    session: str


def _refuse(sentence: str) -> transport_module.ClientError:
    return transport_module.ClientError(sentence, kind=transport_module.Failure.REFUSED)


def normalize_url(text: str) -> str:
    """`scheme://host:port`, the key a session is stored under. Strict: a
    server at a path prefix, a zone id or credentials in the URL are refused."""
    raw = text.strip()
    parts = urlsplit(raw)
    if parts.scheme not in ("http", "https"):
        raise _refuse(f"the server address must start with http:// or https://, not {raw!r}")
    if parts.path not in ("", "/") or "?" in raw or "#" in raw:
        raise _refuse(
            "the server address cannot have a path, query or fragment; "
            "Kraft behind a path prefix (https://proxy/kraft/) is not supported"
        )
    if parts.username is not None or parts.password is not None:
        raise _refuse("the server address cannot carry a user name or password")
    host = parts.hostname
    if not host:
        raise _refuse(f"the server address {raw!r} names no host")
    if "%" in host:
        raise _refuse("the server address cannot carry an IPv6 zone id")
    try:
        port = parts.port
    except ValueError:
        raise _refuse(f"the server address {raw!r} has a port that is not a number") from None
    port = port or (443 if parts.scheme == "https" else 80)
    return f"{parts.scheme}://{config.url_host(host)}:{port}"


def shown(url: str) -> str:
    """`url` without its scheme: how the console names the server."""
    return url.partition("://")[2]


def is_plain_http_remote(url: str) -> bool:
    """Whether signing in to `url` sends a password over http to a host that
    is not this machine."""
    parts = urlsplit(url)
    return parts.scheme == "http" and parts.hostname not in config.LOOPBACK


SESSIONS_FILE = "console-sessions.json"


def sessions_path() -> Path:
    """The console's stored sessions, in the run directory like `console-seen.json`."""
    return Path(os.environ.get("KRAFT_RUN_DIR") or default_run_dir()) / SESSIONS_FILE


class SessionStore:
    """Normalized URL -> session token, in one private file. Every change
    reads the file again and replaces it whole, atomically, so a reader never
    sees half a file. There is no lock, though: two consoles writing at the same
    moment can drop one entry, and the cost is one extra sign-in."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def _read(self) -> dict[str, str]:
        try:
            said = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return {}
        if not isinstance(said, dict):
            return {}
        return {k: v for k, v in said.items() if isinstance(v, str)}

    def get(self, url: str) -> str | None:
        return self._read().get(url)

    def put(self, url: str, token: str) -> None:
        self._write({**self._read(), url: token})

    def forget(self, url: str, token: str) -> bool:
        """Delete `url`'s entry if it still holds `token`; a console that
        signed in again meanwhile keeps its new session."""
        sessions = self._read()
        if sessions.get(url) != token:
            return False
        del sessions[url]
        self._write(sessions)
        return True

    def _write(self, sessions: dict[str, str]) -> None:
        _replace(self.path, json.dumps(sessions))


def _replace(path: Path, text: str) -> None:
    """Write `path` whole and atomically, so a reader never sees half of it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # mkstemp creates the file 0600, from the first byte: it may hold credentials.
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}-")
    try:
        with os.fdopen(fd, "w") as out:
            out.write(text)
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def console_label() -> str:
    """The session's name in the web UI's signed-in list (`frontend/src/ua.ts`
    shows a label starting `Kraft ` as given)."""
    return f"Kraft console on {socket.gethostname()}"


MCP_SESSIONS_FILE = "mcp-sessions.json"


def mcp_sessions_path() -> Path:
    """`kraft admin mcp --server`'s stored sessions, apart from the console's so
    neither sign-in overwrites the other."""
    return sessions_path().parent / MCP_SESSIONS_FILE


DEFAULT_SERVER_FILE = "mcp-server"


def default_server_path() -> Path:
    """The Kraft that `kraft admin init --server URL` made this machine's
    default, beside the sessions `mcp_sessions_path` keeps."""
    return mcp_sessions_path().parent / DEFAULT_SERVER_FILE


def default_server() -> str | None:
    """The stored default Kraft's base URL, or None."""
    try:
        return default_server_path().read_text().strip() or None
    except OSError:
        return None


def set_default_server(base: str | None) -> None:
    """Make `base` this machine's default Kraft; None clears it."""
    if base is None:
        default_server_path().unlink(missing_ok=True)
    else:
        _replace(default_server_path(), base + "\n")


def in_worker() -> bool:
    return bool(os.environ.get("KRAFT_SESSION_ID") or os.environ.get("KRAFT_WORK_ITEM_ID"))


def mcp_server(explicit: str | None) -> str | None:
    """The Kraft a bare `kraft admin mcp` or `kraft agent` verb serves:
    `explicit` (its `--server`), else the stored default. A worker ignores the
    default: it talks to the Kraft that started it."""
    if explicit:
        return explicit
    return None if in_worker() else default_server()


def mcp_label() -> str:
    """The MCP server's session name in the web UI's signed-in list."""
    return f"Kraft MCP on {socket.gethostname()}"


def sign_in_command(base: str) -> str:
    return f"kraft admin mcp --server {base} --sign-in"


def mcp_target(url: str) -> Target:
    """The MCP server's stored session for `url`, read from disk on every call
    so a new sign-in reaches a running server. Refuses with the sign-in command
    when none is stored: an MCP server on stdio can't prompt."""
    base = normalize_url(url)
    token = SessionStore(mcp_sessions_path()).get(base)
    if token is None:
        raise _refuse(
            f"no session for {base}: sign in once in a terminal with `{sign_in_command(base)}`"
        )
    return Target(base, token)


def mcp_session_ended(target: Target) -> transport_module.ClientError:
    """The server rejected `target`'s session: forget it unless a sign-in
    replaced it meanwhile, and say how to sign in again."""
    SessionStore(mcp_sessions_path()).forget(target.base, target.session)
    return transport_module.ClientError(
        f"the session for {target.base} has ended; sign in again with "
        f"`{sign_in_command(target.base)}`",
        kind=transport_module.Failure.UNAUTHORIZED,
    )


def _cookie_value(response: httpx.Response) -> str | None:
    for line in response.headers.get_list("set-cookie"):
        name, _, rest = line.partition("=")
        if name.strip() == auth.COOKIE:
            return rest.split(";", 1)[0].strip() or None
    return None


async def sign_in(
    url: str,
    password: str,
    label: str,
    *,
    kind: str = "console",
    transport: httpx.AsyncBaseTransport | None = None,
) -> Target:
    """Sign in with the password and return the session. `label` is sent as
    the User-Agent, which the server stores as the session's name, and `kind`
    says which client this is (`auth.SESSION_KINDS`). The cookie
    is read from `Set-Cookie` by hand (the `Secure` flag is not checked), and
    redirects are not followed, so the password goes only where it was aimed."""
    base = normalize_url(url)
    try:
        async with httpx.AsyncClient(
            base_url=base,
            headers={"User-Agent": label},
            timeout=30,
            follow_redirects=False,
            transport=transport,
        ) as session:
            response = await session.post(
                "/api/login", json={"password": password, "stay_signed_in": True, "kind": kind}
            )
    except httpx.ConnectError as exc:
        raise (
            transport_module.tls_error(exc)
            or transport_module.ClientError(
                f"no Kraft server at {shown(base)}", kind=transport_module.Failure.UNREACHABLE
            )
        ) from exc
    except httpx.TimeoutException as exc:
        raise transport_module.ClientError(
            f"{shown(base)} did not answer the sign-in in time",
            kind=transport_module.Failure.INTERRUPTED,
        ) from exc
    except httpx.TransportError as exc:
        raise transport_module.ClientError(
            f"lost the connection to {shown(base)} during sign-in",
            kind=transport_module.Failure.INTERRUPTED,
        ) from exc
    if 300 <= response.status_code < 400:
        raise _refuse(
            f"{shown(base)} redirected the sign-in elsewhere; give the address it redirects to"
        )
    if response.status_code == 429:
        wait = response.headers.get("retry-after", "")
        minutes = f" Try again in {math.ceil(int(wait) / 60)} minutes." if wait.isdigit() else ""
        raise _refuse(f"too many failed sign-ins from this machine.{minutes}")
    if response.status_code >= 400:
        raise transport_module.status_error(
            response.status_code, transport_module._detail(response)
        )
    cookie = _cookie_value(response)
    if cookie is None:
        raise transport_module.ClientError(
            f"{shown(base)} signed us in but sent no session cookie",
            kind=transport_module.Failure.BAD_RESPONSE,
            status=response.status_code,
        )
    return Target(base, cookie)
