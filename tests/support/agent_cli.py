"""A `subprocess.run` stand-in for the agent CLIs `kraft admin init` drives."""

from __future__ import annotations

from collections.abc import Callable
from types import SimpleNamespace


class Recorder:
    """Records every argv and answers from `answers`, keyed by an argv prefix
    (the longest match wins), else `default`. Each answer is `(returncode,
    stdout, stderr)`. `on_call(argv)` runs first, so a test can stand in for a
    CLI writing its own config."""

    def __init__(
        self,
        answers: dict[tuple[str, ...], tuple[int, str, str]] | None = None,
        default: tuple[int, str, str] = (0, "", ""),
        on_call: Callable[[list[str]], None] | None = None,
    ):
        self.calls: list[list[str]] = []
        self.answers = answers or {}
        self.default = default
        self.on_call = on_call

    def __call__(self, argv, **kwargs):
        argv = list(argv)
        self.calls.append(argv)
        if self.on_call:
            self.on_call(argv)
        matches = [k for k in self.answers if tuple(argv[: len(k)]) == k]
        code, out, err = self.answers[max(matches, key=len)] if matches else self.default
        return SimpleNamespace(returncode=code, stdout=out, stderr=err)
