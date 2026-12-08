from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path

from app_support.bell import ListeningBell


def taken(rang: threading.Event) -> bool:
    was_set = rang.is_set()
    rang.clear()
    return was_set


class Rung:
    def __init__(self, path: Path, on_heard: Callable[[], None] = lambda: None, *,
                 rung_at_start: bool = False) -> None:
        bells: list[ListeningBell] = []

        def heard() -> None:
            bells[0].ring_here()
            on_heard()

        self._bell = ListeningBell(path, on_ring=lambda: bells and heard())
        bells.append(self._bell)
        if rung_at_start:
            self._bell.ring_here()

    def taken(self) -> bool:
        return self._bell.wait(0)

    def close(self) -> None:
        self._bell.close()
