from __future__ import annotations

from collections.abc import Callable

from shared_ui import both_monitors

from fun_time.error_window import show_fun_time_warning
from fun_time.monitors import enumerate_monitors, of_each_geometry


def refused_over_a_missing_monitor(*, log: Callable[[str], None],
                                   before_saying: Callable[[], None] = lambda: None) -> bool:
    def warn(message: str) -> None:
        before_saying()
        show_fun_time_warning(message)

    return both_monitors.refused_over_a_missing_monitor(
        "Fun Time", of_each_geometry(enumerate_monitors()), log=log, warn=warn)
