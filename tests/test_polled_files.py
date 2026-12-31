from __future__ import annotations

import logging
import os
import threading
from contextlib import contextmanager
from pathlib import Path

from funestra.playlist import read_playlist

from fun_time import polled_files
from fun_time.modes import write_playlist_file
from fun_time.runtime_flow import write_flag_file
from fun_time.shared_state import (
    BridgeState,
    read_shared_state,
    shared_state_path,
    write_shared_state,
)


@contextmanager
def _held_open_for(path: Path, seconds: float):
    reader = path.open(encoding="utf-8")
    release = threading.Timer(seconds, reader.close)
    release.start()
    try:
        yield
    finally:
        release.join()


def test_a_playlist_lands_though_a_funestra_is_partway_through_reading_it(tmp_path: Path):
    playlist = tmp_path / "portrait_playlist.tsv"
    playlist.write_text(f"{tmp_path / 'before.mp4'}\n", encoding="utf-8")

    with _held_open_for(playlist, 0.1):
        write_playlist_file(playlist, [str(tmp_path / "after.mp4")])

    assert [item.path for item in read_playlist(playlist)] == [tmp_path / "after.mp4"]


def test_a_flag_lands_though_a_funestra_is_partway_through_reading_it(tmp_path: Path):
    flag = tmp_path / "main_player_paused.txt"
    flag.write_text("0", encoding="utf-8")

    with _held_open_for(flag, 0.1):
        write_flag_file(flag, True)

    assert flag.read_text(encoding="utf-8") == "1"


def test_a_flag_a_funestra_keeps_open_past_the_budget_is_reported(tmp_path: Path, monkeypatch, caplog):
    flag = tmp_path / "landscape_paused.txt"
    flag.write_text("0", encoding="utf-8")
    monkeypatch.setattr(polled_files, "READER_HOLD_BUDGET_S", 0.05)

    with flag.open(encoding="utf-8"), caplog.at_level(logging.WARNING, logger="fun_time.runtime_flow"):
        write_flag_file(flag, True)

    assert "landscape_paused.txt" in caplog.text
    assert flag.read_text(encoding="utf-8") == "0"


def test_the_room_state_lands_though_a_reader_is_partway_through_reading_it(tmp_path: Path):
    state_file = tmp_path / "shared_bridge_state.ini"
    write_shared_state(state_file, BridgeState())

    with _held_open_for(state_file, 0.1):
        write_shared_state(state_file, BridgeState(omni_paused=True))

    assert read_shared_state(state_file).omni_paused is True


def _flushed(monkeypatch) -> list[int]:
    flushed: list[int] = []
    monkeypatch.setattr(os, "fsync", lambda fd: flushed.append(os.fstat(fd).st_ino))
    return flushed


def test_the_settings_reach_the_disk_itself_at_every_write(tmp_path: Path, monkeypatch):
    flushed = _flushed(monkeypatch)

    write_shared_state(shared_state_path(tmp_path), BridgeState(volume=40))

    assert flushed == [shared_state_path(tmp_path).stat().st_ino]


def test_a_flag_never_waits_on_the_disk(tmp_path: Path, monkeypatch):
    flushed = _flushed(monkeypatch)

    write_flag_file(tmp_path / "main_player_paused.txt", True)

    assert flushed == []


def test_a_disk_that_refuses_the_flush_still_leaves_the_settings_written(
        tmp_path: Path, monkeypatch, caplog):
    def refuse(_fd):
        raise OSError("a made-up disk error")
    monkeypatch.setattr(os, "fsync", refuse)

    with caplog.at_level(logging.WARNING, logger="fun_time.polled_files"):
        write_shared_state(shared_state_path(tmp_path), BridgeState(volume=40))

    assert read_shared_state(shared_state_path(tmp_path)).volume == 40
    assert "shared_bridge_state.ini" in caplog.text
