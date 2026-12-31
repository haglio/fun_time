from __future__ import annotations

from pathlib import Path

from fun_time.session_resume import resume_shared_state
from fun_time.shared_state import (
    BridgeState,
    migrate_shared_state,
    read_shared_state,
    shared_state_path,
    write_shared_state,
    written_with,
)
from tests.crash_damage import Damage, every_damage


def _damaged_settings(tmp_path: Path, damage: Damage) -> Path:
    state_file = shared_state_path(tmp_path)
    write_shared_state(state_file, BridgeState(volume=40))
    state_file.write_bytes(damage(state_file.read_bytes()))
    return state_file


@every_damage
def test_a_damaged_settings_file_reads_as_no_settings(tmp_path: Path, damage: Damage):
    state_file = _damaged_settings(tmp_path, damage)

    assert read_shared_state(state_file) is None
    assert migrate_shared_state(state_file) is False
    assert written_with(state_file, "volume") is False


@every_damage
def test_a_damaged_settings_file_never_stops_a_session_resuming(tmp_path: Path, damage: Damage):
    state_file = _damaged_settings(tmp_path, damage)

    assert resume_shared_state(state_file).volume == BridgeState().volume

    assert read_shared_state(state_file) is not None


def test_a_snippet_of_a_video_with_a_percent_sign_in_its_name_is_kept(tmp_path: Path):
    state_file = shared_state_path(tmp_path)

    write_shared_state(state_file, BridgeState(main_snippet_video="C:/v/100% made up.mp4"))

    assert read_shared_state(state_file).main_snippet_video == "C:/v/100% made up.mp4"
