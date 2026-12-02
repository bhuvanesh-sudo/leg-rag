"""One-line progress output for long evaluation runs."""

from __future__ import annotations

import sys
import time
from collections.abc import Callable
from typing import TextIO


class Progress:
    def __init__(
        self,
        total: int,
        label: str,
        stream: TextIO | None = None,
        every: int = 1,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.total, self.label, self.every = total, label, max(1, every)
        self.stream = stream if stream is not None else sys.stderr
        self.clock = clock
        self.start = clock()
        self.done = 0

    def step(self, note: str = "") -> None:
        self.done += 1
        if self.done % self.every and self.done != self.total:
            return
        elapsed = self.clock() - self.start
        text = f"[{self.done}/{self.total}] {self.label}"
        if note:
            text += f" {note}"
        text += f" · {elapsed:.0f}s elapsed"
        if self.done > 1:
            eta = elapsed / self.done * (self.total - self.done)
            text += f", ~{eta:.0f}s left"
        print(text, file=self.stream, flush=True)
