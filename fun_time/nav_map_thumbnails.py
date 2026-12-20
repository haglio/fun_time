from __future__ import annotations

import logging
import os
import threading
from collections import deque
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from app_support import haglio_settings, library_layout, library_plays
from app_support.gallery_rows import is_video_name
from app_support.threading_utils import start_daemon_thread
from funestra.first_frames import first_frame_of, first_frame_thumbnail, middle_frame_of
from funestra.satellite_hud import MAP_THUMB_LONG_SIDE

logger = logging.getLogger(__name__)

_NOT_MADE = ""


class NavMapThumbnails:
    def __init__(self, folder: Path, *, make: Callable[..., Path | None] = first_frame_thumbnail,
                 start: Callable[..., object] = start_daemon_thread,
                 library: Callable[[], Iterable[Path]] = tuple) -> None:
        self._folder = folder
        self._make = make
        self._start = start
        self._made: dict[Path, str] = {}
        self._asked: deque[Path] = deque()
        self._library = library
        self._ahead: Iterator[Path] | None = None
        self._lock = threading.Lock()
        self._reading = True
        self._start(target=self._read_what_was_asked_for, name="nav-map-thumbnails")

    def thumbnail_of(self, video: Path) -> str:
        made = self._made.get(video)
        if made is not None:
            return made
        self._made[video] = _NOT_MADE
        with self._lock:
            self._asked.append(video)
            starting, self._reading = not self._reading, True
        if starting:
            self._start(target=self._read_what_was_asked_for, name="nav-map-thumbnails")
        return _NOT_MADE

    def _read_what_was_asked_for(self) -> None:
        while (video := self._next_to_read()) is not None:
            if not self._made.get(video):
                self._made[video] = self._thumbnail_made_of(video)

    def _next_to_read(self) -> Path | None:
        with self._lock:
            if self._asked:
                return self._asked.popleft()
        if self._ahead is None:
            self._ahead = iter(self._library())
        ahead = next(self._ahead, None)
        if ahead is not None:
            return ahead
        with self._lock:
            if self._asked:
                return self._asked.popleft()
            self._reading = False
            return None

    def _thumbnail_made_of(self, video: Path) -> str:
        try:
            thumbnail = self._make(video, self._folder, height=MAP_THUMB_LONG_SIDE)
        except (OSError, ValueError):
            logger.warning("No Nav Map thumbnail for %s", video.name, exc_info=True)
            return _NOT_MADE
        return _NOT_MADE if thumbnail is None else str(thumbnail)


def videos_under(folder: Path) -> Iterator[Path]:
    for walked, _folders, files in os.walk(folder):
        yield from (Path(walked, name) for name in files if is_video_name(name))


@dataclass(frozen=True)
class NavMapLibrary:
    thumbnails_dir: Path
    kino_folders: tuple[Path, ...] = ()
    genau_folders: tuple[Path, ...] = ()

    def thumbnails(self, *, make: Callable[..., Path | None] = first_frame_thumbnail,
                 start: Callable[..., object] = start_daemon_thread,
                 ) -> tuple[NavMapThumbnails, NavMapThumbnails]:
        return (self._thumbnails(partial(make, grab=middle_frame_of), start, self.kino_folders),
                self._thumbnails(partial(make, grab=first_frame_of), start, self.genau_folders))

    def _thumbnails(self, make, start, folders: tuple[Path, ...]) -> NavMapThumbnails:
        return NavMapThumbnails(self.thumbnails_dir, make=make, start=start,
                              library=partial(videos_under_each, folders))


def videos_under_each(folders: Iterable[Path]) -> Iterator[Path]:
    for folder in folders:
        yield from videos_under(folder)


def the_nav_map_library() -> NavMapLibrary:
    library = Path(haglio_settings.value("library_root"))
    return NavMapLibrary(
        library / "app_data" / "fun_time" / "nav_map_thumbnails",
        library_plays.folders_played(library, library_layout.VIDEOS),
        library_plays.folders_played(library, haglio_settings.value("genau_flick_words", "many")))

