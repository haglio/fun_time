from __future__ import annotations

import contextlib
import logging
import threading
from collections import deque
from collections.abc import Callable
from pathlib import Path

from app_support.threading_utils import start_daemon_thread
from funestra.first_frames import first_frame_thumbnail
from funestra.satellite_hud import MAP_THUMB_H

logger = logging.getLogger(__name__)

MOST_PICTURES_KEPT = 2000
_NOT_MADE = ""


class NavMapPictures:
    def __init__(self, folder: Path, *, make: Callable[..., Path | None] = first_frame_thumbnail,
                 start: Callable[..., object] = start_daemon_thread) -> None:
        self._folder = folder
        self._make = make
        self._start = start
        self._made: dict[Path, str] = {}
        self._asked: deque[Path] = deque()
        self._lock = threading.Lock()
        self._reading = False
        _keep_the_newest(folder)

    def picture_of(self, video: Path) -> str:
        made = self._made.get(video)
        if made is not None:
            return made
        self._made[video] = _NOT_MADE
        with self._lock:
            self._asked.append(video)
            starting, self._reading = not self._reading, True
        if starting:
            self._start(target=self._read_what_was_asked_for, name="nav-map-pictures")
        return _NOT_MADE

    def _read_what_was_asked_for(self) -> None:
        while True:
            with self._lock:
                if not self._asked:
                    self._reading = False
                    return
                video = self._asked.popleft()
            self._made[video] = self._picture_made_of(video)

    def _picture_made_of(self, video: Path) -> str:
        try:
            picture = self._make(video, self._folder, height=MAP_THUMB_H)
        except (OSError, ValueError):
            logger.warning("No Nav Map picture for %s", video.name, exc_info=True)
            return _NOT_MADE
        return _NOT_MADE if picture is None else str(picture)


def _keep_the_newest(folder: Path) -> None:
    try:
        pictures = sorted(folder.iterdir(), key=lambda picture: picture.stat().st_mtime)
    except OSError:
        return
    for picture in pictures[:-MOST_PICTURES_KEPT]:
        with contextlib.suppress(OSError):
            picture.unlink()
