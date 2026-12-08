from __future__ import annotations

import threading
from collections.abc import Callable

from app_support.bell import Bell


def wait_out_the_tick(*, bell: Bell, stop: threading.Event, clock: Callable[[], float],
                      answer: Callable[[], None], tick_s: float) -> None:
    deadline = clock() + tick_s
    while not stop.is_set():
        left = deadline - clock()
        if left <= 0 or not bell.wait(left):
            return
        answer()
