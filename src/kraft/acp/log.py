"""The session log an ACP launch writes: one JSON object per line (spec §4, §7).

The client's stdout *is* the session log, so a log is only ever read back by this format
(`usage.READERS["acp"]`, `kraft admin doctor`). Replayed history from `session/load` is
marked, never dropped, so the log stays the whole conversation and the reader skips it."""

from __future__ import annotations

import json
import time
from collections.abc import Iterable, Iterator
from pathlib import Path

SCHEMA = 1

#: The client event that ends an open agent's turn. The open-mode driver writes it once it will
#: not prompt again (after any `continuing` rounds); `usage.READERS["acp"].turn_end` reads it.
#: `stop` is not the end: a rejected tool's `stop` is followed by `continuing`.
TURN_END = "turn_end"


def _line(direction: str, **fields) -> str:
    return json.dumps(
        {"kraft_acp": SCHEMA, "dir": direction, "t": round(time.time(), 3), **fields},
        separators=(",", ":"),
    )


#: Notifications whose params name the logged-in account (codex-acp's carry its email address):
#: logged by method only, so no session log holds the address.
REDACTED_METHODS = frozenset({"_auth/status_update", "auth/status_update"})


def message(direction: str, msg: dict, *, replay: bool = False) -> str:
    """One ACP message, `direction` being `from_agent` or `to_agent`. A notification in
    `REDACTED_METHODS` keeps its method and loses its params."""
    if msg.get("method") in REDACTED_METHODS and "params" in msg:
        msg = {**msg, "params": "redacted"}
    return _line(direction, msg=msg, **({"replay": True} if replay else {}))


def event(name: str, **fields) -> str:
    """A client event: `starting`, `session`, `prompting`, `ask`, `stop`, `config_error`,
    `error`, `stderr`, `line_too_long`, `cancel_timeout`, `interrupted`, `ask_withdrawn`,
    `heartbeat`, `asking_person`, `unasked_call`, `policy_violation`, `asks_everything`,
    `continuing`, `rejection_limit`, `control_ignored`, and `TURN_END` (`turn_end`: the open-mode
    driver's last line of a turn, written when it will not prompt again)."""
    return _line("client", event=name, **fields)


def stray(text: str) -> str:
    """A line the agent printed that is not JSON-RPC (`opencode acp` prints help text
    to stdout on a bad flag)."""
    return _line("stray", text=text)


def records(lines: Iterable[str]) -> Iterator[dict]:
    """Each line that is a JSON object of this format; anything else is skipped."""
    for line in lines:
        try:
            obj = json.loads(line)
        except (json.JSONDecodeError, RecursionError):
            continue
        if isinstance(obj, dict) and obj.get("kraft_acp") == SCHEMA:
            yield obj


def _judged(recs: Iterable[dict]) -> Iterator[dict]:
    """The records that say how a turn went. A `policy_violation` written after a `turn_end` and
    before the next `prompting` is the idle kill (`client.Client.unprompted`): it ended the agent,
    not the finished turn, whose status must not change once it has ended."""
    idle = False
    for rec in recs:
        if rec.get("dir") == "client":
            name = rec.get("event")
            if name == TURN_END:
                idle = True
            elif name == "prompting":
                idle = False
            elif name == "policy_violation" and idle:
                continue
        yield rec


def _first_event(path: Path, name: str) -> str | None:
    try:
        text = path.read_text()
    except OSError:
        return None
    for rec in _judged(records(text.splitlines())):
        if rec.get("dir") == "client" and rec.get("event") == name:
            return str(rec.get("message") or "")
    return None


def config_error(path: Path) -> str | None:
    """The `message` of the first `config_error` client event in the log at `path`."""
    return _first_event(path, "config_error")


def policy_violation(path: Path) -> str | None:
    """The `message` of the first `policy_violation` client event: the agent ran a tool the
    task's policy does not allow (`client.Client.backstop`)."""
    return _first_event(path, "policy_violation")


def settled_status(status: str, path: Path) -> str:
    """A session's status as its ACP log decides it, live or adopted after a restart: a policy
    violation or the rejection limit is `config_error` whatever the agent wrote, and so is a
    failure the client logged as a config problem, so no fix loop relaunches into it."""
    if policy_violation(path) is not None or rejection_limit(path) is not None:
        return "config_error"
    if status == "failed" and config_error(path) is not None:
        return "config_error"
    return status


def rejection_limit(path: Path) -> str | None:
    """The `message` of the first `rejection_limit` client event: the agent kept ending its
    turn after Kraft rejected a tool, past the launch's cap on continuations."""
    return _first_event(path, "rejection_limit")


VIOLATION_PREFIX = "tool policy violated: "
#: Begins every `rejection_limit` message (`client.Client.stop_after_rejections`).
REJECTION_PREFIX = "the agent ended its turn after Kraft rejected "
#: What a cause begins with when the session ran and was stopped, rather than failing to start.
RAN_PREFIXES = (VIOLATION_PREFIX, REJECTION_PREFIX)


def cause(text: str) -> str | None:
    """Why an ACP session stopped, from its log's text: the `message` of its `config_error`
    event, else `VIOLATION_PREFIX` + that of its `policy_violation` event, else that of its
    `rejection_limit` event (which carries its own `REJECTION_PREFIX`), else "". None when
    the text is not an ACP session log (no line of this format), so the caller keeps its own
    rule for other harnesses."""
    seen, found = False, {}
    for rec in _judged(records(text.splitlines())):
        seen = True
        if rec.get("dir") == "client" and rec.get("event") in (
            "config_error",
            "policy_violation",
            "rejection_limit",
        ):
            found.setdefault(rec["event"], str(rec.get("message") or ""))
    if not seen:
        return None
    if "config_error" in found:
        return found["config_error"]
    if "policy_violation" in found:
        return VIOLATION_PREFIX + found["policy_violation"]
    return found.get("rejection_limit", "")
