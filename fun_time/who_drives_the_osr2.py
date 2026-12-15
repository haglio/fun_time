from __future__ import annotations

from collections.abc import Callable

from funestra.main_hud import kino_shows
from funestra.osr2_turns import DeviceArbiter

from .bridge_records import BridgeConfig
from .fun_time_funestras import FunTimeFunestra
from .osr2_section import funestra_with_the_osr2


def arbiter_for(config: BridgeConfig, *,
                device_on: Callable[[], bool]) -> DeviceArbiter[FunTimeFunestra]:
    return DeviceArbiter(
        holders={funestra: channel.cmd_file for funestra, channel in config.funestras.items()},
        main=FunTimeFunestra.MAIN, scripted_status=config.scripted_status,
        genau_cmd_file=config.genau.cmd_file, device_on=device_on)


def follow(arbiter: DeviceArbiter[FunTimeFunestra], state) -> None:
    main_mode, paused, control, holder = who_drives_the_osr2(state)
    arbiter.sync(kino_shows=kino_shows(main_mode), paused=paused, control=control, holder=holder)


def who_drives_the_osr2(state) -> tuple[str, bool, str, FunTimeFunestra]:
    return state.main_mode, state.omni_paused, state.osr2_control, funestra_with_the_osr2(state)
