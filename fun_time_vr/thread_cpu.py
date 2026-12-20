from __future__ import annotations

import threading
import time

from app_support.win32 import busy_seconds_of_thread

_MS_PER_SECOND = 1000


def cpu_ms_by_thread() -> dict[str, float]:
    by_thread = {thread.name: seconds * _MS_PER_SECOND for thread in threading.enumerate()
                 if thread.native_id is not None
                 and (seconds := busy_seconds_of_thread(thread.native_id)) is not None}
    by_thread["the rest of the program"] = max(
        0.0, time.process_time() * _MS_PER_SECOND - sum(by_thread.values()))
    return by_thread
