from __future__ import annotations

from pathlib import Path

from funestra.main_hud import OSR2_PARKED
from funestra.modes import MainMode
from funestra.osr2_turns import TCODE_OFF, TCODE_ON

from fun_time.fun_time_funestras import FunTimeFunestra
from fun_time.shared_state import BridgeState
from fun_time.who_drives_the_osr2 import arbiter_for, follow
from tests.bridge_configs import made_up_bridge_config


def _publish_a_driving_funscript(status_file: Path) -> None:
    status_file.parent.mkdir(parents=True, exist_ok=True)
    status_file.write_text("video=C:\\video one.mp4\nposition_ms=10\nhas_funscript=1\n"
                           "funscript_resting=0\nhandoff_touch_ms=\n", encoding="utf-8")


def _told(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def test_kino_mode_hands_the_osr2_to_the_main_funestras_published_funscript(tmp_path):
    config = made_up_bridge_config(tmp_path)
    _publish_a_driving_funscript(config.main_funestra.status_file)
    arbiter = arbiter_for(config, device_on=lambda: True)

    follow(arbiter, BridgeState(main_mode=MainMode.KINO))

    assert _told(config.main_funestra.cmd_file) == [TCODE_ON]
    assert _told(config.genau.cmd_file) == ["PAUSE", TCODE_ON]


def test_genau_mode_takes_the_osr2_off_the_main_funestras_funscript(tmp_path):
    config = made_up_bridge_config(tmp_path)
    _publish_a_driving_funscript(config.main_funestra.status_file)
    arbiter = arbiter_for(config, device_on=lambda: True)

    follow(arbiter, BridgeState(main_mode=MainMode.GENAU))

    assert _told(config.main_funestra.cmd_file) == [TCODE_OFF]
    assert _told(config.genau.cmd_file) == [TCODE_ON, "RESUME"]


def test_a_satellite_with_the_osr2_drives_it_from_its_own_published_funscript(tmp_path):
    config = made_up_bridge_config(tmp_path)
    landscape = config.satellite(FunTimeFunestra.LANDSCAPE)
    _publish_a_driving_funscript(landscape.status_file)
    arbiter = arbiter_for(config, device_on=lambda: True)

    follow(arbiter, BridgeState(main_mode=MainMode.GENAU, osr2_funestra=FunTimeFunestra.LANDSCAPE))

    assert _told(landscape.cmd_file) == [TCODE_ON]


def test_the_sessions_hold_reaches_genau(tmp_path):
    config = made_up_bridge_config(tmp_path)
    arbiter = arbiter_for(config, device_on=lambda: True)

    follow(arbiter, BridgeState(main_mode=MainMode.KINO, osr2_control=OSR2_PARKED))

    assert _told(config.genau.cmd_file)[-1] == "PARK"
