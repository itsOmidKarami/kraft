"""Reading a worker session's log back as structured lines (design 6c).

The log file is the child process's raw stdout+stderr — Kraft never sees the
lines as they are written, so there are no per-line timestamps to report. An
agent line that is itself JSON may carry its own; everything else reports
``t: None`` and the modal leaves the time column blank.

ponytail: no timestamps of our own until the adapter pipes the child's output
through the parent instead of handing it an fd (Kraft-7z6.19).
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

from kraft import render
from kraft.vocab import WorkItemStatus

#: Source classes the log modal filters on.
SOURCES = ("sys", "stdout", "agent", "tool")


def split_lines(text: str) -> list[str]:
    """The one line-numbering rule, shared by everything that numbers log lines.

    `str.splitlines()` splits on `\\r`, `\\v`, `\\x1c` and U+2028 as well as
    `\\n`; a reader watching a byte stream for `b"\\n"` cannot. Rather than let
    the writer (`adapters.subprocess._watch_log`) and the reader (`jsonl`)
    disagree about which line is line 4 -- the sidecar between them is keyed by
    that number -- both split on `"\\n"` alone. The trailing empty element a
    newline-terminated file leaves behind is dropped; a file that ends mid-line
    still counts that line.

    Callers must read the file with `newline=""`: the default universal-
    newlines mode folds a bare `\\r` into `\\n` on the way in, which would move
    a line boundary this function never put there.
    """
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


#: Rendered lines are capped here. The modal renders every line and a
#: `tool_result` for a large file read is tens of KB; the plain-text endpoint
#: (`FileResponse`, kraft.api.routes.sessions) serves the file itself and stays whole.
MAX_TEXT = 2000


def _shorten(text: str, limit: int = MAX_TEXT) -> str:
    return text if len(text) <= limit else text[:limit] + "…"


def _decode(line: str) -> dict | None:
    """The line as a JSON object, or None if it is not one."""
    stripped = line.strip()
    if not (stripped.startswith("{") and stripped.endswith("}")):
        return None
    try:
        obj = json.loads(stripped)
    except (json.JSONDecodeError, RecursionError):
        return None
    return obj if isinstance(obj, dict) else None


def _blocks(obj: dict) -> list[dict]:
    """`message.content[]`, where stream-json nests tool use and text.

    Every block, not just the first: an assistant message routinely leads with
    a `thinking` or `text` block and carries its `tool_use` after it.
    """
    message = obj.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def _acp_update(obj: dict) -> dict | None:
    """The `session/update` an ACP log line carries from the agent, or None."""
    msg = obj.get("msg") if obj.get("dir") == "from_agent" else None
    if not isinstance(msg, dict) or msg.get("method") != "session/update":
        return None
    update = (msg.get("params") or {}).get("update")
    return update if isinstance(update, dict) else None


#: ACP updates that are the agent speaking, and those that are its actions.
_ACP_AGENT = ("agent_message_chunk", "agent_thought_chunk")
_ACP_TOOL = ("tool_call", "tool_call_update")


def _classify_acp(obj: dict) -> tuple[str, str | None]:
    """An ACP session log line (`kraft.acp.log`): the agent's text and thoughts
    are `agent`, its tool calls `tool`, a line it printed that is not JSON-RPC
    `stdout`, and everything else -- the client's events, the prompt, the
    answer's stop -- `sys`. `t` is the line's own epoch time, as an ISO stamp."""
    t = obj.get("t")
    stamp = (
        datetime.fromtimestamp(t, UTC).isoformat()
        if isinstance(t, int | float) and not isinstance(t, bool)
        else None
    )
    if obj.get("dir") == "stray":
        return "stdout", stamp
    kind = (_acp_update(obj) or {}).get("sessionUpdate")
    if kind in _ACP_AGENT:
        return "agent", stamp
    if kind in _ACP_TOOL:
        return "tool", stamp
    return "sys", stamp


def _acp_text(update: dict) -> str:
    content = update.get("content")
    text = content.get("text") if isinstance(content, dict) else None
    return text if isinstance(text, str) else ""


def _acp_summary(obj: dict, line: str) -> str:
    """One readable line for an ACP log line. A message chunk is its own text,
    whole up to `MAX_TEXT` and unstripped, so consecutive chunks join back into
    what the agent said; a tool call is its title or kind and the argument
    worth naming (`Run ls`, `execute(ls)`); an update to one, its status."""
    if obj.get("dir") == "stray":
        return _shorten(_text(obj.get("text")))
    if obj.get("dir") == "client":
        message = _text(obj.get("message"))
        return _shorten(f"{obj.get('event')}: {message}" if message else str(obj.get("event")), 200)
    update = _acp_update(obj)
    kind = (update or {}).get("sessionUpdate")
    if kind == "agent_message_chunk":
        return _shorten(_acp_text(update))
    if kind == "agent_thought_chunk":
        return _shorten("thinking: " + _acp_text(update), 200)
    if kind == "tool_call":
        name = _text(update.get("title")) or _text(update.get("kind")) or "tool"
        target = _tool_target(update.get("rawInput"))
        return _shorten(f"{name}({target})" if target and target not in name else name, 200)
    if kind == "tool_call_update":
        return f"tool {update.get('status') or 'update'}"
    if kind:
        return str(kind)
    msg = obj.get("msg")
    if isinstance(msg, dict):
        if isinstance(msg.get("method"), str):
            return msg["method"]
        result = msg.get("result")
        if isinstance(result, dict) and result.get("stopReason"):
            return f"stop: {result['stopReason']}"
    return _shorten(line, 200)


def _classify_obj(obj: dict | None) -> tuple[str, str | None]:
    if obj is None:
        return "stdout", None
    if "kraft_acp" in obj:
        return _classify_acp(obj)
    kind = obj.get("type")
    if kind in ("system", "result"):
        # the stream's own bookkeeping: the init line, the rate-limit lines and
        # the final envelope are the session speaking, not the agent
        src = "sys"
    elif kind in ("tool_use", "tool_result") or any(
        b.get("type") in ("tool_use", "tool_result") for b in _blocks(obj)
    ):
        src = "tool"
    else:
        src = "agent"
    t = obj.get("timestamp") or obj.get("t")
    return src, t if isinstance(t, str) else None


def classify(line: str) -> tuple[str, str | None]:
    """(source, timestamp) for one raw log line."""
    return _classify_obj(_decode(line))


def _tool_target(inp: object) -> str:
    """The one argument worth naming beside a tool: its path, pattern or command."""
    if not isinstance(inp, dict):
        return ""
    for key in ("file_path", "path", "pattern", "command", "url", "query"):
        value = inp.get(key)
        if isinstance(value, str) and value:
            return _shorten(value, 120)
    return ""


#: A sub-agent's label is cut here: it prefixes every one of its rows.
LABEL_MAX = 200
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_RUNNING = "Running "


def plain_lines(path: Path) -> Iterator[str]:
    """The log as text a browser tab can show: each line with its ANSI escapes
    removed, read as it streams. The file itself is not touched."""
    with path.open("rb") as fh:
        for line in fh:
            yield render.strip_ansi(line.decode("utf-8", errors="replace"))


def label(text: str) -> str:
    """`text` as a one-line label: whitespace runs folded, escape sequences and
    control characters dropped, cut to `LABEL_MAX`."""
    text = _CONTROL.sub("", render.strip_ansi(re.sub(r"\s+", " ", text))).strip()
    return text if len(text) <= LABEL_MAX else text[: LABEL_MAX - 1] + "…"


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


def agent_fields(obj: dict | None, agents: dict[str, tuple[str, str | None]]) -> dict:
    """Which Claude Code sub-agent wrote this line: its `agent`, `agent_label`
    and `agent_type`, plus `agent_status` (Claude Code's own word) on a
    `task_updated` or `task_notification`. `{}` for a main-agent line, a
    background Bash job's line or one that did not decode.

    `agents` is the reader's memory of the ids it has seen belong to a
    sub-agent (id -> (label, type)); this learns into it. A `task_started`
    names a sub-agent by `task_type: local_agent` (a job has none), a
    `task_progress` by its `subagent_type`, a message line by `agent_id`. The
    `task_updated` and `task_notification` lines carry neither, so they are a
    sub-agent's only once its id is in `agents`.
    """
    if obj is None:
        return {}
    kind, subtype = obj.get("type"), obj.get("subtype")
    own, fallback = "", ""
    if kind == "system":
        agent_id = _text(obj.get("task_id"))
        if subtype == "task_started" and obj.get("task_type") == "local_agent":
            own = label(_text(obj.get("description")))
        elif subtype == "task_progress" and _text(obj.get("subagent_type")):
            fallback = label(_text(obj.get("description")).removeprefix(_RUNNING))
        elif subtype in ("task_updated", "task_notification") and agent_id in agents:
            pass
        else:
            return {}
    else:
        agent_id = _text(obj.get("agent_id"))
        own = label(_text(obj.get("task_description")))
    if not agent_id:
        return {}
    known_label, known_type = agents.get(agent_id, ("", None))
    kind_of = _text(obj.get("subagent_type")) or known_type
    name = own or known_label or fallback or label(kind_of or "") or "sub-agent"
    agents[agent_id] = (name, kind_of)
    fields = {"agent": agent_id, "agent_label": name}
    if kind_of:
        fields["agent_type"] = kind_of
    if subtype == "task_updated":
        patch = obj.get("patch")
        status = patch.get("status") if isinstance(patch, dict) else None
    else:
        status = obj.get("status") if subtype == "task_notification" else None
    if isinstance(status, str) and status:
        fields["agent_status"] = status
    return fields


def in_agent(row: dict, agent: str | None) -> bool:
    """Whether `row` belongs in a view filtered to `agent` (an id, or `"main"`).

    A row that did not decode (`src` stdout) says nothing about who wrote it,
    and the truncation marker is no line at all: both stay in every filter.
    """
    if agent is None or "truncated" in row or row.get("src") == "stdout":
        return True
    if agent == "main":
        return not row.get("agent")
    return row.get("agent") == agent


def _count(n: object) -> str:
    return f"{round(n / 1000)}k" if isinstance(n, int | float) and n >= 1000 else str(n)


def _seconds(ms: object) -> str:
    secs = round(ms / 1000) if isinstance(ms, int | float) else 0
    return f"{secs}s" if secs < 60 else f"{secs // 60}m {secs % 60}s"


def _usage_bits(obj: dict, *, tools: bool) -> list[str]:
    usage = obj.get("usage")
    if not isinstance(usage, dict):
        return []
    bits = []
    if isinstance(usage.get("total_tokens"), int | float):
        bits.append(f"{_count(usage['total_tokens'])} tokens")
    uses = usage.get("tool_uses")
    if tools and isinstance(uses, int) and uses:
        bits.append(f"{uses} tool use{'' if uses == 1 else 's'}")
    if not tools and isinstance(usage.get("duration_ms"), int | float):
        bits.append(_seconds(usage["duration_ms"]))
    return bits


def _agent_summary(obj: dict, line: str) -> str:
    """What a sub-agent's row says after its prefix: the spec's table for the
    `task_*` lines, today's summary for a message line."""
    subtype = obj.get("subtype") if obj.get("type") == "system" else None
    if subtype is None:
        return summary(obj, line)
    if subtype == "task_started":
        kind = _text(obj.get("subagent_type"))
        return f"started ({kind})" if kind else "started"
    if subtype == "task_updated":
        patch = obj.get("patch")
        return _text(patch.get("status") if isinstance(patch, dict) else None) or "updated"
    if subtype == "task_progress":
        bits = ([_text(obj.get("last_tool_name"))] if obj.get("last_tool_name") else []) + (
            _usage_bits(obj, tools=True)
        )
        return " · ".join(bits) or "progress"
    answer = _text(obj.get("summary")).strip().splitlines()
    head = ": ".join(
        w for w in (_text(obj.get("status")), _shorten(answer[0], 200) if answer else "") if w
    )
    return " · ".join([head or "finished", *_usage_bits(obj, tools=False)])


def summary(obj: dict | None, line: str, agent: dict | None = None) -> str:
    """One readable line for the modal and for `kraft view logs`.

    A wall of raw stream-json is not the log Kraft-77z asks for. `text` still
    carries the raw line and the plain-text endpoint still serves the file, so
    nothing is lost -- this is the column a reader scans.

    With `agent` (the row's `agent_fields`) the line is a sub-agent's, and
    starts `↳ <label>: ` so interleaved sub-agents stay readable in every view.
    """
    if obj is None:
        return _shorten(line)
    if "kraft_acp" in obj:
        return _acp_summary(obj, line)
    if agent:
        return f"↳ {agent['agent_label']}: {_agent_summary(obj, line)}"
    kind = obj.get("type")
    if kind == "system":
        model = obj.get("model")
        if isinstance(model, str) and model:
            return f"init {model}"
        return f"system {obj.get('subtype') or ''}".strip()
    if kind == "result":
        return "result: error" if obj.get("is_error") else "result: success"
    for block in _blocks(obj):
        btype = block.get("type")
        if btype == "tool_use":
            return _shorten(
                f"{block.get('name') or 'tool'}({_tool_target(block.get('input'))})", 200
            )
        if btype == "tool_result":
            return "tool result"
        if btype == "text":
            text = block.get("text")
            if isinstance(text, str) and text.strip():
                return _shorten(text.strip().splitlines()[0], 200)
        if btype in ("thinking", "redacted_thinking"):
            # `thinking` carries the model's private reasoning -- often empty
            # under extended thinking + prompt caching -- and its `signature`
            # is a base64 blob no reader wants dumped raw.
            thinking = block.get("thinking")
            if isinstance(thinking, str) and thinking.strip():
                return _shorten("thinking: " + thinking.strip().splitlines()[0], 200)
            return "thinking"
    # A shape this function doesn't know yet (a new stream-json event kind).
    # Its bare `type` is still a real word, unlike the raw JSON -- Kraft-5x45w.
    if isinstance(kind, str) and kind:
        return _shorten(kind)
    return _shorten(line)


def read_times(path: Path) -> dict[int, str]:
    """Line number -> timestamp, from the sidecar the adapter's drain thread writes.

    An adopted session (reattached after a restart) has no sidecar, and neither
    does a log written before this existed — both read as an empty map and the
    time column stays blank rather than lying.
    """
    times: dict[int, str] = {}
    try:
        with path.open(errors="replace", newline="") as fh:
            text = fh.read()
        for line in split_lines(text):
            _stamp(line, times, 0)
    except OSError:
        pass
    return times


def _stamp(line: str | bytes, times: dict[int, str], first: int) -> None:
    """One sidecar row into `times`, if it names a line numbered `first` or later."""
    try:
        row = json.loads(line)
    except json.JSONDecodeError:
        return
    if isinstance(row, dict) and isinstance(row.get("n"), int) and row["n"] >= first:
        times[row["n"]] = row.get("t")


def times_path(log_path: Path) -> Path:
    return log_path.with_suffix(".times.jsonl")


#: What any reader hands back of one log, at most: the last this-many bytes. A
#: runaway session wrote 187MB into one log (Kraft-2vvus); the whole-file view
#: is the plain-text endpoint, which streams the file from disk.
MAX_LOG_BYTES = 2 * 1024 * 1024
#: One line is held in memory up to this size; the rest of it is read past.
#: Rendering keeps only `MAX_TEXT` characters of it anyway.
MAX_LINE_BYTES = 1024 * 1024
_CHUNK = 64 * 1024


def _row(
    n: int, line: str, times: dict[int, str], agents: dict[str, tuple[str, str | None]]
) -> tuple[dict, dict | None, dict]:
    """`(row, obj, fields)`: the row, the object the line decoded to (None if it
    did not) and its `agent_fields`, so a caller that folds the lines decodes
    none of them twice."""
    obj = _decode(line)
    src, t = _classify_obj(obj)
    fields = agent_fields(obj, agents)
    row = {
        "n": n,
        "t": t or times.get(n),
        "src": src,
        "text": _shorten(line),
        "summary": summary(obj, line, fields),
        **fields,
    }
    return row, obj, fields


def _marker(lines: int, nbytes: int) -> dict:
    """The row that says a reader was handed a tail, not the log. `n` is -1:
    it is no line of the file, and it sorts before every line that is."""
    text = (
        f"… {lines} earlier lines ({nbytes} bytes) not shown: this log is over "
        f"{MAX_LOG_BYTES} bytes, so only its end is read. The plain-text log has all of it."
    )
    return {
        "n": -1,
        "t": None,
        "src": "sys",
        "text": text,
        "summary": text,
        "truncated": {"lines": lines, "bytes": nbytes},
    }


class Tail:
    """One reader's place in one session log: each byte is read once.

    The first read opens on the last `MAX_LOG_BYTES` of the file, at a line
    boundary, and says so with a `_marker` row; every read after it seeks to
    where the last one stopped. A line still being written is held back until
    its newline arrives, or until the `final` read after the session ended --
    `split_lines`' rule that a file ending mid-line still counts that line. The
    sidecar of timestamps is read forward the same way.
    """

    def __init__(self, path: Path):
        self.path = path
        self._offset: int | None = None  # None until the file has been opened
        self._n = 0
        self._pending = bytearray()
        self._pending_open = False  # a line has begun that has no newline yet
        self._times_offset = 0
        self._times: dict[int, str] = {}
        self._agents: dict[str, tuple[str, str | None]] = {}  # sub-agent id -> (label, type)
        from kraft.subagents import Fold  # it imports this module

        # shortcut: the list covers the log's last 2 MB; store it when long sessions lose
        # early sub-agents from it.
        self._fold = Fold()

    @property
    def next_line(self) -> int:
        """The number the next line read will get: where "now" is in the log."""
        return self._n

    def read(self, *, final: bool = False) -> list[dict]:
        """The rows written since the last read. A missing log is no rows."""
        try:
            with self.path.open("rb") as fh:
                rows = [] if self._offset is not None else self._open_window(fh)
                fh.seek(self._offset or 0)
                lines = self._complete_lines(fh, final)
                self._offset = fh.tell()
        except OSError:
            return []
        first = self._n - len(lines)
        self._read_times(first)
        for i, line in enumerate(lines):
            row, obj, fields = _row(first + i, line, self._times, self._agents)
            self._fold.feed(obj, fields)
            rows.append(row)
        self._times = {n: t for n, t in self._times.items() if n >= self._n}
        return rows

    def subagents(self, *, ended: bool) -> list[dict]:
        """The sub-agents the rows read so far show, first seen first. `ended`:
        the session is no longer running, so one still going is `cut_off`."""
        return self._fold.entries(ended=ended)

    def subagent(self, agent_id: str, *, ended: bool) -> dict | None:
        """One of them with its whole `prompt` and `answer`, or None."""
        return self._fold.entry(agent_id, ended=ended)

    def _open_window(self, fh) -> list[dict]:
        """Skip to the last `MAX_LOG_BYTES`, counting the lines skipped."""
        start = os.fstat(fh.fileno()).st_size - MAX_LOG_BYTES
        if start <= 0:
            self._offset = 0
            return []
        while chunk := fh.read(min(_CHUNK, start - fh.tell())):
            self._n += chunk.count(b"\n")
        fh.seek(start - 1)
        if fh.read(1) != b"\n":  # the window opens mid-line: skip that line whole
            while (part := fh.readline(_CHUNK)) and not part.endswith(b"\n"):
                pass
            self._n += 1 if part else 0
        self._offset = fh.tell()
        return [_marker(self._n, self._offset)]

    def _complete_lines(self, fh, final: bool) -> list[str]:
        lines = []
        while chunk := fh.readline(_CHUNK):
            self._pending_open = True
            room = MAX_LINE_BYTES - len(self._pending)
            if room > 0:
                self._pending += chunk[:room]
            if chunk.endswith(b"\n"):
                lines.append(self._take())
        if final and self._pending_open:
            lines.append(self._take())
        return lines

    def _take(self) -> str:
        line = bytes(self._pending).removesuffix(b"\n")
        self._pending.clear()
        self._pending_open = False
        self._n += 1
        return line.decode("utf-8", errors="replace")

    def _read_times(self, first: int) -> None:
        """New sidecar rows, keeping only lines numbered `first` or later."""
        try:
            with times_path(self.path).open("rb") as fh:
                fh.seek(self._times_offset)
                while (row := fh.readline(_CHUNK)).endswith(b"\n"):
                    _stamp(row, self._times, first)
                    self._times_offset = fh.tell()
        except OSError:
            pass


def jsonl(path: Path, *, start_line: int = 0) -> Iterator[dict]:
    """Structured lines from `start_line` onward, bounded as `Tail` bounds them,
    behind a truncation marker when it had to. Missing file yields nothing."""
    for row in Tail(path).read(final=True):
        if row["n"] >= start_line or "truncated" in row:
            yield row


def pick_session(item: dict, *, follow: bool) -> tuple[dict | None, str | None]:
    """The session to show for `item` (the detail read, `full=True`) when none
    is named, and a sentence naming the one passed over, or None.

    The newest, or, while the item is stopped, the one that stopped it, as the
    board's stop card names it: an auto-escalation starts the moment an item
    stops, so the newest log was the escalation's and not why it stopped
    (R12a-03). `follow` still takes the newest, the one that can still write.
    `(None, None)` when no session has run."""
    sessions = item.get("worker_sessions") or []
    if not sessions:
        return None, None
    newest = sessions[-1]
    stop = item.get("stop") if item.get("status") == WorkItemStatus.NEEDS_HUMAN else None
    stopped = newest
    if stop:
        named = (stop.get("facts") or {}).get("session_id")
        stopped = next((s for s in sessions if s["id"] == named), None) or next(
            (
                s
                for s in reversed(sessions)
                if s["node_id"] == stop.get("node") and s["hook_point"] != "escalation"
            ),
            newest,
        )
    if stopped is newest:
        return newest, None
    shown, other = (newest, stopped) if follow else (stopped, newest)
    return shown, (
        f"showing {shown['hook_point']} ({shown['status']}); "
        f"the session that stopped the item is {stopped['hook_point']} ({stopped['status']}), "
        f"the newest is {newest['hook_point']} ({newest['status']}): "
        f"kraft view logs {item['id']} --session {other['id']}"
    )
