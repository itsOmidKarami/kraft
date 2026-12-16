"""A stand-in open-agent driver: the part-2d driver contract (docs/superpowers/plans/
2026-12-16-agent-chat-part-2d.md §2.2), scripted. Run as `[sys.executable, <this file>, <script>]`
(`support.local_worker.open_driver_argv`), the script a JSON list with one entry per `message` it
is sent (the first message is turn 1).

On `message{turn, log, prompt}` it appends to `log` (fds 1 and 2), writes the agent's session
line first, runs the entry, writes the turn's end and the result file, and emits `turn_end`.
On `close`, or EOF, it says `gone{why: "close"}` and exits. A `message` while a turn runs is
ignored and noted in the log.

An entry's keys (all optional):
  shape    "claude" (default: `system/init` first, `result` last) or "acp" (a `session` event
           first, a `stop` event last): the log schema the reader of the launch parses
  lines    JSON objects (or strings) written before the end
  sleep    seconds to wait after `lines`, before the end
  no_session  write no session line (the message "was lost": the turn never begins)
  hang     never end the turn
  rejects  acp only: write `stop`, `continuing`, `stop`, `gap` seconds apart (a rejected tool)
  frame    "drop" (no `turn_end` frame), "lie" (the frame, with no end in the log), or "early"
           (the frame before the log's end, which follows a `sleep` later)
  exit     exit the process with this code once the turn has ended (mid-turn with `die`)
  die      exit with `exit`'s code in the middle of the turn, writing no end"""

from __future__ import annotations

import asyncio
import json
import os
import sys

from kraft.acp.control import open_from_env

SCRIPT = json.loads(sys.argv[1] if len(sys.argv) > 1 else "[]")


def say(obj) -> None:
    os.write(1, (obj if isinstance(obj, str) else json.dumps(obj)).encode() + b"\n")


def acp(event: str, **fields) -> dict:
    return {"kraft_acp": 1, "dir": "client", "t": 0, "event": event, **fields}


def aim_at(log: str) -> None:
    fd = os.open(log, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    os.dup2(fd, 1)
    os.dup2(fd, 2)
    os.close(fd)


def write_result() -> None:
    path = os.environ.get("KRAFT_RESULT_PATH")
    if path:
        with open(path, "w") as out:
            json.dump({"status": "done"}, out)


async def end_of(entry: dict) -> None:
    if entry.get("shape") == "acp":
        say(acp("stop", stop_reason="end_turn"))
    else:
        say({"type": "result", "subtype": "success", "is_error": False, "result": "ok"})
    write_result()


async def run_turn(ch, frame: dict, entry: dict) -> None:
    aim_at(frame["log"])
    acp_shape = entry.get("shape") == "acp"
    if not entry.get("no_session"):
        if acp_shape:
            say(acp("session", session_id="fake-acp-session"))
        else:
            say({"type": "system", "subtype": "init", "session_id": "fake-cli-session"})
    for line in entry.get("lines", ()):
        say(line)
    if "die" in entry:
        os._exit(entry["die"])
    if entry.get("hang"):
        await asyncio.sleep(3600)
    sent = {"t": "turn_end", "turn": frame.get("turn"), "stop": "end_turn", "code": 0}
    if entry.get("frame") == "early":
        ch.emit(sent)
    if entry.get("rejects"):
        gap = float(entry["rejects"])
        for what in ("stop", "continuing", "stop"):
            say(acp(what, **({"stop_reason": "cancelled"} if what == "stop" else {})))
            await asyncio.sleep(gap)
    else:
        await asyncio.sleep(float(entry.get("sleep", 0)))
    if entry.get("frame") == "lie":
        ch.emit(sent)
        await asyncio.sleep(3600)
    if entry.get("rejects"):
        write_result()
    else:
        await end_of(entry)
    if entry.get("frame") not in ("drop", "early"):
        ch.emit(sent)
    if "exit" in entry:
        await ch.aclose()
        os._exit(entry["exit"])


async def main() -> None:
    ch = await open_from_env()
    if ch is None:
        sys.exit(2)
    ch.emit({"t": "hello", "v": 1, "pid": os.getpid()})
    turn, n = None, 0
    async for frame in ch.frames():
        kind = frame.get("t")
        if kind == "close":
            break
        if kind != "message":
            continue
        if turn is not None and not turn.done():
            say({"type": "system", "subtype": "control_ignored", "frame": kind})
            continue
        entry = SCRIPT[n] if n < len(SCRIPT) else {}
        n += 1
        turn = asyncio.ensure_future(run_turn(ch, frame, entry))
    ch.emit({"t": "gone", "why": "close"})
    await ch.aclose()
    os._exit(0)


if __name__ == "__main__":
    asyncio.run(main())
