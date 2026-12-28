from __future__ import annotations

import ctypes
import ctypes.wintypes
import os
from collections.abc import Iterable

from shared_ui.both_monitors import by_geometry
from shared_ui.geometry import LANDSCAPE, PORTRAIT

from .dashboard_layout import Rect
from .win32 import Win32Rect

MonitorRect = Rect
MonitorInfo = MonitorRect


FAKE_MONITORS_ENV = "FUN_TIME_FAKE_MONITORS"


def enumerate_monitors() -> list[MonitorInfo]:
    fake = os.environ.get(FAKE_MONITORS_ENV, "").strip()
    if fake:
        return [
            MonitorInfo(x=int(x), y=int(y), width=int(w), height=int(h))
            for x, y, w, h in (part.split(",") for part in fake.split(";") if part)
        ]
    monitors: list[MonitorInfo] = []

    class MONITORINFOEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", ctypes.wintypes.DWORD),
            ("rcMonitor", Win32Rect),
            ("rcWork", Win32Rect),
            ("dwFlags", ctypes.wintypes.DWORD),
            ("szDevice", ctypes.wintypes.WCHAR * 32),
        ]

    MONITORENUMPROC = ctypes.WINFUNCTYPE(
        ctypes.wintypes.BOOL,
        ctypes.wintypes.HMONITOR,
        ctypes.wintypes.HDC,
        ctypes.POINTER(Win32Rect),
        ctypes.wintypes.LPARAM,
    )

    def callback(hmonitor, _hdc, _lprect, _lparam):  # type: ignore[no-untyped-def]
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(MONITORINFOEXW)
        ctypes.windll.user32.GetMonitorInfoW(hmonitor, ctypes.byref(info))
        rc = info.rcWork
        monitors.append(MonitorInfo(
            x=rc.left,
            y=rc.top,
            width=rc.right - rc.left,
            height=rc.lower - rc.top,
        ))
        return True

    ctypes.windll.user32.EnumDisplayMonitors(
        None, None, MONITORENUMPROC(callback), 0,
    )
    return monitors


def of_each_geometry(monitors: Iterable[MonitorInfo]) -> dict[str, MonitorInfo]:
    return by_geometry(monitors, size_of=lambda monitor: (monitor.width, monitor.height))


def primary_and_secondary(monitors: Iterable[MonitorInfo]) -> tuple[MonitorRect, MonitorRect]:
    here = of_each_geometry(monitors)
    try:
        return here[LANDSCAPE], here[PORTRAIT]
    except KeyError as missing:
        raise ValueError(f"The {missing.args[0]} monitor is missing") from None
