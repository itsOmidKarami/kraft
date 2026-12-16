"""A stand-in for `claude -p --input-format stream-json --output-format stream-json --verbose
--replay-user-messages`, shaped as it was measured on claude 2.1.328. Run as
`[sys.executable, <this file>, <script>]`, the script a JSON object:

  start    lines written before any message is read (hooks, plugin events)
  record   a file every stdin line is appended to, verbatim
  turns    one entry per message read; `{}` is a plain turn

A turn's entry (all optional). The agent reads one `user` line, then writes, in order: `system/init`
(as measured: after the message, repeated every turn), the replay of the message's uuid with
`isReplay`, `lines`, the `result`, and `after`.

  init       false: write no init this turn. "late": after the replay, not before it
  echo       false: no replay. "wrong": the replay carries another uuid. "twice": two replays
  lines      JSON objects (or strings) between the replay and the `result`
  sleep      seconds before the `result`
  hang       never write a `result`
  result     keys merged over the `result` line
  cost       `total_cost_usd` of the `result` (default: 0.01 times the turn's number)
  init_session  the `session_id` of this turn's `system/init` (default: the one session)
  after      lines written right behind the `result`
  idle       [seconds, line]: written that long after `after`, with no message pending
  stderr     lines written to stderr before the `result`
  exit       exit with this code after the turn

Top level `costs`: `"per_turn"` makes every turn's `total_cost_usd` and `modelUsage` its own
(0.01 and 10 input tokens each) instead of running totals over the session; `ignore_eof` keeps
the agent alive after stdin closes, as one that does not read it would. `write_result`: before
each `result`, write {"status": "done"} to $KRAFT_RESULT_PATH, as a worker that finished its task
does (a supervisor settles a turn from that file).

Stdin EOF ends the agent with status 0, as measured.
"""

from __future__ import annotations

import json
import os
import sys
import time

SCRIPT = json.loads(sys.argv[1] if len(sys.argv) > 1 else "{}")
SESSION = "fake-claude-session"


def say(obj, fd: int = 1) -> None:
    text = obj if isinstance(obj, str) else json.dumps(obj)
    os.write(fd, text.encode() + b"\n")


def init_line(session: str = SESSION) -> dict:
    return {
        "type": "system",
        "subtype": "init",
        "session_id": session,
        "model": "claude-haiku-4-5",
        "capabilities": ["interrupt_receipt_v1", "interrupt_cancel_queued_v1"],
    }


def result_line(n: int, entry: dict) -> dict:
    if SCRIPT.get("costs") == "per_turn":
        n = 1
    cost = entry.get("cost", round(0.01 * n, 4))
    return {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "result": "ok",
        "session_id": SESSION,
        "total_cost_usd": cost,
        "usage": {"input_tokens": 10, "output_tokens": 5},
        "modelUsage": {"claude-haiku-4-5": {"inputTokens": 10 * n, "costUSD": cost}},
        **entry.get("result", {}),
    }


def main() -> int:
    record = SCRIPT.get("record")
    for line in SCRIPT.get("start", ()):
        say(line)
    n = 0
    for raw in sys.stdin.buffer:
        if record:
            with open(record, "ab") as out:
                out.write(raw)
        message = json.loads(raw)
        n += 1
        turns = SCRIPT.get("turns", [])
        entry = turns[n - 1] if n <= len(turns) else {}
        init = entry.get("init", True)
        if init is True:
            say(init_line(entry.get("init_session", SESSION)))
        echo = entry.get("echo", True)
        if echo:
            replay = {
                "type": "user",
                "isReplay": True,
                "uuid": message.get("uuid"),
                "message": message["message"],
            }
            if echo == "wrong":
                replay["uuid"] = "someone-else"
            say(replay)
            if echo == "twice":
                say(replay)
        if init == "late":
            say(init_line())
        for line in entry.get("lines", ()):
            say(line)
        for text in entry.get("stderr", ()):
            say(text, 2)
        if entry.get("hang"):
            time.sleep(3600)
        time.sleep(float(entry.get("sleep", 0)))
        if SCRIPT.get("write_result") and os.environ.get("KRAFT_RESULT_PATH"):
            with open(os.environ["KRAFT_RESULT_PATH"], "w") as out:
                json.dump({"status": "done"}, out)
        say(result_line(n, entry))
        for line in entry.get("after", ()):
            say(line)
        if "idle" in entry:
            time.sleep(float(entry["idle"][0]))
            say(entry["idle"][1])
        if "exit" in entry:
            return entry["exit"]
    if SCRIPT.get("ignore_eof"):
        time.sleep(3600)
    return 0  # stdin closed


if __name__ == "__main__":
    sys.exit(main())
