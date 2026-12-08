from __future__ import annotations

import ctypes
from collections.abc import Callable
from ctypes import wintypes
from typing import TYPE_CHECKING

from app_support.one_copy import OneCopy
from app_support.win32 import mutex_name
from app_support.win32_loader import load_dll

from fun_time import preview_marker
from fun_time.error_window import WORK_ON_THIS
from fun_time.project_paths import PROJECT_ICON

if TYPE_CHECKING:
    from shared_ui.startup_watch import StartupWatch

MUTEX_ORCHESTRATOR = "Global\\FunTime.Orchestrator"
ANOTHER_COPY_IS_RUNNING = "Another copy of Fun Time is already running."


def the_one_sessions_mutex(config) -> str:
    return mutex_name(MUTEX_ORCHESTRATOR, config.instance_id)


_WAIT_TIMEOUT = 0x00000102
_OWNED_AT_CREATION = False


def _kernel32():
    dll = load_dll("kernel32", use_last_error=True)
    dll.CreateMutexW.restype = ctypes.c_void_p
    dll.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    dll.WaitForSingleObject.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    dll.ReleaseMutex.argtypes = [ctypes.c_void_p]
    dll.CloseHandle.argtypes = [ctypes.c_void_p]
    return dll


def the_copy(name: str) -> OneCopy:
    return OneCopy(name, claim=_claim_the_mutex)


def claim_the_session(name: str) -> int | None:
    return the_copy(name).claim()


def _claim_the_mutex(name: str) -> int | None:
    dll = _kernel32()
    handle = dll.CreateMutexW(None, _OWNED_AT_CREATION, name)
    if not handle:
        return None
    owned_by_a_live_session = dll.WaitForSingleObject(ctypes.c_void_p(handle), 0) == _WAIT_TIMEOUT
    if owned_by_a_live_session:
        dll.CloseHandle(ctypes.c_void_p(handle))
        return None
    return handle


def let_the_session_go(handle: int | None) -> None:
    if not handle:
        return
    dll = _kernel32()
    dll.ReleaseMutex(ctypes.c_void_p(handle))
    dll.CloseHandle(ctypes.c_void_p(handle))


def claim_the_session_or_end_the_other(name: str, said: str, *, log: Callable[[str], None],
                                       before_asking: Callable[[], None],
                                       claim: Callable[[str], int | None] | None = None,
                                       ask: Callable[[str, str], int | None] | None = None) -> int | None:
    claimed = (claim or claim_the_session)(name)
    if claimed is not None:
        return claimed
    log("Another copy of Fun Time is already running")
    before_asking()
    claimed = (ask or end_the_other_copy_if_asked)(name, said)
    log("Left the other copy of Fun Time running; exiting" if claimed is None
        else "Ended the other copy of Fun Time; starting in its place")
    return claimed


def end_the_other_copy_if_asked(name: str, text: str) -> int | None:
    from shared_ui.second_copy import end_the_other_while_asked  # noqa: PLC0415

    shown = preview_marker.shown_as()
    return end_the_other_while_asked(the_copy(name), title=preview_marker.app_title(shown), message=text,
                                     icon=preview_marker.icon_file(PROJECT_ICON, shown))


def watch_the_startup(log: Callable[[str], None]) -> StartupWatch:
    from shared_ui.startup_watch import StartupWatch  # noqa: PLC0415

    return StartupWatch("Fun Time", log=log, icon=preview_marker.icon_file(PROJECT_ICON, preview_marker.shown_as()),
                        work_on_this=WORK_ON_THIS)
