from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from typing import NamedTuple

from app_support.win32 import process_started
from app_support.win32_loader import load_dll

from fun_time.win32_process import list_child_pids
from tests.integration.run_clock import Budget

A_STARVED_CHILDS_START_S = 120.0

_kernel32 = load_dll("kernel32", use_last_error=True)
_kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
_kernel32.OpenProcess.restype = wt.HANDLE
_kernel32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
_kernel32.WaitForSingleObject.restype = wt.DWORD
_kernel32.CloseHandle.argtypes = [wt.HANDLE]
_kernel32.CloseHandle.restype = wt.BOOL
_kernel32.GetProcessTimes.argtypes = [wt.HANDLE, *[ctypes.POINTER(wt.FILETIME)] * 4]
_kernel32.GetProcessTimes.restype = wt.BOOL

_SYNCHRONIZE = 0x00100000
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_WAIT_TIMEOUT = 0x00000102

THE_INTERPRETER_NOT_A_VENVS_LAUNCHER = sys._base_executable
_THE_VENV_AN_INTERPRETER_RUNS_IN = "__PYVENV_LAUNCHER__"
_STARTS_COVERAGE = frozenset({"COVERAGE_PROCESS_START", "COVERAGE_PROCESS_CONFIG"})


class StartedProcess(NamedTuple):
    pid: int
    started_at: int | None

    @classmethod
    def of(cls, pid: int) -> StartedProcess:
        return cls(pid, process_started(pid))


@contextmanager
def an_interpreter_running(code: str, *args: str) -> Iterator[subprocess.Popen]:
    child = subprocess.Popen([THE_INTERPRETER_NOT_A_VENVS_LAUNCHER, "-c", code, *args])
    try:
        yield child
    finally:
        child.kill()
        child.wait()


def a_child_of_this_venv(code: str, **popen) -> subprocess.Popen:
    environment = {name: value for name, value in os.environ.items() if name not in _STARTS_COVERAGE}
    if sys.executable != THE_INTERPRETER_NOT_A_VENVS_LAUNCHER:
        environment[_THE_VENV_AN_INTERPRETER_RUNS_IN] = sys.executable
    return subprocess.Popen([THE_INTERPRETER_NOT_A_VENVS_LAUNCHER, "-c", code], env=environment, **popen)


def an_interpreter_asleep(*args: str) -> AbstractContextManager[subprocess.Popen]:
    return an_interpreter_running("import time; time.sleep(60)", *args)


def pid_written_to(path: Path, *, by: subprocess.Popen | None = None) -> int:
    return int(text_written_to(path, by=by))


def text_written_to(path: Path, *, by: subprocess.Popen | None = None) -> str:
    budget = Budget(A_STARVED_CHILDS_START_S)
    while not (path.exists() and path.read_text()):
        if by is not None and by.poll() is not None:
            raise ChildProcessError(f"{path} was never written: its writer exited {by.returncode}")
        if budget.expired():
            raise TimeoutError(f"nothing was written to {path} within {A_STARVED_CHILDS_START_S:g}s")
        time.sleep(0.05)
    return path.read_text()


def with_what_it_started(pid: int) -> list[StartedProcess]:
    budget = Budget(5.0)
    while not list_child_pids(pid) and not budget.expired():
        time.sleep(0.1)
    parent = StartedProcess.of(pid)
    children = [StartedProcess.of(each) for each in list_child_pids(pid)]
    return [parent, *(child for child in children if _born_after(child, parent))]


def _born_after(child: StartedProcess, parent: StartedProcess) -> bool:
    return None in (child.started_at, parent.started_at) or child.started_at >= parent.started_at


def running(process: StartedProcess) -> bool:
    handle = _kernel32.OpenProcess(_SYNCHRONIZE | _PROCESS_QUERY_LIMITED_INFORMATION, False, process.pid)
    if not handle:
        return False
    try:
        return (_creation_time_of(handle) == process.started_at
                and _kernel32.WaitForSingleObject(handle, 0) == _WAIT_TIMEOUT)
    finally:
        _kernel32.CloseHandle(handle)


def _creation_time_of(handle: int) -> int | None:
    creation, unread = wt.FILETIME(), wt.FILETIME()
    if not _kernel32.GetProcessTimes(handle, ctypes.byref(creation), *[ctypes.byref(unread)] * 3):
        return None
    return (creation.dwHighDateTime << 32) | creation.dwLowDateTime


def all_gone_within(processes: list[StartedProcess], seconds: float) -> bool:
    budget = Budget(seconds)
    while any(map(running, processes)):
        if budget.expired():
            return False
        time.sleep(0.1)
    return True
