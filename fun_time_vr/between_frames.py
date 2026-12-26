from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager

LONGEST_HELD_BY_A_FRAME_S = 0.05


class BetweenFrames:
    def __init__(self) -> None:
        self._open = threading.Event()
        self._open.set()

    @contextmanager
    def drawing(self) -> Iterator[None]:
        self._open.clear()
        try:
            yield
        finally:
            self._open.set()

    def wait_for_an_opening(self, longest_s: float = LONGEST_HELD_BY_A_FRAME_S) -> bool:
        return self._open.wait(longest_s)
