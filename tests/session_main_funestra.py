from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import replace
from itertools import groupby
from pathlib import Path

import numpy as np
from funestra.funestra import Channels, Funestra
from funestra.funestra_setup import FunestraSetup
from funestra.genau import Genau, GenauOutputs
from funestra.genau_engine import EngineSeams, GenauChannels
from funestra.genau_settings import GenauSettings
from funestra.main_hud import OSR2_DRIVING
from funestra.modes import MainMode
from funestra.off_the_loop import AtOnce
from funestra.playlist import PlaylistItem, write_playlist
from funestra.satellite_hud import HudModel, hud_text, parse_hud
from funestra.testing import (
    FakeEngine,
    FakeNotifier,
    FakeSink,
    every_thread_now_but_the_ones_that_run_for_good,
)

from fun_time.command_dispatch import dispatch_command
from fun_time.funestra_settings import (
    reports_published_in,
    with_what_the_funestras_report,
)
from fun_time.hud_feed import HudFeed
from fun_time.hud_transport import HudPublisher
from fun_time.shared_state import BridgeState
from fun_time.who_drives_the_osr2 import arbiter_for, follow
from main_funestra.clip_nav import ClipNav
from main_funestra.kino import Kino, KinoLibrary
from main_funestra.library_flicks import LibraryFlicks
from main_funestra.mode_memory import ModeMemory, RememberedMode
from tests.bridge_configs import made_up_bridge_config

VIEWPORT = (1280, 720)
A_FLICKS_SECONDS = 10
AN_IMAGES_SECONDS = 4


class _SaysNothing:
    def say(self, _message: str, *, level) -> None:
        pass


class SessionsMainFunestra:
    def __init__(self, tmp_path: Path, *, main_list: list[Path], osr2_control: str = OSR2_DRIVING,
                 cannot_decode: Collection[Path] = ()) -> None:
        self.now = 100.0
        self._cannot_decode = cannot_decode
        state_dir = tmp_path / "state"
        state_dir.mkdir()
        made_up = made_up_bridge_config(state_dir)
        self.config = replace(made_up, main_funestra=replace(
            made_up.main_funestra, notice_file=state_dir / "main_player_notice.txt"))
        self.state = BridgeState(osr2_control=osr2_control)
        self._osr2 = arbiter_for(self.config, device_on=lambda: True)
        self.engine = FakeEngine(duration_ms=60_000.0)
        self.shown: list[tuple[MainMode, Path]] = []
        items = [PlaylistItem(video) for video in main_list]
        main = self.config.main_funestra
        self.funestra = Funestra(self.engine, FunestraSetup(
            channels=Channels(command=main.cmd_file, paused=main.paused_file,
                              status=main.status_file),
            playlist=items, locked=True, clock=self._clock,
            users={MainMode.KINO: self._kino(tmp_path, items), MainMode.GENAU: self._genau(tmp_path)}))
        self._hud_file = state_dir / "main_hud.txt"
        self._hud = HudFeed(config=self.config, publisher=HudPublisher({"main_funestra": self._hud_file}))
        self.pass_by()

    def close(self) -> None:
        self.funestra.close()

    def _clock(self) -> float:
        return self.now

    def _kino(self, tmp_path: Path, main_list: list[PlaylistItem]) -> Callable:
        return lambda playback: Kino(
            playback, messages=_SaysNothing(), memory=ModeMemory(tmp_path / "mode.txt"),
            remembered=RememberedMode(), library=KinoLibrary(
                source=None, clip_nav=ClipNav.of({}), resolve_playlist=lambda: list(main_list)))

    def _genau(self, tmp_path: Path) -> Callable:
        flicks = tmp_path / "flicks"
        flicks.mkdir()
        (flicks / "flick of another column.mp4").write_bytes(b"made up")
        genau = self.config.genau
        return lambda _playback: Genau(
            LibraryFlicks((flicks,)), settings=GenauSettings(shuffle_on_load=False),
            channels=GenauChannels(command=genau.cmd_file, paused=genau.paused_file,
                                   status=genau.status_file, drive=self.config.genau_drive_file),
            outputs=GenauOutputs(notifier=FakeNotifier(), tcode_sink=FakeSink(),
                                 messages=_SaysNothing()),
            seams=EngineSeams(
                decode=self._decode,
                frame_rate=lambda _flick: 30.0, clock=self._clock,
                start_thread=every_thread_now_but_the_ones_that_run_for_good, off_the_loop=AtOnce))

    def _decode(self, flick: Path, _shown_part=None) -> list[np.ndarray]:
        if flick in self._cannot_decode:
            raise RuntimeError(f"made up: {flick.name} cannot be decoded")
        return [np.zeros((8, 16, 3), dtype=np.uint8)] * 4

    @property
    def up(self) -> tuple[MainMode, Path]:
        return self.shown[-1]

    def seen(self) -> list[Path]:
        return [path for path, _more in groupby(path for _who, path in self.shown)]

    def _up_now(self) -> tuple[MainMode, Path]:
        if self.funestra.showing == MainMode.GENAU:
            return MainMode.GENAU, self.funestra.runs_here.front.own_frame().flick
        return MainMode.KINO, self.engine.on_screen

    def pass_by(self, seconds: float = 0.2) -> None:
        for _ in range(round(seconds / 0.05)):
            self.now += 0.05
            self.funestra.tick(viewport=VIEWPORT)
            if self.shown[-1:] != [self._up_now()]:
                self.shown.append(self._up_now())
        self.state = with_what_the_funestras_report(self.state, reports_published_in(
            self.config.state_dir, main_status_file=self.config.main_funestra.status_file,
            satellite_status_files={}))
        follow(self._osr2, self.state)

    def kinos_item_ends(self) -> None:
        self.engine.run_out()
        self.pass_by()

    def say(self, *commands: str) -> None:
        for command in commands:
            self.state, _ops = dispatch_command(command, self.state, self.config)
        self.pass_by()

    def show_the_map_around(self, around: HudModel, column: list[PlaylistItem]) -> str:
        hud, listed = (self.config.state_dir / f"origenerators {what}.txt" for what in ("map", "column"))
        hud.write_text(hud_text(around), encoding="utf-8")
        write_playlist(listed, column)
        return f"main_nav_map|{hud}|{listed}|{AN_IMAGES_SECONDS}"

    def told_origenerator(self) -> list[str]:
        told = self.config.origenerator.cmd_file
        return told.read_text(encoding="utf-8").splitlines() if told.exists() else []

    def hud(self) -> HudModel:
        self._hud.publish(self.state)
        return parse_hud(self._hud_file.read_text(encoding="utf-8"))
