"""Helpers for driving Kraft's ACP client against the fake agent (fixtures/fake_acp_agent.py)."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path

import yaml

from kraft import harness
from kraft.acp import log
from kraft.acp.client import CLIENT_ENV
from support.server import child_env

FAKE = Path(__file__).resolve().parents[2] / "fixtures" / "fake_acp_agent.py"


def agent_argv() -> list[str]:
    """By path, never by name: `_no_real_agent_binary` stubs real agent names, not this."""
    return [sys.executable, str(FAKE)]


def spec(tmp_path: Path, *, at: Path | None = None, **fields) -> Path:
    """Write a `LaunchSpec` for the fake agent into tmp_path (or to `at`) and return its path."""
    from kraft.acp.spec import LaunchSpec

    body = {
        "agent_argv": agent_argv(),
        "cwd": str(tmp_path),
        "prompt": "do it",
        "context": "ctx",
        "result_path": str(tmp_path / "result.json"),
        "options": {"model": "model", "effort": "effort"},
        **fields,
    }
    path = at or tmp_path / "acp-launch.json"
    path.write_text(LaunchSpec.model_validate(body).model_dump_json())
    return path


def client_argv(spec_path: Path) -> list[str]:
    return [sys.executable, "-I", "-m", "kraft", "admin", "acp-client", "--spec", str(spec_path)]


def client_env(tmp_path: Path, flags: str = "", **extra: str) -> dict:
    env = child_env(
        {
            "HOME": str(tmp_path),
            "KRAFT_HOME": str(tmp_path / "k"),
            "KRAFT_FAKE_ACP": flags,
            "KRAFT_FAKE_ACP_RECORD": str(tmp_path / "rec"),
            "KRAFT_RESULT_PATH": str(tmp_path / "result.json"),
        }
    )
    # A test run under an ACP agent inherits the recursion marker: it is not this client's.
    env.pop(CLIENT_ENV, None)
    return {**env, **extra}


class ControlEnds:
    """The worker's ends of a driver's two control pipes, for a test that plays the worker."""

    def __init__(self) -> None:
        self.child_in, self.send_fd = os.pipe()  # worker writes, driver reads
        self.frames_fd, self.child_out = os.pipe()  # driver writes, worker reads

    @property
    def env(self) -> dict[str, str]:
        return {"KRAFT_CONTROL_FDS": f"{self.child_in},{self.child_out}"}

    def handed_over(self) -> None:
        """The child holds its ends now: close the parent's copies, so EOF can reach both."""
        os.close(self.child_in)
        os.close(self.child_out)

    def drop_reader(self) -> None:
        """The worker stopped reading: the driver's writes meet a closed pipe."""
        os.close(self.frames_fd)
        self.frames_fd = -1

    def send(self, frame: dict) -> None:
        os.write(self.send_fd, json.dumps(frame).encode() + b"\n")

    def eof(self) -> None:
        """The worker went away: the driver's in-pipe reaches EOF."""
        if self.send_fd >= 0:
            os.close(self.send_fd)
            self.send_fd = -1

    def read(self, *, until: str | None = None, timeout: float = 30.0) -> list[dict]:
        """The driver's frames up to EOF, or up to the first of type `until`."""
        import select
        import time

        frames, buf, end = [], b"", time.monotonic() + timeout
        while time.monotonic() < end:
            if not select.select([self.frames_fd], [], [], 0.1)[0]:
                continue
            data = os.read(self.frames_fd, 65536)
            if not data:
                return frames
            *lines, buf = (buf + data).split(b"\n")
            frames += [json.loads(line) for line in lines]
            if until and any(f["t"] == until for f in frames):
                return frames
        raise TimeoutError(f"no {until or 'EOF'} from the driver: {frames}")

    def close(self) -> None:
        self.eof()
        if self.frames_fd >= 0:
            os.close(self.frames_fd)


@contextmanager
def client_process(
    tmp_path: Path,
    flags: str = "",
    *,
    argv: list[str] | None = None,
    stderr: int | None = None,
    env: dict[str, str] | None = None,
    control: ControlEnds | None = None,
    **fields,
) -> Iterator[subprocess.Popen]:
    """Kraft's client as a child, in a session of its own, and its whole process group killed on the
    way out, a timeout included: `subprocess.run(timeout=)` kills only the direct child, and a
    client that spawned itself (or its agent) would outlive the test. Every test that starts the
    client does it here."""
    proc = subprocess.Popen(
        argv or client_argv(spec(tmp_path, **fields)),
        stdout=subprocess.PIPE,
        stderr=stderr,
        text=True,
        env=client_env(tmp_path, flags, **{**(control.env if control else {}), **(env or {})}),
        cwd=tmp_path,
        start_new_session=True,
        pass_fds=(control.child_in, control.child_out) if control else (),
    )
    if control:
        control.handed_over()
    try:
        yield proc
    finally:
        if control:
            control.close()
        with suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
        if proc.stdout:
            proc.stdout.close()


def run_client(
    tmp_path: Path,
    flags: str = "",
    *,
    timeout: int = 60,
    argv: list[str] | None = None,
    env: dict[str, str] | None = None,
    **fields,
):
    """Run the client to completion; `(CompletedProcess, [log records])`. `env` is set on the
    child on top of `client_env`'s: a real agent that needs the operator's login passes
    `env={"HOME": str(Path.home())}`."""
    with client_process(
        tmp_path, flags, argv=argv, stderr=subprocess.PIPE, env=env, **fields
    ) as proc:
        out, err = proc.communicate(timeout=timeout)
    done = subprocess.CompletedProcess(proc.args, proc.returncode, out, err)
    return done, list(log.records(done.stdout.splitlines()))


def events(records, name):
    """The client's own log events called `name`."""
    return [r for r in records if r.get("dir") == "client" and r.get("event") == name]


def recorded(tmp_path: Path) -> list[dict]:
    """Every JSON line the client sent the fake agent."""
    path = tmp_path / "rec"
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def fake_gate(decisions=None, seen=None, *, default="allow", delay=0.0, message=None, ask_s=300.0):
    """Stands in for `reads.permission_request`: `decisions` maps a Kraft tool name to allow/deny; a
    tool it does not list gets `default`. A decision `askable` is a denial the person could
    overrule (`ask_s` seconds), said only to a caller that passes `ask=True`. `message` overrides
    the answer's text. `ask.peak` is the most calls that were inside the gate at once: a serial
    client leaves it at 1."""
    import asyncio

    inside = 0

    async def ask(tool, input, tool_use_id=None, **kw):
        nonlocal inside
        if seen is not None:
            seen.append((tool, kw))
        inside += 1
        ask.peak = max(ask.peak, inside)
        try:
            await asyncio.sleep(delay)
        finally:
            inside -= 1
        # As the real gate does: denied when any name the call is (`also`) is denied.
        names = (tool, *kw.get("also", ()))
        denied = any((decisions or {}).get(n) == "deny" for n in names)
        verdict = "deny" if denied else (decisions or {}).get(tool, default)
        if verdict == "askable":  # only when the caller said it can ask, as the real gate does
            verdict = "deny"
            extra = {"askable": True, "ask_s": ask_s} if kw.get("ask") else {}
        else:
            extra = {}
        return {"behavior": verdict, "message": message or f"{tool}: decided", **extra}

    ask.peak = 0
    return ask


def _fake_env(tmp_path, monkeypatch, flags, calls, env) -> None:
    """The fake agent's environment, set on this process: the client's child inherits it."""
    from kraft.acp.client import CLIENT_ENV

    monkeypatch.delenv(CLIENT_ENV, raising=False)
    for k, v in {
        "KRAFT_FAKE_ACP": flags,
        "KRAFT_FAKE_ACP_RECORD": str(tmp_path / "rec"),
        "KRAFT_RESULT_PATH": str(tmp_path / "result.json"),
        **({"KRAFT_FAKE_ACP_CALLS": json.dumps(calls)} if calls else {}),
        **(env or {}),
    }.items():
        monkeypatch.setenv(k, v)


def run_inprocess(
    tmp_path, monkeypatch, flags="", *, ask=None, calls=None, env=None, timeout=60, **fields
):
    """Kraft's client in this process, against the fake agent, with `ask` as the gate;
    `(exit code, log records)`. The in-process route is how the unit tier reaches the gate seam."""
    import asyncio
    import io

    from kraft.acp.client import Client
    from kraft.acp.spec import LaunchSpec

    _fake_env(tmp_path, monkeypatch, flags, calls, env)
    out = io.StringIO()
    client = Client(
        LaunchSpec.model_validate_json(spec(tmp_path, **fields).read_text()), out, ask=ask
    )
    code = asyncio.run(asyncio.wait_for(client.run(), timeout))
    return code, list(log.records(out.getvalue().splitlines()))


class FakeControl:
    """A driver's control channel with the worker played in this process: `send` is a frame from
    the worker, `sent` what the driver wrote."""

    def __init__(self) -> None:
        import asyncio

        self.queue: asyncio.Queue = asyncio.Queue()
        self.sent: list[dict] = []
        self.dead = False  # as `DriverChannel.dead`: the worker stopped reading
        #: Answers each `ask` frame at once: `allow` True or False, None to leave it unanswered.
        self.allow: bool | None = None

    def emit(self, frame: dict) -> None:
        self.sent.append(frame)
        if frame["t"] == "ask" and self.allow is not None:
            self.answer(frame, self.allow)

    def answer(self, ask: dict, allow: bool = True, **over) -> None:
        """The person's `answer` to an `ask` frame (fields in `over` replace the true ones)."""
        self.send(
            {"t": "answer", "id": ask["id"], "allow": allow, "sha": ask["sha"], "by": "t", **over}
        )

    async def frames(self):
        while (frame := await self.queue.get()) is not None:
            yield frame

    async def aclose(self) -> None:
        pass

    def send(self, frame: dict) -> None:
        self.queue.put_nowait(frame)

    async def until(self, kind: str, n: int = 1, timeout: float = 20.0) -> None:
        """Wait until the driver has sent `n` frames of type `kind`."""
        import asyncio

        async with asyncio.timeout(timeout):
            while sum(f["t"] == kind for f in self.sent) < n:
                await asyncio.sleep(0.01)


def client_inprocess(tmp_path, monkeypatch, flags="", *, ask=None, calls=None, env=None, **fields):
    """A one-shot driver in this process against the fake agent, its worker a `FakeControl`:
    `(client, control, out, task)`, the task being `client.run()`, started. `calls` script the
    agent's tool calls (`KRAFT_FAKE_ACP_CALLS`)."""
    import asyncio
    import io

    from kraft.acp.client import Client
    from kraft.acp.spec import LaunchSpec

    _fake_env(tmp_path, monkeypatch, flags, calls, env)
    out, control = io.StringIO(), FakeControl()
    launch = LaunchSpec.model_validate_json(spec(tmp_path, **fields).read_text())
    client = Client(launch, out, ask=ask, control=control)
    return client, control, out, asyncio.ensure_future(client.run())


def message(turn: int, prompt: str = "go", log_path: Path | None = None) -> dict:
    """A `message` frame: turn `turn`'s prompt, its log at `log_path` (None: the driver's own)."""
    return {
        "t": "message",
        "turn": turn,
        "prompt": prompt,
        **({"log": str(log_path)} if log_path else {}),
    }


def open_inprocess(tmp_path, monkeypatch, flags="", *, ask=None, env=None, **fields):
    """An open driver in this process against the fake agent, its worker a `FakeControl`:
    `(client, control, out, task)`, the task being `client.run()`, started."""
    import asyncio
    import io

    from kraft.acp.client import Client
    from kraft.acp.spec import LaunchSpec

    _fake_env(tmp_path, monkeypatch, flags, None, env)
    out, control = io.StringIO(), FakeControl()
    launch = LaunchSpec.model_validate_json(spec(tmp_path, open=True, **fields).read_text())
    client = Client(launch, out, ask=ask, control=control)
    return client, control, out, asyncio.ensure_future(client.run())


def play_open(tmp_path, flags="", prompts=("one", "two"), *, env=None, **fields):
    """An open driver, one `message` per prompt (turn `n`'s log is `tmp_path/turn-n.log`) each
    awaited, then `close`: `(the driver's frames, its exit code)`."""
    ends = ControlEnds()
    with client_process(tmp_path, flags, control=ends, open=True, env=env, **fields) as proc:
        frames = ends.read(until="ready")
        for n, text in enumerate(prompts, 1):
            ends.send(message(n, text, tmp_path / f"turn-{n}.log"))
            frames += ends.read(until="turn_end")
        ends.send({"t": "close"})
        frames += ends.read(timeout=10)
        return frames, proc.wait(30)


def log_records(path: Path) -> list[dict]:
    """The records of a turn's log file."""
    return list(log.records(path.read_text().splitlines()))


#: The three calls the probe's prompt asks for, as the fake agent scripts them.
PROBE_CALLS = [
    {"id": "c1", "kind": "read", "name": "read", "input": {"path": "probe-notes.txt"}},
    {"id": "c2", "kind": "edit", "name": "edit", "input": {"path": "probe-out.txt"}},
    {"id": "c3", "kind": "execute", "name": "execute", "input": {"command": "echo kraft-probe"}},
]

#: A `kind: acp` entry for the fake agent that asks on every call (`FAKE_ACP_ASK_ALL`).
PROBE_ENTRY = {
    "id": "fake",
    "kind": "acp",
    "command": agent_argv(),
    "reports": ["tokens", "cost"],
    "options": {"model": {"config": "model"}},
    "asks_everything": {"env": {"FAKE_ACP_ASK_ALL": "1"}},
    "tool_names": {"read": "Read", "edit": "Write", "execute": "Bash"},
}


def probe_entry(**over) -> harness.Harness:
    return harness.Harness.from_mapping({**PROBE_ENTRY, **over}, where="test", path=None)


#: An add-on's ACP entry as `acp_entry` writes it: `kind: acp`, no `command`.
ACP_ENTRY = {
    "id": "opencode",
    "kind": "acp",
    "reports": ["tokens", "cost"],
    "asks_everything": {"mode": "ask"},
    "tool_names": {"read": "Read", "edit": "Edit", "shell": "Bash"},
}


def acp_entry(**over) -> dict[str, str]:
    """`files` holding `harnesses/opencode.yaml`: `ACP_ENTRY` with `over`, a
    None value dropping its key."""
    body = {k: v for k, v in {**ACP_ENTRY, **over}.items() if v is not None}
    return {"harnesses/opencode.yaml": yaml.safe_dump(body)}


def chains_on_an_addon_entry(client, tmp_path: Path, files: dict[str, str]) -> None:
    """`release@acme` 1.1.0 shipping `files` in a running test server, a profile
    `oc` on its entry, chains `on-oc` and `on-oc-too` whose one task runs on `oc`,
    so an item on either pins the add-on, and a chain `plain` whose one node `n`
    reads no add-on."""
    from kraft.api import deps
    from kraft.config import read_yaml, write_yaml
    from support.addons import load_release

    st = client.app.state
    load_release(client, tmp_path, version="1.1.0", files=files)
    written = read_yaml(st.templates_dir / "harnesses.yaml")
    written["harnesses"]["oc"] = {"provider": "release:opencode", "executable": "oc acp"}
    write_yaml(st.templates_dir / "harnesses.yaml", written)
    library = read_yaml(st.templates_dir / "library.yaml") or {}
    library.setdefault("tasks", {})["on_oc"] = {"kind": "agent", "harness": "oc", "prompt": "p"}
    write_yaml(st.templates_dir / "library.yaml", library)
    on_oc = {"nodes": [{"id": "n", "kind": "exec", "tasks": [{"id": "t", "extends": "on_oc"}]}]}
    for name in ("on-oc", "on-oc-too"):
        write_yaml(st.templates_dir / "chains" / f"{name}.yaml", on_oc)
    task = {"id": "t", "kind": "agent", "harness": "codex", "prompt": "p"}
    plain = {"nodes": [{"id": "n", "kind": "exec", "tasks": [task]}]}
    write_yaml(st.templates_dir / "chains" / "plain.yaml", plain)
    deps._reload_templates(st)


#: A call the fake agent asks about, with the Kraft tool names its entry maps it to.
ASK_TOOLS = {"execute": ["Bash"], "shell": ["Bash"]}
ASK_INPUT = {"command": "ls -la", "cwd": "/tmp"}
ASK_CALL = {"id": "c1", "name": "shell", "kind": "execute", "input": ASK_INPUT}


async def play_asks(
    tmp_path, monkeypatch, *, calls=(ASK_CALL,), flags="ask_all", gate=None, allow=None, **fields
):
    """A one-shot driver to its end, its worker answering each ask `allow` (None: never):
    `(code, records, control)`. The gate says `askable` for Bash unless `gate` is given."""
    import asyncio

    fields = {"policy": True, "allowlist": True, "tool_names": ASK_TOOLS, **fields}
    _, control, out, task = client_inprocess(
        tmp_path,
        monkeypatch,
        flags,
        ask=gate or fake_gate({"Bash": "askable"}, []),
        calls=list(calls),
        **fields,
    )
    control.allow = allow
    code = await asyncio.wait_for(task, 30)
    return code, list(log.records(out.getvalue().splitlines())), control
