from __future__ import annotations

import ctypes
import ctypes.wintypes
from collections import deque
from collections.abc import Callable

from app_support.win32 import DesktopEventWatch, watch_the_foreground
from app_support.win32_loader import load_dll

from fun_time.text_field_clicks import (
    EVENT_OBJECT_DESTROY,
    EVENT_OBJECT_HIDE,
    EVENT_SYSTEM_CAPTUREEND,
    EVENT_SYSTEM_CAPTURESTART,
    DesktopEvents,
    Seen,
)

_user32 = load_dll("user32", use_last_error=True)

WINEVENT_OUTOFCONTEXT = 0x0000
WINEVENT_SKIPOWNPROCESS = 0x0002
GA_ROOT = 2
IDC_IBEAM = 32513
CURSOR_SHOWING = 0x00000001

_HOOKED_RANGES = (
    (EVENT_SYSTEM_CAPTURESTART, EVENT_SYSTEM_CAPTUREEND),
    (EVENT_OBJECT_DESTROY, EVENT_OBJECT_HIDE),
)

class _CursorInfo(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.wintypes.DWORD),
        ("flags", ctypes.wintypes.DWORD),
        ("hCursor", ctypes.wintypes.HANDLE),
        ("ptScreenPos", ctypes.wintypes.POINT),
    ]


_user32.GetAncestor.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.UINT]
_user32.GetAncestor.restype = ctypes.wintypes.HWND
_user32.GetWindowThreadProcessId.argtypes = [
    ctypes.wintypes.HWND, ctypes.POINTER(ctypes.wintypes.DWORD)]
_user32.GetWindowThreadProcessId.restype = ctypes.wintypes.DWORD
_user32.GetCursorInfo.argtypes = [ctypes.POINTER(_CursorInfo)]
_user32.GetCursorInfo.restype = ctypes.wintypes.BOOL
_user32.LoadCursorW.argtypes = [ctypes.wintypes.HINSTANCE, ctypes.c_void_p]
_user32.LoadCursorW.restype = ctypes.wintypes.HANDLE


def _root_of(hwnd: int) -> int:
    return _user32.GetAncestor(hwnd, GA_ROOT)


def _process_of(window: int) -> int:
    process = ctypes.wintypes.DWORD()
    _user32.GetWindowThreadProcessId(window, ctypes.byref(process))
    return process.value


def the_pointer_is_the_text_pointer() -> bool:
    info = _CursorInfo(cbSize=ctypes.sizeof(_CursorInfo))
    if not _user32.GetCursorInfo(ctypes.byref(info)):
        return False
    text_pointer = _user32.LoadCursorW(None, ctypes.c_void_p(IDC_IBEAM))
    return bool(info.flags & CURSOR_SHOWING) and info.hCursor == text_pointer


class PressAndCaretWatch:
    def __init__(self, *, text_pointer: Callable[[], bool] = the_pointer_is_the_text_pointer) -> None:
        self._events = DesktopEvents(root_of=_root_of, process_of=_process_of,
                                     text_pointer=text_pointer)
        self._watch = DesktopEventWatch(
            _HOOKED_RANGES, self._events.heard,
            flags=WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS, name="press-and-caret-watch")

    def start(self) -> None:
        self._watch.start()

    def stop(self) -> None:
        self._watch.stop()

    def take(self) -> list[Seen]:
        return self._events.take()


class ForegroundPicks:
    def __init__(self) -> None:
        self._picked: deque[int] = deque()
        self._watch = watch_the_foreground(self._picked.append)

    def start(self) -> None:
        self._watch.start()

    def stop(self) -> None:
        self._watch.stop()

    def take_all(self) -> list[int]:
        picked = []
        while self._picked:
            picked.append(self._picked.popleft())
        return picked

    def now_in_front(self) -> int:
        return int(_user32.GetForegroundWindow() or 0)
