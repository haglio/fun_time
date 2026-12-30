from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

from .error_window import leave_a_fun_time_error_up
from .session_handoff import drop_transition_screen, release_the_headset


def went_wrong_message(log_file: Path) -> str:
    return f"Fun Time closed because something in it went wrong.\n\nIts log says what:\n{log_file}"


class WatchingLauncher:
    def __init__(self, tell_it: Callable[[], bool]) -> None:
        self._tell_it = tell_it
        self._still_watches = True

    def stop_watching(self) -> None:
        if self._tell_it():
            self._still_watches = False

    def or_fun_time_says_why(self, run: Callable[[], int], *, state_dir: Path, log_file: Path,
                             log: logging.Logger) -> int:
        try:
            return run()
        except Exception:
            if self._still_watches:
                raise
            log.exception("Fun Time closed because something in it went wrong")
            drop_transition_screen(state_dir)
            release_the_headset(state_dir)
            leave_a_fun_time_error_up(went_wrong_message(log_file))
            return 1
