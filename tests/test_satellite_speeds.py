from __future__ import annotations

from pathlib import Path

from fun_time.funestra_status import read_main_funestra_status
from fun_time.satellite_speeds import SatelliteSpeeds
from tests.bridge_configs import made_up_bridge_config


def _speeds(tmp_path: Path) -> SatelliteSpeeds:
    config = made_up_bridge_config(tmp_path)
    return SatelliteSpeeds(
        main_funestra_status=lambda: read_main_funestra_status(config.main_funestra.status_file),
        satellites=config.satellites.values())


def _main_plays_at(tmp_path: Path, rate: str) -> None:
    (tmp_path / "main_player_status.txt").write_text(
        f"video=C:\\clip.mp4\nspeed={rate}\n", encoding="utf-8")


def _sent(tmp_path: Path, satellite: str) -> list[str]:
    path = tmp_path / f"{satellite}_cmd.txt"
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def test_a_change_to_the_main_funestras_rate_sets_both_satellites_to_it(tmp_path):
    speeds = _speeds(tmp_path)
    _main_plays_at(tmp_path, "1")
    speeds.take_the_main_funestras_rate()

    _main_plays_at(tmp_path, "1.5")
    speeds.take_the_main_funestras_rate()

    assert _sent(tmp_path, "portrait") == _sent(tmp_path, "landscape") == ["SET_SPEED 1.5"]


def test_a_rate_the_satellites_were_already_given_is_not_sent_again(tmp_path):
    speeds = _speeds(tmp_path)
    _main_plays_at(tmp_path, "1")
    speeds.take_the_main_funestras_rate()
    _main_plays_at(tmp_path, "1.5")
    speeds.take_the_main_funestras_rate()

    speeds.take_the_main_funestras_rate()

    assert _sent(tmp_path, "portrait") == ["SET_SPEED 1.5"]
