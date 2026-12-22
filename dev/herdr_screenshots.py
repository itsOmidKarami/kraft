#!/usr/bin/env python
"""Take the docs pictures of Kraft in Herdr (`just herdr-screenshots`).

Runs the real `herdr` with this checkout's plugin on a pseudo-terminal, against
the dev instance (start `just api`, then `just dev-seed --rich`), and draws the
screen it leaves as an SVG, which the frontend's Playwright turns into a PNG
(frontend/e2e/docs-shots/svg-to-png.mjs).

  herdr-workspace.png  the Kraft workspace: tabs, one item's log, the sidebar
  herdr-takeover.png   a takeover's pane beside its item's log

Herdr gets a home of its own in a temporary folder, so a person's sessions,
config and plugins are neither read nor touched. The plugin's `kraft` is a
wrapper that leaves only TITLES on the board, so the few states the guide names
fit in one picture. The takeover's agent is a stand-in that prints SESSION.

  KRAFT_HOME=.dev KRAFT_PORT=8766 python dev/herdr_screenshots.py [--out DIR]
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import pty
import select
import shutil
import struct
import subprocess
import sys
import tempfile
import termios
import time
from html import escape
from pathlib import Path

import pyte

ROOT = Path(__file__).resolve().parents[1]
COLS, ROWS = 132, 32
#: What the pictures show, by title in `dev-seed --rich`: a state each.
RUNNING, FAILED = "Map the plugin loader", "Port the settings page to the new form library"
TITLES = [
    RUNNING,
    "Design the notification preferences screen",
    FAILED,
    "Try the new queue backend behind a flag",
    "Re-encrypt stored tokens with the new key",
]
SESSION = "The agent's own session opens here."

CONFIG = """
onboarding = false
[terminal]
default_shell = "/bin/sh"
shell_mode = "non_login"
[ui]
sidebar_width = 34
[ui.sidebar.agents]
rows = [["state_icon", "workspace", "tab"], ["agent", "state_text"]]
[[keys.command]]
key = "prefix+t"
type = "plugin_action"
command = "kraft.takeover"
"""

#: Every other command goes straight through; the board keeps TITLES only.
KRAFT = """#!{python}
import json, os, subprocess, sys
real = [{python!r}, "-m", "kraft", *sys.argv[1:]]
if sys.argv[1:3] != ["view", "list"]:
    os.execv(real[0], real)
done = subprocess.run(real, capture_output=True, text=True)
sys.stderr.write(done.stderr)
if done.returncode:
    sys.exit(done.returncode)
titles, rows = {titles!r}, {{}}
for row in json.loads(done.stdout):
    rows[row["title"]] = row  # a title seeded twice: the newest
print(json.dumps([rows[t] for t in titles if t in rows]))
"""

CELL_W, CELL_H, PAD, FONT = 8.4, 18, 14, 14
FG, BG = "#cdd6f4", "#11111b"
#: pyte names the 16 colours; these are Herdr's default theme's (Catppuccin Mocha).
NAMED = {
    "black": "#45475a", "red": "#f38ba8", "green": "#a6e3a1", "brown": "#f9e2af",
    "blue": "#89b4fa", "magenta": "#f5c2e7", "cyan": "#94e2d5", "white": "#bac2de",
}  # fmt: skip


def colour(name: str, default: str) -> str:
    if name == "default":
        return default
    name = name.removeprefix("bright")
    return NAMED.get(name) or f"#{name}"


def svg(screen: pyte.Screen) -> str:
    """The screen as an SVG: runs of cells that look alike, each held to its width."""
    width, height = COLS * CELL_W + 2 * PAD, ROWS * CELL_H + 2 * PAD
    shapes, texts = [], []
    for y in range(ROWS):
        x = 0
        while x < COLS:
            first, start = screen.buffer[y][x], x
            look = (first.fg, first.bg, first.bold, first.reverse)
            run = ""
            while x < COLS:
                cell = screen.buffer[y][x]
                if (cell.fg, cell.bg, cell.bold, cell.reverse) != look:
                    break
                run += cell.data
                x += 1
            fg, bg = colour(first.fg, FG), colour(first.bg, BG)
            if first.reverse:
                fg, bg = bg, fg
            left, top, wide = PAD + start * CELL_W, PAD + y * CELL_H, (x - start) * CELL_W
            if bg != BG:
                shapes.append(
                    f'<rect x="{left:.1f}" y="{top}" width="{wide + 0.3:.1f}" '
                    f'height="{CELL_H}" fill="{bg}"/>'
                )
            if run.strip():
                weight = ' font-weight="700"' if first.bold else ""
                texts.append(
                    f'<text x="{left:.1f}" y="{top + 13.5}" fill="{fg}"{weight} '
                    f'textLength="{wide:.1f}">{escape(run)}</text>'
                )
    font = "https://cdnjs.cloudflare.com/ajax/libs/firacode/6.2.0/woff2/FiraCode-"
    faces = "".join(
        f'@font-face{{font-family:"Fira Code";font-weight:{w};src:url("{font}{n}.woff2")}}'
        for w, n in ((400, "Regular"), (700, "Bold"))
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:.0f} {height}">'
        f'<style>{faces}text{{font:{FONT}px "Fira Code",monospace;white-space:pre}}</style>'
        f'<rect width="100%" height="100%" rx="8" fill="{BG}"/>{"".join(shapes + texts)}</svg>'
    )


class Screen(pyte.Screen):
    """pyte passes `private` to a method that doesn't take it, on a query Herdr sends."""

    def report_device_status(self, mode: int, **_: bool) -> None:
        super().report_device_status(mode)


class Terminal:
    """A program on a pseudo-terminal, and the screen it has drawn."""

    def __init__(self, argv: list[str], env: dict[str, str], cwd: Path) -> None:
        self.screen = Screen(COLS, ROWS)
        self.stream = pyte.ByteStream(self.screen)
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLS, 0, 0))
            os.chdir(cwd)
            os.execvpe(argv[0], argv, env)

    def read(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            if select.select([self.fd], [], [], left)[0]:
                self.stream.feed(os.read(self.fd, 65536))

    def wait(self, *texts: str, seconds: float = 30) -> None:
        """Until the screen shows every text, then until it has settled."""
        end = time.monotonic() + seconds
        while not all(t in "\n".join(self.screen.display) for t in texts):
            if time.monotonic() > end:
                shown = "\n".join(self.screen.display)
                raise SystemExit(f"Herdr never showed {texts}; its screen:\n{shown}")
            self.read(0.2)
        self.read(1.5)

    def keys(self, data: bytes) -> None:
        os.write(self.fd, data)


def executable(path: Path, text: str) -> None:
    path.write_text(text)
    path.chmod(0o755)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, default=ROOT / ".github/assets")
    out = ap.parse_args().out.resolve()
    # Unset, `kraft` would read the person's own ~/.kraft and :8765, and the takeover
    # below would take over one of their items.
    if not (os.environ.get("KRAFT_HOME") and os.environ.get("KRAFT_PORT")):
        raise SystemExit(
            "KRAFT_HOME and KRAFT_PORT must name the dev instance: run `just herdr-screenshots`"
        )
    herdr = shutil.which("herdr")
    if herdr is None:
        raise SystemExit("no `herdr` on the PATH: https://herdr.dev/")

    with tempfile.TemporaryDirectory(prefix="kh-") as tmp:  # short: a socket's path has a limit
        home = Path(tmp)
        (home / "bin").mkdir()
        executable(home / "bin/kraft", KRAFT.format(python=sys.executable, titles=TITLES))
        executable(home / "bin/claude", f"#!/bin/sh\necho; echo {SESSION!r:s}; exec sleep 600\n")
        (home / ".config/herdr").mkdir(parents=True)
        (home / ".config/herdr/config.toml").write_text(CONFIG)
        (home / "shop").mkdir()  # the person's own workspace, named after its folder
        env = {
            "HOME": tmp,
            "PATH": f"{home / 'bin'}:{Path(herdr).parent}:/usr/bin:/bin",
            "TERM": "xterm-256color",
            "COLORTERM": "truecolor",
            "LANG": "en_US.UTF-8",
            "PS1": "$ ",
            "KRAFT_HOME": str(Path(os.environ["KRAFT_HOME"]).resolve()),
            "KRAFT_PORT": os.environ["KRAFT_PORT"],
        }

        def run(*args: str) -> dict:
            done = subprocess.run([herdr, *args], env=env, capture_output=True, text=True)
            if done.returncode:
                raise SystemExit(f"herdr {' '.join(args)}: {done.stderr or done.stdout}")
            return json.loads(done.stdout)["result"] if done.stdout.startswith("{") else {}

        def open_tab(title: str) -> None:
            tabs = {t["label"]: t["tab_id"] for t in run("tab", "list")["tabs"]}
            found = [tab for label, tab in tabs.items() if label.partition(" ")[2] == title]
            if not found:
                raise SystemExit(f"no tab for {title!r}: seed with `just dev-seed --rich`")
            run("tab", "focus", found[0])

        def shoot(name: str) -> None:
            picture = home / f"{name}.svg"
            picture.write_text(svg(terminal.screen))
            subprocess.run(
                ["node", "e2e/docs-shots/svg-to-png.mjs", str(picture), str(out / f"{name}.png")],
                cwd=ROOT / "frontend",
                check=True,
            )
            print(f"wrote {out / name}.png")

        # A copy: Herdr shows the branch of the folder a workspace's first tab runs in.
        run("plugin", "link", str(shutil.copytree(ROOT / "plugins/herdr", home / "plugin")))
        terminal = Terminal([herdr], env, home / "shop")
        try:
            terminal.wait("spec_approval", "after another item")
            open_tab(RUNNING)
            terminal.wait("Explore codebase")
            shoot("herdr-workspace")
            open_tab(FAILED)
            terminal.wait("asked to fail")
            terminal.keys(b"\x02t")
            terminal.wait(SESSION, "taken over since")
            shoot("herdr-takeover")
        finally:
            subprocess.run([herdr, "server", "stop"], env=env, capture_output=True)


if __name__ == "__main__":
    main()
