from __future__ import annotations

import ctypes
import ctypes.wintypes
import os
from collections.abc import Iterable

from shared_ui.geometry import GEOMETRIES, LANDSCAPE, PORTRAIT, geometry_of_size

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


def _first_monitor_of_each_geometry(monitors: Iterable[MonitorInfo]) -> dict[str, MonitorInfo]:
    by_geometry: dict[str, MonitorInfo] = {}
    for monitor in monitors:
        by_geometry.setdefault(geometry_of_size(monitor.width, monitor.height), monitor)
    return by_geometry


def missing_monitor(monitors: Iterable[MonitorInfo]) -> str | None:
    here = _first_monitor_of_each_geometry(monitors)
    return next((geometry for geometry in GEOMETRIES if geometry not in here), None)


def primary_and_secondary(monitors: Iterable[MonitorInfo]) -> tuple[MonitorRect, MonitorRect]:
    here = _first_monitor_of_each_geometry(monitors)
    try:
        return here[LANDSCAPE], here[PORTRAIT]
    except KeyError as missing:
        raise ValueError(f"The {missing.args[0]} monitor is missing") from None
