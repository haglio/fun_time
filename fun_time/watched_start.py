from __future__ import annotations

import threading
import time
from collections.abc import Callable
from concurrent.futures import Future
from concurrent.futures import wait as wait_for_futures

from .overlay_progress import ProgressReporter, StartupCancelled, StartupStopped

STALLED_AFTER_S = 180.0
ESC_IS_LEFT_TO_THE_START_S = 3.0
_POLL_S = 0.1


class StartupStalled(StartupStopped):
    def __init__(self, said: str) -> None:
        super().__init__(f"the start never got past {said!r}")
        self.why = f"Fun Time stopped starting up: “{said}” never finished."


def in_the_background[T](work: Callable[[], T], *, thread_name: str) -> Future[T]:
    done: Future[T] = Future()

    def do_it() -> None:
        try:
            done.set_result(work())
        except Exception as error:
            done.set_exception(error)

    threading.Thread(target=do_it, daemon=True, name=thread_name).start()
    return done


def _wait_a_moment(work: Future) -> None:
    wait_for_futures([work], timeout=_POLL_S)


def watched[T](start: Callable[[], T], progress: ProgressReporter, *,
               clock: Callable[[], float] = time.monotonic,
               wait: Callable[[Future], None] = _wait_a_moment) -> T:
    said, said_at, esc_at = progress.saying, clock(), None
    work = in_the_background(start, thread_name="startup")
    with progress.loading_screen_kept_up():
        while not work.done():
            wait(work)
            now = clock()
            if progress.saying != said:
                said, said_at = progress.saying, now
            if esc_at is None and progress.cancelled:
                esc_at = now
            if work.done():
                break
            if esc_at is not None and now - esc_at >= ESC_IS_LEFT_TO_THE_START_S:
                progress.give_up()
                raise StartupCancelled
            if now - said_at >= STALLED_AFTER_S:
                progress.give_up()
                raise StartupStalled(said)
    return work.result()
