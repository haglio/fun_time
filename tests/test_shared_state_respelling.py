from __future__ import annotations

from pathlib import Path

import pytest
from funestra.modes import MainMode

from fun_time.session_resume import resume_shared_state
from fun_time.shared_state import (
    SHARED_STATE_FILENAME,
    BridgeState,
    migrate_shared_state,
    read_shared_state,
    write_shared_state,
)

_LAST_SESSIONS_STATE = (
    "[state]\nmain_mode = hybrid\nsatellites_mode = player\nmain_f_mode = 1\n"
    "omni_paused = 0\nmain_latest = 0\nmain_plays_vr = 1\nmain_plays_flat = 1\n"
    "genau_latest = 0\nactive_side = 3\nvolume = 40\nmuted = 1\n"
    "locked2 = 1\nportrait_filter = alpha\nportrait_f_mode = 1\nportrait_latest = 0\n"
    "portrait_loop = seed\nportrait_map_anchor = C:/v/a.mp4\nportrait_widen_video = \n"
    "portrait_nav_anchor = \nlocked3 = 0\nlandscape_filter = \nlandscape_f_mode = 0\n"
    "landscape_latest = 1\nlandscape_loop = \nlandscape_map_anchor = \n"
    "landscape_widen_video = \nlandscape_nav_anchor = \n\n"
)


class TestTheSharedStateFile:
    def test_a_file_in_last_sessions_spelling_comes_back_as_the_same_session(self, tmp_path: Path):
        state_file = tmp_path / SHARED_STATE_FILENAME
        state_file.write_text(_LAST_SESSIONS_STATE, encoding="utf-8")

        assert migrate_shared_state(state_file) is True

        state = read_shared_state(state_file)
        assert state.active_funestra == 3
        assert state.main_favorites_filter is False, (
            "the old F-mode kept the well funscripted videos, so it never comes back as Favorites")
        assert (state.volume, state.muted) == (40, True)

    @pytest.mark.parametrize("left_by_the_browser", [
        "rfb_mode = origenerator", "rfb_slot = origenerator", "satellites_mode = origenerator"])
    def test_what_the_browser_left_in_the_file_is_dropped_and_the_rest_loads(
            self, tmp_path: Path, left_by_the_browser):
        state_file = tmp_path / SHARED_STATE_FILENAME
        state_file.write_text(f"[state]\n{left_by_the_browser}\nvolume = 40\n\n", encoding="utf-8")

        migrate_shared_state(state_file)

        assert read_shared_state(state_file) == BridgeState(volume=40)
        assert left_by_the_browser.split(" = ")[0] not in state_file.read_text(encoding="utf-8")

    def test_the_old_keys_are_gone_from_the_file_afterwards(self, tmp_path: Path):
        state_file = tmp_path / SHARED_STATE_FILENAME
        state_file.write_text(_LAST_SESSIONS_STATE, encoding="utf-8")

        migrate_shared_state(state_file)

        text = state_file.read_text(encoding="utf-8")
        for old in ("active_side",):
            assert old not in text, old

    def test_no_table_translates_a_dropped_mode_word(self, tmp_path: Path):
        state_file = tmp_path / SHARED_STATE_FILENAME
        state_file.write_text(_LAST_SESSIONS_STATE, encoding="utf-8")

        migrate_shared_state(state_file)

        rewritten = state_file.read_text(encoding="utf-8")
        assert "main_mode = hybrid" in rewritten
        state = read_shared_state(state_file)
        assert state.main_mode == MainMode.KINO

    def test_the_reader_knows_no_old_key_before_the_rewrite(self, tmp_path: Path):
        state_file = tmp_path / SHARED_STATE_FILENAME
        state_file.write_text(_LAST_SESSIONS_STATE, encoding="utf-8")

        state = read_shared_state(state_file)

        assert state.active_funestra == 1
        assert state.main_favorites_filter is False

    def test_a_file_already_in_todays_spelling_is_left_untouched(self, tmp_path: Path):
        state_file = tmp_path / SHARED_STATE_FILENAME
        write_shared_state(state_file, BridgeState(active_funestra=2))
        before = state_file.read_text(encoding="utf-8")

        assert migrate_shared_state(state_file) is False

        assert state_file.read_text(encoding="utf-8") == before

    def test_no_file_means_nothing_to_rewrite(self, tmp_path: Path):
        state_file = tmp_path / SHARED_STATE_FILENAME

        assert migrate_shared_state(state_file) is False

        assert not state_file.exists()

    def test_a_resumed_session_reads_last_sessions_file_through_the_rewrite(self, tmp_path: Path):
        state_file = tmp_path / SHARED_STATE_FILENAME
        state_file.write_text(_LAST_SESSIONS_STATE, encoding="utf-8")

        state = resume_shared_state(state_file)

        assert (state.volume, state.muted) == (40, True)
        assert "locked2" not in state_file.read_text(encoding="utf-8")

