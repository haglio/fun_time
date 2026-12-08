from __future__ import annotations

import threading
from collections.abc import Callable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from app_support.bell import PublishedFile
from funestra.osr2_visualizer import DriveHud, read_drive

from .fun_time_funestras import FunTimeFunestra
from .funestra_handover import published_hud
from .funestra_status import (
    GenauStatus,
    MainFunestraStatus,
    published_genau_status,
    read_main_funestra_status,
)
from .satellite_control import SatelliteStatus, read_satellite_status

if TYPE_CHECKING:
    from funestra.satellite_hud import HudModel

    from .bridge_records import BridgeConfig


def _without_the_moment(status: Any) -> Any:
    if status is None:
        return None
    if isinstance(status, GenauStatus):
        return replace(status, moment=None)
    return replace(status, position_ms=0, read_at=0.0)


class _Hearing:
    def __init__(self, on_read: Callable[[], None]) -> None:
        self._news = threading.Event()
        self._on_read = on_read
        self._files: list[PublishedFile] = []

    def hear(self, path: Path, read: Callable[[Path], Any], *,
             shown: Callable[[Any], Any] = lambda value: value) -> PublishedFile:
        built: list[PublishedFile] = []
        last_shown: list[Any] = [None]

        def heard() -> None:
            if built:
                now_shown = shown(built[0].latest)
                if now_shown != last_shown[0]:
                    last_shown[0] = now_shown
                    self._news.set()
            self._on_read()

        published = PublishedFile(path, read, on_news=heard)
        built.append(published)
        last_shown[0] = shown(published.latest)
        self._files.append(published)
        return published

    def heard(self) -> bool:
        news = self._news.is_set()
        self._news.clear()
        return news

    def close(self) -> None:
        for published in self._files:
            published.close()


class FunestraNews:
    def __init__(self, *, genau_status_file: Path, genau_drive_file: Path,
                 main_funestra_status_file: Path,
                 satellite_status_files: Mapping[FunTimeFunestra, Path],
                 hosted_hud_files: Mapping[FunTimeFunestra, Path | None],
                 on_read: Callable[[], None] = lambda: None) -> None:
        self._hearing = _Hearing(on_read)
        hear = self._hearing.hear
        self._genau = hear(genau_status_file, published_genau_status, shown=_without_the_moment)
        self._drive = hear(genau_drive_file, read_drive)
        self._main = hear(main_funestra_status_file, read_main_funestra_status,
                          shown=_without_the_moment)
        self._satellites = {funestra: hear(path, read_satellite_status, shown=_without_the_moment)
                            for funestra, path in satellite_status_files.items()}
        self._hosted = {funestra: hear(path, published_hud)
                        for funestra, path in hosted_hud_files.items() if path is not None}

    @classmethod
    def of(cls, config: BridgeConfig, *,
           on_read: Callable[[], None] = lambda: None) -> FunestraNews:
        return cls(
            on_read=on_read,
            genau_status_file=config.genau.status_file,
            genau_drive_file=config.genau_drive_file,
            main_funestra_status_file=config.main_funestra.status_file,
            satellite_status_files={funestra: config.satellite(funestra).status_file
                                    for funestra in FunTimeFunestra.SATELLITES},
            hosted_hud_files={funestra: config.satellite(funestra).origenerator_hud_file
                              for funestra in FunTimeFunestra.SATELLITES})

    def published_status(self) -> GenauStatus | None:
        return self._genau.latest

    def status(self) -> GenauStatus:
        return self._genau.latest or GenauStatus()

    def drive(self) -> DriveHud | None:
        return self._drive.latest

    def main_funestra_status(self) -> MainFunestraStatus:
        return self._main.latest

    def satellite_status(self, funestra: FunTimeFunestra) -> SatelliteStatus:
        return self._satellites[funestra].latest

    def hosted_hud(self, funestra: FunTimeFunestra) -> HudModel | None:
        hosted = self._hosted.get(funestra)
        return None if hosted is None else hosted.latest

    def heard(self) -> bool:
        return self._hearing.heard()

    def close(self) -> None:
        self._hearing.close()
