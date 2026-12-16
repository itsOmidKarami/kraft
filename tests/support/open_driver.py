"""A stand-in open-agent driver: the part-2d driver contract (docs/superpowers/plans/
2026-12-16-agent-chat-part-2d.md §2.2), scripted. Run as `[sys.executable, <this file>, <script>]`
(`support.local_worker.open_driver_argv`), the script a JSON list with one entry per `message` it
is sent (the first message is turn 1).

On `message{turn, log, prompt}` it appends to `log` (fds 1 and 2), writes the agent's session
line first (Claude's `system/init`), runs the entry, writes the turn's result file and end
(Claude's `result` line), and emits `turn_end`. On `close`, or EOF, it says `gone{why: "close"}`
and exits. A `message` while a turn runs is ignored and noted in the log; a `cancel` is noted in
it too (`control_seen`), and ends a turn whose entry says `on_cancel: end`.

An entry's keys (all optional):
  lines    JSON objects (or strings) written before the end
  frames   control frames sent to the worker before the end (an `ask`, say)
  sleep    seconds to wait after `lines`, before the end
  no_session  write no session line (the message "was lost": the turn never begins)
  hang     never end the turn, unless `on_cancel` says a `cancel` frame ends it
  on_cancel  "end": a `cancel` frame for the turn ends it as a turn that ran to its end
  usage    the `input_tokens` the turn's result line reports
  no_result  end the turn in the log but write no result file
  frame    "drop" (no `turn_end` frame) or "lie" (the frame, with no end in the log)
  exit     exit the process with this code once the turn has ended
  die      exit with this code in the middle of the turn, writing no end"""

from __future__ import annotations

import asyncio
import json
import os
import sys

from kraft.acp.control import open_from_env

SCRIPT = json.loads(sys.argv[1] if len(sys.argv) > 1 else "[]")
CANCELLED = asyncio.Event()  # a `cancel` frame arrived for the turn running


def say(obj) -> None:
    os.write(1, (obj if isinstance(obj, str) else json.dumps(obj)).encode() + b"\n")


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


async def run_turn(ch, frame: dict, entry: dict) -> None:
    aim_at(frame["log"])
    if not entry.get("no_session"):
        say({"type": "system", "subtype": "init", "session_id": "fake-cli-session"})
    for line in entry.get("lines", ()):
        say(line)
    for out in entry.get("frames", ()):
        ch.emit(out)
    if "die" in entry:
        os._exit(entry["die"])
    if entry.get("hang"):
        if entry.get("on_cancel") != "end":
            await asyncio.sleep(3600)
        await CANCELLED.wait()
    sent = {"t": "turn_end", "turn": frame.get("turn"), "stop": "end_turn", "code": 0}
    await asyncio.sleep(float(entry.get("sleep", 0)))
    if entry.get("frame") == "lie":
        ch.emit(sent)
        await asyncio.sleep(3600)
    if not entry.get("no_result"):
        write_result()  # the result file first: the log's end is what Kraft acts on
    say(
        {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "result": "ok",
            **({"usage": {"input_tokens": entry["usage"]}} if "usage" in entry else {}),
        }
    )
    if entry.get("frame") != "drop":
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
        if kind == "cancel" and turn is not None and not turn.done():
            say({"type": "system", "subtype": "control_seen", "frame": kind})
            CANCELLED.set()
            continue
        if kind != "message":
            continue
        if turn is not None and not turn.done():
            say({"type": "system", "subtype": "control_ignored", "frame": kind})
            continue
        entry = SCRIPT[n] if n < len(SCRIPT) else {}
        n += 1
        CANCELLED.clear()
        turn = asyncio.ensure_future(run_turn(ch, frame, entry))
    ch.emit({"t": "gone", "why": "close"})
    await ch.aclose()
    os._exit(0)


if __name__ == "__main__":
    asyncio.run(main())
