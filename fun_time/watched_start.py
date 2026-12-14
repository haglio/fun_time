from __future__ import annotations

import logging
import sys
import threading
import time
import traceback
from collections.abc import Callable
from concurrent.futures import Future
from concurrent.futures import wait as wait_for_futures

from .overlay_progress import ProgressReporter, StartupCancelled, StartupStopped

STALLED_AFTER_S = 180.0
ESC_IS_LEFT_TO_THE_START_S = 3.0
_POLL_S = 0.1

logger = logging.getLogger(__name__)


class StartupStalled(StartupStopped):
    def __init__(self, said: str) -> None:
        super().__init__(f"the start never got past {said!r}")
        self.why = f"Fun Time stopped starting up: “{said}” never finished."


def in_the_background[T](work: Callable[[], T], *, thread_name: str) -> Future[T]:
    return _started(work, thread_name)[0]


def _started[T](work: Callable[[], T], thread_name: str) -> tuple[Future[T], threading.Thread]:
    done: Future[T] = Future()

    def do_it() -> None:
        try:
            done.set_result(work())
        except Exception as error:
            done.set_exception(error)

    thread = threading.Thread(target=do_it, daemon=True, name=thread_name)
    thread.start()
    return done, thread


def _where_it_is(thread: threading.Thread) -> str:
    frame = sys._current_frames().get(thread.ident)
    return "".join(traceback.format_stack(frame)) if frame else "(the thread had ended)\n"


def _wait_a_moment(work: Future) -> None:
    wait_for_futures([work], timeout=_POLL_S)


def watched[T](start: Callable[[], T], progress: ProgressReporter, *,
               clock: Callable[[], float] = time.monotonic,
               wait: Callable[[Future], None] = _wait_a_moment) -> T:
    said, said_at, esc_at = progress.saying, clock(), None
    work, thread = _started(start, "startup")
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
                logger.error("The start gave up on %r while its thread was here:\n%s",
                             said, _where_it_is(thread))
                progress.give_up()
                raise StartupStalled(said)
    return work.result()
