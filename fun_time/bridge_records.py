from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING

from app_support import state_files
from funestra.osr2_turns import ScriptedStatus
from funestra.osr2_visualizer import DriveHud, read_drive

from .config import FunestraChannel, RegenConfig, SatelliteChannel
from .event_log import MESSAGE, SOURCE_SYSTEM
from .fun_time_funestras import FunTimeFunestra
from .funestra_status import (
    GenauStatus,
    MainFunestraStatus,
    published_genau_status,
    read_genau_status,
    read_main_funestra_status,
)
from .gallery import the_gallery_in
from .hosted_contract import NOT_TOLD_WHEN, WhenSaid
from .loopback_server import LOOPBACK_PORT
from .main_list import MainList
from .main_list_builds import BUILDS_HERE, MainListBuilds
from .satellite_control import SatelliteStatus, read_satellite_status

if TYPE_CHECKING:
    from .command_value import Command
    from .funestra_news import FunestraNews
    from .gallery import GalleryKeptOffTheLoop
    from .nav_map_thumbnails import NavMapLibrary
    from .shared_state import BridgeState


@dataclass
class BridgeConfig:
    portrait: SatelliteChannel
    landscape: SatelliteChannel
    state_dir: Path
    main_sources: str
    broker_mode_file: Path
    main_funestra: FunestraChannel
    genau: FunestraChannel
    origenerator: FunestraChannel
    audio_paused_file: Path
    audio_volume_file: Path
    dashboard_state_file: Path
    loopback_port: int = LOOPBACK_PORT
    vr_main_funestra: bool = False
    vr_library_dirs: str = ""
    genau_vr_flicks: str = ""
    python_exe: str = ""
    broker_cmd_file: Path | None = None
    broker_tray_launcher: Path | None = None
    origenerator_when_said: WhenSaid = NOT_TOLD_WHEN
    origenerator_lock_phrases: frozenset[str] = frozenset()
    broker_state_dir: Path | None = None
    regen_media_root: Path | None = None
    regen_metadata_root: Path | None = None
    librarys_origenerator: Path | None = None
    regen_generate_video_url: str = RegenConfig.generate_video_url
    regen_generate_image_url: str = RegenConfig.generate_image_url
    main_list_builds: MainListBuilds = BUILDS_HERE
    kept_gallery: GalleryKeptOffTheLoop | None = None
    news: FunestraNews | None = None
    nav_map_library: NavMapLibrary | None = None

    def satellite(self, funestra: FunTimeFunestra) -> SatelliteChannel:
        return (self.portrait if FunTimeFunestra(funestra) is FunTimeFunestra.PORTRAIT
                else self.landscape)

    @property
    def satellites(self) -> dict[FunTimeFunestra, SatelliteChannel]:
        return {funestra: self.satellite(funestra) for funestra in FunTimeFunestra.SATELLITES}

    @property
    def funestras(self) -> dict[FunTimeFunestra, FunestraChannel]:
        return {FunTimeFunestra.MAIN: self.main_funestra, **self.satellites}

    @property
    def main_list(self) -> MainList:
        return MainList(sources=self.main_sources, state_dir=self.state_dir,
                        vr_dirs=self.vr_library_dirs, metadata_root=self.regen_metadata_root,
                        origenerator=self.librarys_origenerator)

    def is_favorite(self, item: str) -> bool:
        kept = self.kept_gallery or the_gallery_in(self.librarys_origenerator)
        return kept.is_favorite(item)

    def favorite_asked_for(self, item: str, favorite: bool) -> None:
        if self.kept_gallery is not None:
            self.kept_gallery.asked_for(item, favorite)

    @property
    def broker_state(self) -> Path:
        return self.broker_state_dir or self.state_dir

    @property
    def genau_drive_file(self) -> Path:
        return self.state_dir / state_files.GENAU_DRIVE

    def genau_status(self) -> GenauStatus:
        if self.news is not None:
            return self.news.status()
        return read_genau_status(self.genau.status_file)

    def published_genau_status(self) -> GenauStatus | None:
        if self.news is not None:
            return self.news.published_status()
        return published_genau_status(self.genau.status_file)

    def genau_drive(self) -> DriveHud | None:
        if self.news is not None:
            return self.news.drive()
        return read_drive(self.genau_drive_file)

    def main_funestra_status(self, *, as_its_file_says_now: bool = False) -> MainFunestraStatus:
        if self.news is not None and not as_its_file_says_now:
            return self.news.main_funestra_status()
        return read_main_funestra_status(self.main_funestra.status_file)

    def satellite_status(self, funestra: FunTimeFunestra, *,
                         as_its_file_says_now: bool = False) -> SatelliteStatus:
        if self.news is not None and not as_its_file_says_now:
            return self.news.satellite_status(funestra)
        return read_satellite_status(self.satellite(funestra).status_file)

    def scripted_status(self, funestra: FunTimeFunestra, *,
                        as_its_file_says_now: bool = False) -> ScriptedStatus:
        if funestra is FunTimeFunestra.MAIN:
            return self.main_funestra_status(as_its_file_says_now=as_its_file_says_now)
        return self.satellite_status(funestra, as_its_file_says_now=as_its_file_says_now)

    @property
    def regen(self) -> RegenConfig:
        return RegenConfig(
            generate_video_url=self.regen_generate_video_url,
            generate_image_url=self.regen_generate_image_url,
            media_root=self.regen_media_root,
            metadata_root=self.regen_metadata_root,
        )


class Op(StrEnum):
    MESSAGE = "message"
    SHOW_WINDOW = "show_window"
    HIDE_WINDOW = "hide_window"
    ACTIVATE_WINDOW = "activate_window"
    MINIMIZE_WINDOW = "minimize_window"
    RESTORE_PARKED = "restore_parked"
    RESTACK_CORE = "restack_core"
    SEAT_CORE = "seat_core"
    DISABLE_ALL_TOPMOST = "disable_all_topmost"
    RESTORE_ALL_TOPMOST = "restore_all_topmost"
    SUSPEND_HOTKEYS = "suspend_hotkeys"
    UNSUSPEND_HOTKEYS = "unsuspend_hotkeys"
    SAVE_CLIP = "save_clip"
    IGNORED = "ignored"
    FOLLOW_THE_LOCK = "follow_the_lock"


@dataclass(frozen=True)
class WindowOp:
    op: str
    key: str = ""
    source: str = SOURCE_SYSTEM
    level: int = MESSAGE


Result = "tuple[BridgeState, list[WindowOp]]"
Handler = Callable[["BridgeState", "BridgeConfig", str], Result]
SatelliteHandler = Callable[[FunTimeFunestra, "BridgeState", "BridgeConfig", str], Result]
Route = Callable[["Command", "BridgeState", "BridgeConfig", str], Result]


IN_KINO_MODE = "in Kino mode"


IN_GENAU_MODE = "in Genau mode"



OUTSIDE_VR = "outside VR"


ON_THE_MAIN_FUNESTRA = "on the Main Funestra"


def ignored(state: BridgeState, why: str) -> tuple[BridgeState, list[WindowOp]]:
    return state, [WindowOp(op=Op.IGNORED, key=why)]

