from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from app_support.bell import PublishedFile
from funestra.osr2_visualizer import DriveHud, read_drive

from .funestra_status import GenauStatus, published_genau_status


def _what_the_hud_shows(status: GenauStatus | None) -> GenauStatus | None:
    return None if status is None else replace(status, moment=None)


class GenauNews:
    def __init__(self, status_file: Path, drive_file: Path, *,
                 on_read: Callable[[], None] = lambda: None) -> None:
        self._news = threading.Event()
        self._on_read = on_read
        self._shown: GenauStatus | None = None
        self._status = PublishedFile(status_file, published_genau_status,
                                     on_news=self._status_read)
        self._shown = _what_the_hud_shows(self._status.latest)
        self._drive = PublishedFile(drive_file, read_drive, on_news=self._drive_read)

    def _status_read(self) -> None:
        shown = _what_the_hud_shows(self._status.latest)
        if shown != self._shown:
            self._shown = shown
            self._news.set()
        self._on_read()

    def _drive_read(self) -> None:
        self._news.set()
        self._on_read()

    def published_status(self) -> GenauStatus | None:
        return self._status.latest

    def status(self) -> GenauStatus:
        return self._status.latest or GenauStatus()

    def drive(self) -> DriveHud | None:
        return self._drive.latest

    def heard(self) -> bool:
        news = self._news.is_set()
        self._news.clear()
        return news

    def close(self) -> None:
        self._status.close()
        self._drive.close()
