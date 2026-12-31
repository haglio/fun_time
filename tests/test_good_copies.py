from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from pathlib import Path

import pytest
from funestra.play_points import PlayPoints
from funestra.watch_stats import load_watch_stats, record_watch_event, watch_stats_path

from fun_time.good_copies import start_on_whole_files, what_a_crash_must_not_cost
from fun_time.shared_state import (
    BridgeState,
    read_shared_state,
    shared_state_path,
    write_shared_state,
)
from tests.crash_damage import Damage, every_damage

CRASHED_AT = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


def _start(state_dir: Path) -> None:
    start_on_whole_files(what_a_crash_must_not_cost(state_dir), now=lambda: CRASHED_AT)


def _damage(path: Path, damage: Damage) -> bytes:
    spoiled = damage(path.read_bytes())
    path.write_bytes(spoiled)
    return spoiled


@every_damage
def test_damaged_settings_come_back_as_they_were_when_fun_time_last_started(
        tmp_path: Path, damage: Damage):
    settings = shared_state_path(tmp_path)
    write_shared_state(settings, BridgeState(volume=40))
    _start(tmp_path)
    write_shared_state(settings, BridgeState(volume=70))
    spoiled = _damage(settings, damage)

    _start(tmp_path)

    assert read_shared_state(settings).volume == 40
    assert (tmp_path / "shared_bridge_state.damaged_2026-01-02_030405.ini").read_bytes() == spoiled


@every_damage
def test_damaged_settings_with_no_copy_kept_are_set_aside_and_said_so(
        tmp_path: Path, damage: Damage, caplog):
    settings = shared_state_path(tmp_path)
    write_shared_state(settings, BridgeState(volume=40))
    _damage(settings, damage)

    with caplog.at_level(logging.WARNING, logger="fun_time.good_copies"):
        _start(tmp_path)

    assert not settings.exists()
    assert "shared_bridge_state.damaged_2026-01-02_030405.ini" in caplog.text


@every_damage
def test_damaged_watch_counts_come_back_before_the_next_one_is_added(
        tmp_path: Path, damage: Damage):
    counts = watch_stats_path(tmp_path)
    record_watch_event(counts, "C:/v/alpha.mp4", "completion")
    _start(tmp_path)
    before = load_watch_stats(counts)
    _damage(counts, damage)

    _start(tmp_path)

    assert load_watch_stats(counts) == before


@every_damage
@pytest.mark.parametrize("name", [
    "main_player_play_points.json", "portrait_play_points.json", "landscape_play_points.json"])
def test_damaged_play_points_come_back(tmp_path: Path, name: str, damage: Damage):
    points = tmp_path / name
    points.write_text(json.dumps({"alpha": 9_000}), encoding="utf-8")
    _start(tmp_path)
    before = points.read_bytes()
    _damage(points, damage)

    _start(tmp_path)

    assert points.read_bytes() == before
    PlayPoints(points)


def test_a_copy_that_is_damaged_too_is_never_brought_back(tmp_path: Path):
    settings = shared_state_path(tmp_path)
    write_shared_state(settings, BridgeState(volume=40))
    _start(tmp_path)
    for spoiled in (settings, tmp_path / "shared_bridge_state.last_good.ini"):
        spoiled.write_bytes(bytes(spoiled.stat().st_size))

    _start(tmp_path)

    assert not settings.exists()


def test_a_first_start_with_nothing_saved_leaves_nothing_behind(tmp_path: Path):
    _start(tmp_path)

    assert list(tmp_path.iterdir()) == []


def test_a_file_that_cannot_be_looked_at_never_stops_the_start(tmp_path: Path, caplog):
    shared_state_path(tmp_path).mkdir()

    with caplog.at_level(logging.WARNING, logger="fun_time.good_copies"):
        _start(tmp_path)

    assert "Could not check" in caplog.text
