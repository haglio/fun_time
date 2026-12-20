from __future__ import annotations

import threading

from fun_time_vr.thread_cpu import cpu_ms_by_thread


def test_a_busy_thread_is_counted_under_its_name():
    done = threading.Event()

    def spin() -> None:
        while not done.is_set():
            sum(range(1000))

    busy = threading.Thread(target=spin, name="made-up-busy-thread", daemon=True)
    busy.start()
    before = cpu_ms_by_thread()
    while cpu_ms_by_thread().get("made-up-busy-thread", 0.0) - before["made-up-busy-thread"] <= 0:
        pass
    done.set()
    busy.join()

    assert cpu_ms_by_thread()["the rest of the program"] >= 0.0
