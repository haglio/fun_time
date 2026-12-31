from __future__ import annotations

import logging
import os
from pathlib import Path

from app_support.file_channel import publish_whole

logger = logging.getLogger(__name__)

READER_HOLD_BUDGET_S = 1.0
_RETRY_SPACING_S = 0.005

FileStamp = tuple[int, int, int]


def file_stamp(path: Path) -> FileStamp | None:
    try:
        written = os.stat(path)
    except OSError:
        return None
    return written.st_mtime_ns, written.st_size, written.st_ino


def replace_despite_readers(path: Path, content: str | bytes) -> bool:
    return publish_whole(path, content,
                         attempts=round(READER_HOLD_BUDGET_S / _RETRY_SPACING_S),
                         delay_s=_RETRY_SPACING_S)


def outlast_a_crash(path: Path) -> None:
    try:
        with open(path, "r+b") as written:
            os.fsync(written.fileno())
    except OSError:
        logger.warning("%s may not survive a crash of the computer", path, exc_info=True)


def replace_to_outlast_a_crash(path: Path, content: str | bytes) -> bool:
    if not replace_despite_readers(path, content):
        return False
    outlast_a_crash(path)
    return True
