from __future__ import annotations

from collections.abc import Callable

from fun_time.error_window import show_fun_time_warning
from fun_time.monitors import enumerate_monitors, missing_monitor


def refused_over_a_missing_monitor(*, log: Callable[[str], None],
                                   before_saying: Callable[[], None] = lambda: None) -> bool:
    missing = missing_monitor(enumerate_monitors())
    if missing is None:
        return False
    log(f"The {missing} monitor is missing; not starting")
    before_saying()
    show_fun_time_warning(f"The {missing} monitor is missing. Fun Time needs both monitors to open.")
    return True
