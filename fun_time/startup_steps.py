from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from app_support.processes import seconds_since_this_process_started

STEP_LINE = "Startup step: %s took %.1fs"


def log_the_start_up_to_here(logger: logging.Logger, *,
                             since_started: Callable[[], float] = seconds_since_this_process_started) -> None:
    logger.info(STEP_LINE, "starting Python and loading Fun Time's code", since_started())


@contextmanager
def timed_step(logger: logging.Logger, step: str, *,
               clock: Callable[[], float] = time.monotonic) -> Iterator[None]:
    began = clock()
    try:
        yield
    finally:
        logger.info(STEP_LINE, step, clock() - began)
