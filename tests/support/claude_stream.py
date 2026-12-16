"""Kraft's Claude driver against the stand-in stream agent (`fake_claude_stream.py`), with the
test playing the local worker: it sends `message` and `close` frames and reads what the driver
reports."""

from __future__ import annotations

import json
import os
import select
import sys
import time
from pathlib import Path

from support.acp import ControlEnds, client_process

FAKE = Path(__file__).resolve().parent / "fake_claude_stream.py"


def agent_argv(script: dict | None = None) -> list[str]:
    """By path, never by name: `_no_real_agent_binary` stubs real agent names, not this."""
    return [sys.executable, str(FAKE), json.dumps(script or {})]


def lines(path: Path) -> list[dict]:
    """The JSON objects of a log, in order."""
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


class DriverRig:
    """`with DriverRig(tmp_path, script) as rig:` runs `kraft admin acp-client` over a spec of
    protocol `claude-stream-json`. `rig.message(prompt)` is one turn's message frame and returns
    the turn's log; `rig.wait("turn_end")` reads frames until one has arrived."""

    def __init__(
        self, tmp_path: Path, script: dict | None = None, *, argv: list[str] | None = None, **fields
    ) -> None:
        self.tmp_path, self.ends, self.frames = tmp_path, ControlEnds(), []
        self.script = {"record": str(tmp_path / "stdin.jsonl"), **(script or {})}
        self._buf = b""
        self.turns = 0
        # Small, so a test never waits seconds on a bound.
        fields = {"cancel_wait_s": 0.5, "grace_s": 2.0, **fields}
        self._ctx = client_process(
            tmp_path,
            control=self.ends,
            protocol="claude-stream-json",
            agent_argv=argv or agent_argv(self.script),
            open=True,
            **fields,
        )

    def __enter__(self) -> DriverRig:
        self.proc = self._ctx.__enter__()
        return self

    def __exit__(self, *exc) -> None:
        self._ctx.__exit__(*exc)

    def log(self, turn: int) -> Path:
        return self.tmp_path / f"turn{turn}.log"

    def message(self, prompt: str = "go", **extra) -> Path:
        self.turns += 1
        self.ends.send(
            {"t": "message", "turn": self.turns, "log": str(self.log(self.turns)), "prompt": prompt}
            | extra
        )
        return self.log(self.turns)

    def stdin(self) -> list[dict]:
        """What the driver wrote to the agent's stdin."""
        path = Path(self.script["record"])
        return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []

    def wait(self, kind: str, *, count: int = 1, timeout: float = 30.0) -> list[dict]:
        """Read frames until `count` of type `kind` have arrived; every frame so far."""
        end = time.monotonic() + timeout
        while sum(f["t"] == kind for f in self.frames) < count:
            if time.monotonic() > end:
                raise TimeoutError(f"no {kind} from the driver: {self.frames}")
            if not select.select([self.ends.frames_fd], [], [], 0.1)[0]:
                continue
            data = os.read(self.ends.frames_fd, 65536)
            if not data:
                break
            *done, self._buf = (self._buf + data).split(b"\n")
            self.frames += [json.loads(x) for x in done]
        return self.frames

    def drain(self) -> list[dict]:
        """Every frame up to the driver's EOF (its exit)."""
        return self.wait("never")

    def wait_for_line(self, path: Path, want, timeout: float = 30.0) -> list[dict]:
        """The log's objects once `want(objs)` holds."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            objs = lines(path) if path.exists() else []
            if want(objs):
                return objs
            time.sleep(0.02)
        raise TimeoutError(
            f"{path.name} never showed it: {path.read_text() if path.exists() else ''}"
        )
