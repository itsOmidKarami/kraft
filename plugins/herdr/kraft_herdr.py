"""Kraft in Herdr: one tab per live work item, its state in Herdr's sidebar.

Stdlib only, and Python 3.9 at the floor: Herdr can restart a tab with the
system's `python3`, which on macOS is 3.9. It imports nothing from Kraft: it
talks to Kraft through the `kraft` command and to Herdr through the `herdr`
command, so either can change inside and this keeps working.

Entry points (`herdr-plugin.toml`), each `python3 kraft_herdr.py <name>`:

  start     startup hook and action: open the bridge pane unless it is open
  bridge    the long-running loop that keeps the tabs and states current
  item      one item's tab: follow its worker sessions' log (reads KRAFT_ITEM)
  takeover  action: open `kraft item takeover` beside the focused item tab
"""

from __future__ import annotations

import fcntl
import json
import os
import queue
import shlex
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

#: What the workspace the bridge opens in is called, and the identity a report
#: carries. `custom:` is the prefix Herdr's `report-agent` gives hook-fed agents.
WORKSPACE = "Kraft"
SOURCE = "custom:kraft"
AGENT = "kraft"
PLUGIN_ID = "kraft"

#: Items whose chain has ended. Their tab stays (a person closes it), idle.
FINISHED = frozenset({"done", "cancelled", "archived"})
#: Moving into one of these is the moment a person is needed.
NEEDS_A_PERSON = frozenset({"needs_you", "failed"})

#: What names the bridge's own tab, so the next `start` finds it.
BRIDGE_LABEL = "kraft bridge"

#: Herdr truncates a tab's name itself; this keeps the label readable first.
LABEL_LIMIT = 60
TITLE_LIMIT, BODY_LIMIT = 80, 240

#: The bridge re-reads the board at least this often, and no more often than
#: DEBOUNCE while events arrive. The stream can drop a slow client (the server
#: closes it with 1011), so the periodic pass is what makes a missed event
#: cost at most a minute.
RECONCILE_EVERY = 60.0
DEBOUNCE = 1.0
#: Seconds between reconnects: doubles from the first to the second, and a
#: stream that stayed up a while starts over.
BACKOFF_MIN, BACKOFF_MAX = 1.0, 30.0

#: Seconds before a call is given up: a hung one would stop the bridge for good.
HERDR_TIMEOUT, KRAFT_TIMEOUT = 15.0, 60.0

DEFAULT_CONFIG = {"notify": False, "kraft": "kraft"}

#: Kraft's `display_status` (`kraft.vocab.display.DisplayStatus`) to the state
#: Herdr understands. `report-agent` takes only idle, working, blocked and
#: unknown: Herdr derives "done" itself (idle and not yet seen), so a finished
#: item is idle. `blocked` is Herdr's word for "a person is needed", which is
#: Kraft's `needs_you` and `failed`; Kraft's own `blocked` (waiting on another
#: item) needs nobody, so it is idle.
STATES: dict[str, str] = {
    "running": "working",
    "escalated": "working",
    "taken_over": "working",
    "needs_you": "blocked",
    "failed": "blocked",
    "paused": "idle",
    "waiting": "idle",
    "queued": "idle",
    "blocked": "idle",
    "done": "idle",
    "cancelled": "idle",
    "archived": "idle",
}

#: The label shown beside the state, where the item's own row has nothing
#: better to say.
_LABELS: dict[str, str] = {
    "running": "running",
    "escalated": "helper agent",
    "taken_over": "taken over",
    "needs_you": "needs you",
    "failed": "failed",
    "paused": "paused",
    "waiting": "waiting",
    "queued": "queued",
    "blocked": "after another item",
    "done": "merged",
    "cancelled": "cancelled",
    "archived": "archived",
}

#: A status Kraft sends that this file has never heard of reads as unknown, not
#: as a crash: the bridge outlives Kraft upgrades.
UNKNOWN = "unknown"


def _now() -> datetime:
    return datetime.now()


def _since_text(iso: str, now: datetime | None = None) -> str:
    """Local time of a takeover: `HH:MM` today, `YYYY-MM-DD HH:MM` earlier
    (the same rule as `kraft.takeover.since_text`; this file imports no Kraft)."""
    t = datetime.fromisoformat(iso).astimezone()
    today = (now or _now()).astimezone().date()
    return t.strftime("%H:%M" if t.date() == today else "%Y-%m-%d %H:%M")


def state_for(item: dict) -> tuple[str, str]:
    """`(herdr_state, label)` for one row of `kraft view list --json`."""
    status = item.get("display_status") or ""
    state = STATES.get(status, UNKNOWN)
    label = _LABELS.get(status, status or UNKNOWN)
    if status == "running" and item.get("current_node_id"):
        label = str(item["current_node_id"])
    elif status == "needs_you" and item.get("pending_gate"):
        label = str(item["pending_gate"])
    elif status == "taken_over" and (item.get("takeover") or {}).get("since"):
        try:
            label = f"taken over since {_since_text(item['takeover']['since'])}"
        except ValueError:
            pass  # a malformed time must not break every item's reconcile
    return state, label


def tab_label(item: dict) -> str:
    """The tab's name, and how a tab is found again after Herdr restarts."""
    return f"{item['id'][:8]} {item.get('title') or ''}".strip()[:LABEL_LIMIT]


def log(message: str) -> None:
    """The bridge's pane is its only log, and nothing restarts the bridge, so
    every line is flushed."""
    print(f"{time.strftime('%H:%M:%S')} {message}", flush=True)


class CommandFailed(RuntimeError):
    pass


class Unclear(CommandFailed):
    """No answer, or one that can't be read: the command may have done its work."""


def _call(argv: list[str], timeout: float) -> str:
    """What a `herdr` or `kraft` command prints."""
    said = " ".join([Path(argv[0]).name, *argv[1:4]])
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise Unclear(f"{said}: no answer in {timeout:.0f}s") from None
    if done.returncode:
        raise CommandFailed(f"{said}: {done.stderr.strip() or done.returncode}")
    return done.stdout


def _dig(answer: dict, *keys: str):
    """One value out of Herdr's answer, which a newer Herdr may shape differently."""
    try:
        for key in keys:
            answer = answer[key]
    except (KeyError, TypeError):
        raise Unclear(f"herdr: no {'.'.join(keys)} in its answer") from None
    return answer


class Herdr:
    """The `herdr` command, and nothing else of Herdr.

    Most commands answer with JSON of the shape `{"result": {...}}`; the keys
    read below are the ones the socket API schema names.
    """

    def __init__(self, binary: str | None = None) -> None:
        self.binary = binary or os.environ.get("HERDR_BIN_PATH") or "herdr"
        self.plugin = os.environ.get("HERDR_PLUGIN_ID") or PLUGIN_ID

    def run(self, *args: str) -> dict:
        """The answer, or {} for none: where one is needed, `_dig` says it is missing."""
        try:
            return json.loads(_call([self.binary, *args], HERDR_TIMEOUT))["result"]
        except (ValueError, KeyError, TypeError):
            return {}

    def make_workspace(self, label: str) -> tuple[str, str]:
        """A new workspace, without taking focus, and the pane of the shell Herdr
        starts it with."""
        made = self.run("workspace", "create", "--label", label, "--no-focus")
        return _dig(made, "workspace", "workspace_id"), _dig(made, "root_pane", "pane_id")

    def open_tab(self, workspace: str, entrypoint: str, *extra: str) -> dict:
        """Open one of the plugin's panes as a tab: `pane_id`, `tab_id`, `terminal_id`."""
        opened = self.run(
            "plugin", "pane", "open", "--plugin", self.plugin, "--entrypoint", entrypoint,
            "--workspace", workspace, "--placement", "tab", *extra, "--no-focus",
        )  # fmt: skip
        pane = _dig(opened, "plugin_pane", "pane")
        _dig(pane, "pane_id"), _dig(pane, "tab_id")
        return pane

    def open_item_tab(self, workspace: str, item_id: str) -> dict:
        """The `item` entrypoint has no argv of its own: the item travels in the
        environment."""
        return self.open_tab(workspace, "item", "--env", f"KRAFT_ITEM={item_id}")

    def open_bridge_tab(self, workspace: str) -> dict:
        return self.open_tab(workspace, "bridge")

    def rename_pane(self, pane: dict, label: str) -> None:
        """How it is found again once Herdr has restarted."""
        self.run("pane", "rename", pane["pane_id"], label)

    def rename_tab(self, pane: dict, label: str) -> None:
        """What Herdr's tab bar and sidebar show."""
        self.run("tab", "rename", pane["tab_id"], label)

    def close(self, pane: str) -> None:
        self.run("pane", "close", pane)

    def report(self, pane: str, state: str, label: str, resume: list[str] | None = None) -> None:
        """Say what the item is doing. Herdr ignores a `--seq` that is not higher
        than the last it took, across restarts of this bridge too, so the
        sequence is the clock."""
        args = [
            "pane", "report-agent", pane, "--source", SOURCE, "--agent", AGENT,
            "--state", state, "--message", label,
            "--seq", str(time.time_ns() // 1_000_000),
        ]  # fmt: skip
        self.run(*args, *(["--", *resume] if resume else []))
        # The sidebar's label comes from metadata: `--message` only explains a
        # block. Herdr shows an idle agent nobody has looked at yet as `done`,
        # so an idle label is given for both. Each call replaces the whole map.
        shown = (state, "done") if state == "idle" else (state,)
        labels = [part for s in shown for part in ("--state-label", f"{s}={label}")]
        try:
            self.run("pane", "report-metadata", pane, "--source", SOURCE, "--agent", AGENT, *labels)
        except CommandFailed as exc:  # the state is in: a missing label must not lose it
            log(f"{pane}: {exc}")

    def panes(self) -> list[dict]:
        """Every pane of every workspace: a person may have moved one of ours."""
        panes = _dig(self.run("pane", "list"), "panes")
        for pane in panes:
            _dig(pane, "pane_id")
        return panes

    def shows_item(self, pane: dict, item_id: str) -> bool:
        """Whether a pane runs that item's tab. After a restart Herdr holds back a tab
        with an agent until someone opens it, and runs nothing there. It names a
        built-in agent there, as in a person's own tab that has the id by now, but
        not any other, like ours, until that is reported again."""
        try:
            info = self.run("pane", "process-info", "--pane", pane["pane_id"])
        except CommandFailed as exc:
            if "pane_not_found" in str(exc):
                return pane.get("agent") in (None, AGENT)
            raise
        for process in _dig(info, "process_info", "foreground_processes"):
            argv = process.get("argv") or []
            for at, part in enumerate(argv):
                if Path(part).name == Path(__file__).name:
                    # A tab the bridge opened has its item in the environment, not here.
                    return argv[at + 1 :][:2] in (["item"], ["item", item_id])
        return False

    def split(self, pane: str) -> str:
        """A new shell beside `pane`, focused: a person is about to type there."""
        made = self.run("pane", "split", pane, "--direction", "right", "--focus")
        return _dig(made, "pane", "pane_id")

    def run_in(self, pane: str, command: str) -> None:
        self.run("pane", "run", pane, command)

    def notify(self, title: str, body: str) -> None:
        self.run(
            "notification", "show", title[:TITLE_LIMIT], "--body", body[:BODY_LIMIT],
            "--sound", "request",
        )  # fmt: skip


def acquire_lock(state_dir: Path):
    """Take `bridge.lock`, or None when another bridge holds it. Herdr runs the
    startup hook again on a live handoff, and two bridges would report
    over each other. The lock goes when the process does, so a bridge that
    was killed leaves nothing to clean up."""
    state_dir.mkdir(parents=True, exist_ok=True)
    handle = open(state_dir / "bridge.lock", "w")  # noqa: SIM115 -- held for the life of the process
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


class Bridge:
    """Keeps Herdr's tabs and agent states equal to Kraft's board."""

    def __init__(self, herdr: Herdr, kraft: str, state_dir: Path, *, notify: bool = False) -> None:
        self.herdr, self.kraft, self.state_dir, self.notify = herdr, kraft, state_dir, notify
        #: Items whose tab Herdr may have opened without saying which it is.
        self._unclear: set[str] = set()

    # -- the file that outlives a restart ------------------------------------

    @property
    def _panes_file(self) -> Path:
        return self.state_dir / "panes.json"

    def _load(self) -> dict:
        try:
            data = json.loads(self._panes_file.read_text())
            items = {i: r for i, r in data["items"].items() if isinstance(r, dict)}
            for item_id, record in items.items():
                # Only a title the bridge gave starts with the item's id.
                if not str(record.get("label")).startswith(item_id[:8]):
                    record["label"] = None
            return {**data, "items": items}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return {"items": {}}

    def _save(self, data: dict) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        scratch = self._panes_file.with_suffix(".tmp")
        scratch.write_text(json.dumps(data, indent=2))
        scratch.replace(self._panes_file)

    # -- Kraft ---------------------------------------------------------------

    def _kraft(self, *args: str) -> str:
        return _call([self.kraft, *args], KRAFT_TIMEOUT)

    def _board(self) -> list[dict]:
        # --all: without it the list is scoped to the repo the bridge runs in.
        # --include-abandoned: a cancelled item is stored abandoned, and would
        # otherwise vanish from the list as if it were archived.
        return json.loads(self._kraft("view", "list", "--all", "--include-abandoned", "--json"))

    def _stop_reason(self, item_id: str, fallback: str) -> str:
        try:
            shown = json.loads(self._kraft("view", "show", item_id, "--json"))
            return str(shown.get("stop_reason") or fallback)
        except (CommandFailed, ValueError, AttributeError):
            return fallback

    # -- the reconcile -------------------------------------------------------

    def reconcile(self) -> None:
        """Make every unfinished item have a tab, report every tab's state, and
        report an item that left the board finished, once."""
        board = self._board()
        panes = self.herdr.panes()
        data = self._load()
        records: dict[str, dict] = data["items"]
        seen = set()
        try:
            for item in board:
                seen.add(item["id"])
                try:
                    self._one(item, panes, records)
                except CommandFailed as exc:
                    log(f"{item['id'][:8]}: {exc}")
            for item_id in [i for i in records if i not in seen]:
                try:
                    self._finish(item_id, "archived", panes, records)
                except CommandFailed as exc:
                    log(f"{item_id[:8]}: {exc}")
        finally:  # or the next pass opens every tab of this one again
            self._save(data)

    def _find(
        self, item_id: str, panes: list[dict], records: dict[str, dict], label: str | None = None
    ) -> dict | None:
        """The item's pane. Its terminal is the same through a move and a rename,
        until Herdr restarts. Then the title the bridge gave it finds it, and last its
        id: Herdr's ids start over when its saved session is lost, and then name a
        person's own panes, so what runs there has to say it too. A name a person gave
        is never enough: two panes can share one."""
        record = records.get(item_id, {})
        for pane in panes:
            if record.get("terminal") and pane.get("terminal_id") == record["terminal"]:
                return pane
        others = {r.get("terminal") for r in records.values() if r is not record} - {None}
        free = [p for p in panes if p.get("terminal_id") not in others]
        for pane in free:
            if pane.get("label") and pane["label"] in (label, record.get("label")):
                return pane
        for pane in free:
            if pane["pane_id"] == record.get("pane"):
                return pane if self.herdr.shows_item(pane, item_id) else None
        return None

    @staticmethod
    def _workspace(panes: list[dict]) -> str:
        """Items open beside the bridge, wherever a person has moved it: a move to
        another workspace changes its pane's id, so then its name finds it."""
        here = os.environ.get("HERDR_PANE_ID")
        found = [p for p in panes if p["pane_id"] == here]
        found += [p for p in panes if p.get("label") == BRIDGE_LABEL]
        return found[0]["workspace_id"] if found else os.environ.get("HERDR_WORKSPACE_ID", "")

    def _finish(
        self, item_id: str, status: str, panes: list[dict], records: dict[str, dict]
    ) -> None:
        """Say a tab's item has ended, once. A tab someone closed has nothing to say."""
        record = records[item_id]
        if record.get("finished") or not record.get("pane"):
            return
        if pane := self._find(item_id, panes, records):
            self.herdr.report(pane["pane_id"], "idle", state_for({"display_status": status})[1])
        record.update(finished=True, status=status)

    def _one(self, item: dict, panes: list[dict], records: dict[str, dict]) -> None:
        status = item.get("display_status") or ""
        if status in FINISHED:
            # No record means a finished item that never had a tab: it gets none.
            if item["id"] in records:
                self._finish(item["id"], status, panes, records)
            return
        record = records.setdefault(item["id"], {})
        label = tab_label(item)
        pane = self._find(item["id"], panes, records, label)
        if pane is None:
            if item["id"] in self._unclear:
                return
            try:
                pane = self.herdr.open_item_tab(self._workspace(panes), item["id"])
            except Unclear:
                self._unclear.add(item["id"])
                log(f"{item['id'][:8]}: its tab may be open; no other until the bridge restarts")
                raise
            record.update(label=None, named=None, tab=None)  # a new tab can have an old one's id
        # Written down before anything can fail: the next pass must find this tab,
        # not open a second. A pane is one item's, whatever an older record says.
        for other in records.values():
            if other.get("pane") == pane["pane_id"]:
                other["pane"] = None
        record.update(pane=pane["pane_id"], terminal=pane.get("terminal_id"))
        try:
            self._name(pane, label, record, panes)
        except CommandFailed as exc:  # the next pass tries again
            log(f"{item['id'][:8]}: {exc}")
        state, text = state_for(item)
        resume = resume_command(item["id"], self.kraft)
        self.herdr.report(pane["pane_id"], state, text, resume=resume)
        before = record.get("status")
        record.update(status=status, finished=False)
        if self.notify and before and before != status and status in NEEDS_A_PERSON:
            reason = self._stop_reason(item["id"], text)
            self.herdr.notify(item.get("title") or item["id"], reason)

    def _name(self, pane: dict, label: str, record: dict, panes: list[dict]) -> None:
        """Give the pane and its tab the item's title: each once a title, so a
        person's own name for one stays."""
        if record.get("label") != label:
            self.herdr.rename_pane(pane, label)
            record["label"] = label
        if record.get("named") != [pane["tab_id"], label]:
            # A tab with other panes in it may be a person's, unless we named it before.
            shared = sum(p.get("tab_id") == pane["tab_id"] for p in panes) > 1
            tab = not shared or pane["tab_id"] == record.get("tab")
            if tab:
                self.herdr.rename_tab(pane, label)
            record.update(named=[pane["tab_id"], label], tab=pane["tab_id"] if tab else None)

    # -- the loop ------------------------------------------------------------

    def run(self, *, max_cycles: int | None = None) -> None:
        """Hold the stream open for ever. `max_cycles` is for tests only."""
        delay, cycles = BACKOFF_MIN, 0
        while max_cycles is None or cycles < max_cycles:
            cycles += 1
            started = time.monotonic()
            try:
                self._follow_once()
            except Exception as exc:  # nothing restarts the bridge: it survives everything
                log(f"error: {exc}")
            if time.monotonic() - started > BACKOFF_MAX:
                delay = BACKOFF_MIN
            log(f"stream ended; reconnecting in {delay:.0f}s")
            time.sleep(delay)
            delay = min(delay * 2, BACKOFF_MAX)

    def _reconcile_quietly(self) -> None:
        try:
            self.reconcile()
        except Exception as exc:
            log(f"error: {exc}")

    def _follow_once(self) -> None:
        stream = subprocess.Popen(
            [self.kraft, "view", "events", "--all", "-f", "--json"],
            stdout=subprocess.PIPE, text=True,
        )  # fmt: skip
        lines: queue.Queue[str | None] = queue.Queue()

        def pump() -> None:
            for line in stream.stdout:
                lines.put(line)
            lines.put(None)

        threading.Thread(target=pump, daemon=True).start()
        try:
            # After subscribing, so an event between the two is not lost.
            self._reconcile_quietly()
            last, dirty = time.monotonic(), False
            while True:
                now = time.monotonic()
                wait = RECONCILE_EVERY - (now - last)
                if dirty:
                    wait = min(wait, DEBOUNCE - (now - last))
                try:
                    line = lines.get(timeout=max(wait, 0.0))
                except queue.Empty:
                    line = ""
                if line is None:
                    return
                dirty = dirty or bool(line.strip())
                now = time.monotonic()
                if (dirty and now - last >= DEBOUNCE) or now - last >= RECONCILE_EVERY:
                    self._reconcile_quietly()
                    last, dirty = time.monotonic(), False
        finally:
            stream.terminate()
            try:
                stream.wait(HERDR_TIMEOUT)
            except subprocess.TimeoutExpired:
                stream.kill()
                stream.wait()


def _show(kraft: str, item_id: str) -> dict | None:
    """The whole item, or None (after saying why) when Kraft cannot be asked."""
    try:
        return json.loads(_call([kraft, "view", "show", item_id, "--json"], KRAFT_TIMEOUT))
    except (CommandFailed, OSError, ValueError) as exc:  # OSError: no such command
        print(exc, file=sys.stderr, flush=True)
        return None


def _follow(kraft: str, item_id: str, session_id: str) -> tuple[int, str]:
    """Show one session's log until it ends: the log goes straight to the pane,
    and stderr is passed on as it comes and kept so the caller can read it."""
    proc = subprocess.Popen(
        [kraft, "view", "logs", item_id, "--session", session_id, "-f"],
        stderr=subprocess.PIPE, text=True,
    )  # fmt: skip
    kept = []
    for line in proc.stderr:
        kept.append(line)
        sys.stderr.write(line)
        sys.stderr.flush()
    return proc.wait(), "".join(kept)


def item_tab(kraft: str, item_id: str, *, poll: float = 5.0, max_rounds: int | None = None) -> None:
    """One item's tab: its newest session's log, then the next one's, for ever.

    It never returns on its own. If this process ended, the pane would fall back
    to a shell and Herdr would drop the agent it was told about, so an item with
    no session yet, a finished one and a stopped one all wait here instead.
    `max_rounds` is for tests only.
    """
    followed = announced = None
    rounds = 0
    while max_rounds is None or rounds < max_rounds:
        rounds += 1
        item = _show(kraft, item_id)
        if item is None:
            time.sleep(poll)
            continue
        sessions = item.get("worker_sessions") or []
        newest = sessions[-1]["id"] if sessions else None
        if newest and newest != followed:
            code, err = _follow(kraft, item_id, newest)
            if code == 0:
                followed = newest
            else:
                # Not a session yet, or Kraft went away mid-stream: ask again.
                time.sleep(poll)
            continue
        status = item.get("display_status") or item.get("status") or ""
        if status in FINISHED or item.get("status") in ("completed", "abandoned"):
            if announced != status:
                print(f"finished: {status}", flush=True)
                announced = status
        else:
            if newest is None and announced != "waiting":
                print("waiting for a worker session to start...", flush=True)
                announced = "waiting"
            elif newest is not None:
                announced = None
        time.sleep(poll)


def item_main(args: list[str]) -> int:
    item_id = args[0] if args else os.environ.get("KRAFT_ITEM", "")
    if not item_id:
        print("kraft_herdr item: no work item (set KRAFT_ITEM)", file=sys.stderr)
        return 2
    # Herdr's own restart of this tab passes the command: it has no config folder then.
    kraft = args[1] if len(args) > 1 else load_config(_dir("HERDR_PLUGIN_CONFIG_DIR"))["kraft"]
    # Herdr starts a restored tab in the folder this process was last in, and an
    # uninstall deletes the plugin's own.
    os.chdir(Path.home())
    try:
        item_tab(kraft, item_id)
    except KeyboardInterrupt:
        return 130
    return 0


def start(herdr: Herdr, *, state_dir: Path | None = None) -> int:
    """The startup hook, and the action that starts the bridge without restarting
    Herdr. Herdr runs the hook once, and again after a live handoff,
    and does not supervise it: so it only makes sure a bridge is running, and
    leaves the loop to that pane. The bridge's lock says whether one is, not the
    tab's name: after a restart of its server Herdr brings the tab back as a
    plain shell, so a free lock means a new tab opens and the old one goes. The
    new one opens first, so a close that fails never leaves no bridge.

    It opens in the workspace an earlier `start` made, while one of the plugin's
    tabs is still in it, else in a new one. Never in one found by its name: Herdr
    names a workspace after its folder, so a person's own can be called Kraft."""
    state_dir = state_dir or _dir("HERDR_PLUGIN_STATE_DIR")
    lock = acquire_lock(state_dir)
    if lock is None:
        return 0  # a bridge holds it
    lock.close()
    panes = herdr.panes()
    store = Bridge(herdr, "kraft", state_dir)
    data = store._load()
    records = data["items"].values()
    labels = {BRIDGE_LABEL, *(r.get("label") for r in records)} - {None}
    terminals = {r.get("terminal") for r in records} - {None}
    ours = [p for p in panes if p.get("label") in labels or p.get("terminal_id") in terminals]
    workspace, starter = data.get("workspace"), None
    if not any(p.get("workspace_id") == workspace for p in ours):
        workspace, starter = herdr.make_workspace(WORKSPACE)
        data["workspace"] = workspace
        store._save(data)  # before the bridge opens: from then on the file is the bridge's
    try:
        bridge = herdr.open_bridge_tab(workspace)
        herdr.rename_pane(bridge, BRIDGE_LABEL)
        herdr.rename_tab(bridge, BRIDGE_LABEL)
    finally:
        if starter:  # with no bridge beside it, this closes the workspace too
            _close(herdr, starter)
    for pane in panes:
        if pane.get("label") == BRIDGE_LABEL:
            _close(herdr, pane["pane_id"])
    return 0


def _close(herdr: Herdr, pane: str) -> None:
    try:
        herdr.close(pane)
    except CommandFailed as exc:  # gone already, most likely
        log(f"closing {pane}: {exc}")


def _focused_pane(context: dict) -> str:
    """Where the person was when they ran the action. The context names it
    `focused_pane_id`; HERDR_PANE_ID is the same fact from the environment."""
    return str(context.get("focused_pane_id") or os.environ.get("HERDR_PANE_ID") or "")


def takeover(herdr: Herdr, context: dict, *, state_dir: Path | None = None) -> int:
    """Open `kraft item takeover` for the item whose tab has focus, in a pane
    beside it. The tab itself keeps following the log."""
    pane = _focused_pane(context)
    bridge = Bridge(herdr, "kraft", state_dir or _dir("HERDR_PLUGIN_STATE_DIR"))
    records = bridge._load()["items"]
    # Found as the bridge does: a record can be older than the pane that has its id now.
    panes = [p for p in herdr.panes() if p["pane_id"] == pane]
    item_id = next((i for i in records if bridge._find(i, panes, records)), None)
    if item_id is None:
        message = "The focused pane is not a Kraft item tab."
        herdr.notify("Kraft", message)  # stderr ends in Herdr's plugin log, unseen
        print(f"Kraft: {message}", file=sys.stderr)
        return 1
    config = load_config(_dir("HERDR_PLUGIN_CONFIG_DIR"))
    command = " ".join(shlex.quote(part) for part in (config["kraft"], "item", "takeover", item_id))
    herdr.run_in(herdr.split(pane), command)
    return 0


def resume_command(item_id: str, kraft: str) -> list[str]:
    """What Herdr runs to bring an item tab back after a restart of its server.
    Herdr refuses one that starts with a path, so it is the manifest's plain
    `python3`, and the script goes by its full path. The `kraft` option goes with
    it, because Herdr runs this without the plugin's environment."""
    return ["python3", str(Path(__file__).resolve()), "item", item_id, kraft]


def load_config(config_dir: Path) -> dict:
    """`config.json` over the defaults. A missing or broken file is the defaults:
    the bridge has no one to ask."""
    try:
        data = json.loads((config_dir / "config.json").read_text())
    except (OSError, ValueError):
        return dict(DEFAULT_CONFIG)
    return {
        **DEFAULT_CONFIG,
        **{k: v for k, v in data.items() if k in DEFAULT_CONFIG and v is not None},
    }


def _dir(name: str) -> Path:
    return Path(os.environ.get(name) or ".")


def bridge_main() -> int:
    state_dir = _dir("HERDR_PLUGIN_STATE_DIR")
    lock = acquire_lock(state_dir)
    if lock is None:
        log("another bridge is running; exiting")
        return 0
    config = load_config(_dir("HERDR_PLUGIN_CONFIG_DIR"))
    Bridge(Herdr(), config["kraft"], state_dir, notify=bool(config["notify"])).run()
    return 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    entry = {
        "start": lambda: start(Herdr()),
        "bridge": bridge_main,
        "item": lambda: item_main(args[1:]),
        "takeover": lambda: takeover(Herdr(), _context()),
    }.get(args[0] if args else "")
    if entry is None:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        return entry()
    except CommandFailed as exc:
        print(f"kraft_herdr: {exc}", file=sys.stderr)
        return 1


def _context() -> dict:
    try:
        return json.loads(os.environ.get("HERDR_PLUGIN_CONTEXT_JSON") or "{}")
    except ValueError:
        return {}


if __name__ == "__main__":
    raise SystemExit(main())
