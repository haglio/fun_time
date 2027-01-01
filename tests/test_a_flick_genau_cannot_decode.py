from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from funestra.modes import MainMode
from funestra.zoom_to_fit import ZOOMS_NOTHING

from fun_time.bridge_records import BridgeConfig
from fun_time.event_log import EventLogHandler, is_announcement, read_events
from fun_time.funestra_messages import FunestraMessages
from fun_time.mode_switches import PLAY_IN_GENAU
from fun_time_vr import funestras as headset
from main_funestra import app as desktop
from tests.session_main_funestra import SessionsMainFunestra

FLICK, VIDEO = Path("C:/made/up/flick one.mp4"), Path("C:/made/up/video one.mp4")


def _the_desktop_starts_its_main_funestra(config: BridgeConfig) -> None:
    genau = config.genau
    desktop._users(SimpleNamespace(
        genau_command_file=genau.cmd_file, genau_paused_file=genau.paused_file,
        genau_status_file=genau.status_file, drive=config.genau_drive_file,
        notice=config.main_funestra.notice_file), kino=None, zoom=ZOOMS_NOTHING)


def _the_headset_starts_its_main_funestra(config: BridgeConfig) -> None:
    commands = SimpleNamespace(state_dir=str(config.state_dir),
                               main_funestra_notice_file=str(config.main_funestra.notice_file))
    headset._users(SimpleNamespace(commands=commands), SimpleNamespace(plays_genau=True),
                   threading.Event(), kino=None, zoom=ZOOMS_NOTHING)


@pytest.fixture
def main(tmp_path) -> Iterator[SessionsMainFunestra]:
    session = SessionsMainFunestra(tmp_path, main_list=[VIDEO], cannot_decode=[FLICK])
    yield session
    session.close()


@pytest.fixture
def event_log(tmp_path) -> Iterator[Path]:
    handler = EventLogHandler(tmp_path / "event_log.jsonl")
    logger = logging.getLogger("fun_time")
    logger.addHandler(handler)
    yield handler.path
    logger.removeHandler(handler)


@pytest.mark.parametrize("starts", [
    _the_desktop_starts_its_main_funestra, _the_headset_starts_its_main_funestra],
    ids=["desktop", "headset"])
def test_opening_it_leaves_kino_playing_and_warns_once_on_the_dashboards_log_and_flash(
        main, event_log, starts: Callable[[BridgeConfig], None]):
    starts(main.config)
    messages = FunestraMessages(main.config)
    every_notice_rang = SimpleNamespace(notice_rang=lambda _path: True)

    main.say(f"{PLAY_IN_GENAU}|{FLICK}")
    for _ in range(2):
        messages.flash_new(every_notice_rang)
        main.pass_by()

    assert main.up == (MainMode.KINO, VIDEO)
    [warning] = read_events(event_log)[0]
    assert (warning.level, warning.source, is_announcement(warning)) == (logging.WARNING, "main", True)
    assert "Genau could not decode flick one.mp4" in warning.message
