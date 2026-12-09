from __future__ import annotations

import threading
from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from app_support.bell import PublishedFile
from app_support.broker_state import BrokerState, BrokerStateFile
from app_support.state_files import BROKER_STATE
from funestra.osr2_visualizer import DriveHud, read_drive

from .fun_time_funestras import FunTimeFunestra
from .funestra_handover import published_hud
from .funestra_settings import HEADSET_LAYOUT_FILENAME, FunestraReports, headset_layout_at
from .funestra_status import (
    GenauStatus,
    MainFunestraStatus,
    OrigeneratorSays,
    origenerator_says,
    published_genau_status,
    published_main_funestra_status,
)
from .rung import Rung, taken
from .satellite_control import SatelliteStatus, published_satellite_status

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
        self._ears = [threading.Event()]
        self._on_read = on_read
        self._files: list[PublishedFile | Rung | BrokerStateFile] = []

    def hear(self, path: Path, read: Callable[[Path], Any], *,
             shown: Callable[[Any], Any] = lambda value: value) -> PublishedFile:
        built: list[PublishedFile] = []
        last_shown: list[Any] = [None]

        def heard() -> None:
            if built:
                now_shown = shown(built[0].latest)
                if now_shown != last_shown[0]:
                    last_shown[0] = now_shown
                    for ear in self._ears:
                        ear.set()
            self._on_read()

        published = PublishedFile(path, read, on_news=heard)
        built.append(published)
        last_shown[0] = shown(published.latest)
        self._files.append(published)
        return published

    def hear_the_broker(self, path: Path) -> BrokerStateFile:
        said = BrokerStateFile(path, on_news=self._news)
        self._files.append(said)
        return said

    def _news(self) -> None:
        for ear in self._ears:
            ear.set()
        self._on_read()

    def rings(self, path: Path) -> Rung:
        rung = Rung(path, self._on_read)
        self._files.append(rung)
        return rung

    def ear(self) -> threading.Event:
        ear = threading.Event()
        ear.set()
        self._ears.append(ear)
        return ear

    def heard(self) -> bool:
        return taken(self._ears[0])

    def close(self) -> None:
        for published in self._files:
            published.close()


class FunestraNews:
    def __init__(self, *, genau_status_file: Path, genau_drive_file: Path,
                 main_funestra_status_file: Path,
                 satellite_status_files: Mapping[FunTimeFunestra, Path],
                 hosted_hud_files: Mapping[FunTimeFunestra, Path | None],
                 notice_files: Iterable[Path] = (),
                 headset_layout_file: Path | None = None,
                 origenerator_status_file: Path | None = None,
                 broker_state_file: Path | None = None,
                 on_read: Callable[[], None] = lambda: None) -> None:
        self._hearing = _Hearing(on_read)
        hear = self._hearing.hear
        self._genau = hear(genau_status_file, published_genau_status, shown=_without_the_moment)
        self._drive = hear(genau_drive_file, read_drive)
        self._main = hear(main_funestra_status_file, published_main_funestra_status,
                          shown=_without_the_moment)
        self._satellites = {funestra: hear(path, published_satellite_status,
                                           shown=_without_the_moment)
                            for funestra, path in satellite_status_files.items()}
        self._hosted = {funestra: hear(path, published_hud)
                        for funestra, path in hosted_hud_files.items() if path is not None}
        self._layout = (None if headset_layout_file is None
                        else hear(headset_layout_file, headset_layout_at))
        self._origenerator = (None if origenerator_status_file is None
                              else hear(origenerator_status_file, origenerator_says,
                                        shown=lambda _said: None))
        self._broker = (None if broker_state_file is None
                        else self._hearing.hear_the_broker(broker_state_file))
        self._reports = self._hearing.ear()
        self._notices = {Path(path): self._hearing.rings(Path(path)) for path in notice_files}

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
                              for funestra in FunTimeFunestra.SATELLITES},
            headset_layout_file=config.state_dir / HEADSET_LAYOUT_FILENAME,
            origenerator_status_file=config.origenerator.status_file,
            broker_state_file=config.broker_state / BROKER_STATE,
            notice_files=[path for channel in config.funestras.values()
                          for path in channel.notice_files])

    def published_status(self) -> GenauStatus | None:
        return self._genau.latest

    def status(self) -> GenauStatus:
        return self._genau.latest or GenauStatus()

    def drive(self) -> DriveHud | None:
        return self._drive.latest

    def main_funestra_status(self) -> MainFunestraStatus:
        return self._main.latest or MainFunestraStatus()

    def satellite_status(self, funestra: FunTimeFunestra) -> SatelliteStatus:
        return self._satellites[funestra].latest or SatelliteStatus()

    def reports(self) -> FunestraReports:
        return FunestraReports(
            main=self._main.latest,
            satellites={funestra: heard.latest for funestra, heard in self._satellites.items()},
            genau_drive=self._drive.latest, genau=self._genau.latest,
            headset_layout=None if self._layout is None else self._layout.latest)

    def reports_heard(self) -> bool:
        return taken(self._reports)

    def hosted_hud(self, funestra: FunTimeFunestra) -> HudModel | None:
        hosted = self._hosted.get(funestra)
        return None if hosted is None else hosted.latest

    def origenerator_says(self) -> OrigeneratorSays:
        return OrigeneratorSays() if self._origenerator is None else self._origenerator.latest

    def broker(self) -> BrokerState | None:
        return None if self._broker is None else self._broker.latest

    def notice_rang(self, path: Path) -> bool:
        return self._notices[Path(path)].taken()

    def heard(self) -> bool:
        return self._hearing.heard()

    def close(self) -> None:
        self._hearing.close()
