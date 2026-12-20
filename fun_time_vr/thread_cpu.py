from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes

from app_support.win32_loader import load_dll

_THREAD_QUERY_LIMITED_INFORMATION = 0x0800
_HUNDRED_NANOSECONDS_PER_MS = 10_000
_kernel32 = load_dll("kernel32")
_kernel32.OpenThread.restype = wintypes.HANDLE
_kernel32.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_kernel32.GetThreadTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
_kernel32.GetProcessTimes.argtypes = _kernel32.GetThreadTimes.argtypes
_kernel32.GetCurrentProcess.restype = wintypes.HANDLE
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]


def cpu_ms_by_thread() -> dict[str, float]:
    by_thread = {thread.name: ms for thread in threading.enumerate()
                 if thread.native_id is not None
                 and (ms := _thread_cpu_ms(thread.native_id)) is not None}
    process = _cpu_ms(_kernel32.GetProcessTimes, _kernel32.GetCurrentProcess())
    by_thread["the rest of the program"] = max(0.0, process - sum(by_thread.values()))
    return by_thread


def _thread_cpu_ms(native_id: int) -> float | None:
    handle = _kernel32.OpenThread(_THREAD_QUERY_LIMITED_INFORMATION, False, native_id)
    if not handle:
        return None
    try:
        return _cpu_ms(_kernel32.GetThreadTimes, handle)
    finally:
        _kernel32.CloseHandle(handle)


def _cpu_ms(read_times, handle) -> float:
    created, ended, kernel, user = (wintypes.FILETIME() for _ in range(4))
    read_times(handle, *(ctypes.byref(time) for time in (created, ended, kernel, user)))
    return sum((time.dwHighDateTime << 32) + time.dwLowDateTime
               for time in (kernel, user)) / _HUNDRED_NANOSECONDS_PER_MS
