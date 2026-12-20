from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from fun_time.funestra_status import read_genau_status
from fun_time.lock import SENT_TO_TRASH
from tests.made_up_library import (
    a_folder_genau_plays_flicks_from,
    a_made_up_library_in_the_settings,
)

from .integration_support import (
    FunTimeIntegrationSession,
    build_integration_config,
    build_integration_temp_root,
    let_seconds_pass,
    video_of_a_test_pattern,
)

pytestmark = [
    pytest.mark.skipif(sys.platform != "win32",
                       reason="Fun Time integration tests require Windows"),
    pytest.mark.skipif(os.environ.get("FUN_TIME_RUN_INTEGRATION") != "1",
                       reason="Set FUN_TIME_RUN_INTEGRATION=1 to run"),
]

GENAU_TAKES_A_VERB_WITHIN_S = 2.0
GENAUS_KEYS = ("genau_next_flick", "genau_prev_flick", "genau_trash_flick")


def _condemned(trash: Path) -> list[Path]:
    return [path for path in trash.rglob("*") if path.is_file()] if trash.is_dir() else []


def _genaus_flick(session: FunTimeIntegrationSession) -> str:
    return read_genau_status(session.config.genau.status_file).flick


def test_genaus_keys_do_nothing_with_video_on_the_main_funestra_and_mark_trash_says_so_in_genau_mode(
        monkeypatch):
    temp_root = build_integration_temp_root()
    library = a_made_up_library_in_the_settings(monkeypatch, temp_root)
    played_from = a_folder_genau_plays_flicks_from(library, made_by_a_model=False)
    for name in ("alpha one.mp4", "beta two.mp4", "gamma three.mp4"):
        video_of_a_test_pattern(played_from / name, size="640x360", seconds=2)
    session = FunTimeIntegrationSession(build_integration_config(temp_root))
    trash = session.library_trash
    try:
        session.start()
        session.wait_until(lambda: _genaus_flick(session), timeout=15,
                           description="Genau publishing the flick it opened on")
        flick_before = _genaus_flick(session)
        for command in GENAUS_KEYS:
            session.write_dashboard_command(command)
        let_seconds_pass(GENAU_TAKES_A_VERB_WITHIN_S)

        genau = read_genau_status(session.config.genau.status_file)
        assert (genau.flick, genau.locked, _condemned(trash)) == (flick_before, True, [])

        session.write_dashboard_command("genau_activate")
        session.wait_for_new_log("Switched to genau mode", timeout=12)
        session.write_dashboard_command("genau_trash_flick")

        session.wait_until(
            lambda: _condemned(trash) and any(
                n.message == SENT_TO_TRASH and n.source == "main" for n in session.messages_flashed_from_the_log()),
            timeout=15, description='the flick on screen sent to Trash, and "Sent to Trash" flashed')
        let_seconds_pass(GENAU_TAKES_A_VERB_WITHIN_S)

        assert len(_condemned(trash)) == 1
    finally:
        session.stop()
