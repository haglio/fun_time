from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from app_support.bell import NewsListener
from app_support.folder_listings import FolderListings
from funestra.video_groups import normalize_path_key

logger = logging.getLogger(__name__)

LOOKS_APART_S = 2.0


class Listening(Protocol):
    def close(self) -> None: ...


class LooksWhenTold:
    def __init__(self, look: Callable[[], None], listen: Callable[[Callable[[], None]], Listening], *,
                 apart_s: float = LOOKS_APART_S) -> None:
        self._look, self._listen, self._apart_s = look, listen, apart_s
        self._stopping = threading.Event()
        self._news: NewsListener | None = None
        self._listening: Listening | None = None

    def start(self, name: str) -> None:
        if not self._stopping.is_set():
            self._news = NewsListener(self._hear, name=name)
            self._news.ring()

    def tell(self) -> None:
        if self._news is not None:
            self._news.ring()

    def stop(self) -> None:
        self._stopping.set()
        self.tell()

    def _hear(self) -> None:
        try:
            if self._listening is None:
                self._listening = self._listen(self.tell)
            if not self._stopping.is_set():
                self._look()
        except Exception:
            self.tell()
            raise
        finally:
            if self._stopping.wait(self._apart_s):
                self._news.close()
                if self._listening is not None:
                    self._listening.close()


class Lineup(Protocol):
    name: str

    def in_latest(self) -> bool: ...

    def plays_its_own_list(self) -> bool: ...

    def lets_through(self, paths: list[str]) -> list[str]: ...

    def put_up_next(self, path: str) -> None: ...


class Arrivals:
    def __init__(self, list_library: Callable[[], list[str]]) -> None:
        self._list_library = list_library
        self._lock = threading.Lock()
        self._seen: set[str] | None = None
        self._waiting: list[str] = []

    def look(self) -> None:
        listed = {normalize_path_key(path): path for path in self._list_library()}
        if not listed:
            return
        with self._lock:
            if self._seen is None:
                self._seen = set()
            else:
                new = [path for key, path in listed.items() if key not in self._seen]
                still_there = [path for path in self._waiting if normalize_path_key(path) in listed]
                self._waiting = still_there + sorted(new, key=FolderListings().modified)
            self._seen |= set(listed)

    def forget(self) -> None:
        with self._lock:
            self._seen, self._waiting = None, []

    def waiting(self) -> list[str]:
        with self._lock:
            return list(self._waiting)

    def take(self, paths: list[str]) -> None:
        taken = {normalize_path_key(path) for path in paths}
        with self._lock:
            self._waiting = [path for path in self._waiting
                             if normalize_path_key(path) not in taken]

    def hand_to(self, lineup: Lineup) -> None:
        waiting = self.waiting()
        if not waiting:
            return
        if not lineup.in_latest():
            self.take(waiting)
        elif lineup.plays_its_own_list():
            for path in lineup.lets_through(waiting):
                logger.info("Up next on %s, as it arrived: %s", lineup.name, Path(path).name)
                lineup.put_up_next(path)
            self.take(waiting)
