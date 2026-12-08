from __future__ import annotations

import time
from collections.abc import Callable, Iterable
from pathlib import Path

from app_support.pcloud.places import where_pcloud_drive_shows_pcloud

from .overlay_progress import WAITING_FOR_PCLOUD, ProgressReporter

PCLOUD_DRIVE = where_pcloud_drive_shows_pcloud()[0]
ASK_THE_DRIVE_EVERY_S = 1.0


def wait_for_pcloud(
    folders: Iterable[Path],
    progress: ProgressReporter,
    *,
    log: Callable[..., None],
    drive: Path = PCLOUD_DRIVE,
    sleep: Callable[[float], None] = time.sleep,
) -> bool:
    if all(folder.is_dir() for folder in folders) or drive.is_dir():
        return True
    progress.announce(WAITING_FOR_PCLOUD.key)
    log("Waiting for pCloud: %s does not answer", drive)
    while not drive.is_dir():
        if progress.cancelled:
            return False
        sleep(ASK_THE_DRIVE_EVERY_S)
    log("pCloud answered at %s", drive)
    return True
