from __future__ import annotations

import contextlib
import os
import shutil
import stat
import threading
import uuid
from collections.abc import Iterator
from pathlib import Path

from tests.logging_state import logging_given_back
from tests.thread_state import TIME_TO_END_S, still_running


def scratch_root_of(everyones: Path, environ) -> Path:
    return everyones / environ.get("PYTEST_XDIST_WORKER", "")


@contextlib.contextmanager
def scratch_dir(root: Path) -> Iterator[Path]:
    root.mkdir(parents=True, exist_ok=True)
    path = (root / f"case_{uuid.uuid4().hex}").resolve()
    path.mkdir()
    before = set(threading.enumerate())
    try:
        with logging_given_back():
            yield path
    finally:
        _remove_once_its_threads_let_go(path, before)


def _remove_once_its_threads_let_go(path: Path, before: set[threading.Thread]) -> None:
    try:
        remove_scratch(path)
    except PermissionError:
        still_running([thread for thread in threading.enumerate() if thread not in before], within_s=TIME_TO_END_S)
        remove_scratch(path)


def remove_scratch(path: Path) -> None:
    shutil.rmtree(path, onexc=_clear_the_read_only_bit_and_try_again)


def _clear_the_read_only_bit_and_try_again(function, name, refusal) -> None:
    if function not in (os.unlink, os.rmdir) or not _no_link_elsewhere_shares_its_read_only_bit(name):
        raise refusal
    os.chmod(name, stat.S_IWRITE)
    function(name)


def _no_link_elsewhere_shares_its_read_only_bit(name) -> bool:
    entry = os.lstat(name)
    return not stat.S_ISLNK(entry.st_mode) and entry.st_nlink == 1
