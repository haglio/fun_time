from __future__ import annotations

import logging
from dataclasses import replace
from functools import partial

from app_support import osr2_device, osr2_hold
from funestra.file_channel import append_command
from funestra.funestra_verbs import (
    JUMP_TO_FUNSCRIPT,
    NEXT_FUNSCRIPTED,
    PLAYBACK_RATE_STEPS,
    SPEED_DOWN,
    SPEED_UP,
    rate_at_percent,
)
from funestra.main_hud import HOLD_VERB, OSR2_CONTROL_BUTTONS, OSR2_DRIVING, OSR2_PARKED
from funestra.modes import Osr2State

from . import genau_commands
from .bridge_records import IN_GENAU_MODE, BridgeConfig, Handler, Route, WindowOp, ignored
from .broker_control import write_broker_command
from .command_value import Command
from .fun_time_funestras import FunTimeFunestra
from .main_funestra_hud import holders_osr2
from .mode_plan import kino_shows
from .osr2_section import OSR2_SPEED, TAKE_OSR2_COMMANDS, funestra_with_the_osr2
from .satellite_control import read_scripted_status
from .satellite_groups import send_satellite
from .shared_state import BridgeState

logger = logging.getLogger(__name__)


_SPEED_BY_DRIVER = {
    "speed_down": SPEED_DOWN,
    "speed_up": SPEED_UP,
}


FUNSCRIPT_MOVES = {
    "funscript_jump": JUMP_TO_FUNSCRIPT,
    "next_funscripted": NEXT_FUNSCRIPTED,
}


def _the_video_whose_clock_paces_the_osr2(holder: FunTimeFunestra,
                                          config: BridgeConfig) -> FunTimeFunestra | None:
    scripted = read_scripted_status(holder, config.funestras[holder])
    return holder if scripted.funscript_driving else None


def _speed_target(state: BridgeState, config: BridgeConfig, *,
                  by_driver: bool) -> FunTimeFunestra | None:
    holder = funestra_with_the_osr2(state)
    the_motion_can_take_it = by_driver and state.osr2_control == OSR2_DRIVING
    if the_motion_can_take_it and holder is not FunTimeFunestra.MAIN:
        return _the_video_whose_clock_paces_the_osr2(holder, config)
    if not kino_shows(state.main_mode):
        return None
    if not the_motion_can_take_it:
        return FunTimeFunestra.MAIN
    return _the_video_whose_clock_paces_the_osr2(holder, config)


_SKIP_AHEAD_NAMES = {
    FunTimeFunestra.MAIN: "Main Funestra",
    FunTimeFunestra.PORTRAIT: "portrait Satellite",
    FunTimeFunestra.LANDSCAPE: "landscape Satellite",
}


def skip_ahead_refused(funestra: FunTimeFunestra, state: BridgeState) -> list[WindowOp]:
    if funestra_with_the_osr2(state) is funestra:
        return []
    return [WindowOp(op="message", key=f"The {_SKIP_AHEAD_NAMES[funestra]} doesn't have the OSR2",
                     level=logging.WARNING)]


def _speed(verb: str, by_driver: bool, state: BridgeState, config: BridgeConfig,
           _target_path: str) -> tuple[BridgeState, list[WindowOp]]:
    target = _speed_target(state, config, by_driver=by_driver)
    if target is None:
        if not by_driver:
            return ignored(state, IN_GENAU_MODE)
        append_command(config.genau.cmd_file, verb)
    elif target is FunTimeFunestra.MAIN:
        append_command(config.main_funestra.cmd_file, verb)
    else:
        send_satellite(config, target, verb)
    return state, []


WHILE_THE_ROBOT_HAND_IS_NOT_DRIVING = "while the Robot Hand isn't driving the OSR2"


def _the_robot_hand_drives(state: BridgeState, config: BridgeConfig) -> bool:
    if state.osr2_control != OSR2_DRIVING:
        return False
    holder = funestra_with_the_osr2(state)
    osr2 = holders_osr2(holder, main_mode=state.main_mode,
                        scripted=read_scripted_status(holder, config.funestras[holder]),
                        osr2_mode=osr2_device.mode(config.broker_state))
    return osr2 is Osr2State.ROBOT_HAND


def _osr2_speed_step(robot_hand_command: str, state: BridgeState, config: BridgeConfig,
                     target_path: str) -> tuple[BridgeState, list[WindowOp]]:
    if not _the_robot_hand_drives(state, config):
        return ignored(state, WHILE_THE_ROBOT_HAND_IS_NOT_DRIVING)
    return genau_commands.HANDLERS[robot_hand_command](state, config, target_path)


def _osr2_speed_at(command: Command, state: BridgeState, config: BridgeConfig,
                   target_path: str) -> tuple[BridgeState, list[WindowOp]]:
    if not _the_robot_hand_drives(state, config):
        return ignored(state, WHILE_THE_ROBOT_HAND_IS_NOT_DRIVING)
    return genau_commands.VALUED["robot_hand_speed"](command, state, config, target_path)


def robot_hand_hold(control: str, state: BridgeState, config: BridgeConfig,
                _target_path: str) -> tuple[BridgeState, list[WindowOp]]:
    if config.broker_cmd_file is not None:
        write_broker_command(config.broker_cmd_file, HOLD_VERB[control])
    return replace(state, osr2_control=control), []


def _robot_hand_release(state: BridgeState, config: BridgeConfig,
                   _target_path: str) -> tuple[BridgeState, list[WindowOp]]:
    if config.broker_cmd_file is not None:
        write_broker_command(config.broker_cmd_file, osr2_hold.RESUME)
    return replace(state, osr2_control=OSR2_DRIVING), []


def _take_the_osr2(funestra: FunTimeFunestra, state: BridgeState, _config: BridgeConfig,
                   _target_path: str) -> tuple[BridgeState, list[WindowOp]]:
    return replace(state, osr2_funestra=funestra), []


def _main_funestra_speed(command: Command, state: BridgeState, config: BridgeConfig,
                         _target_path: str) -> tuple[BridgeState, list[WindowOp]]:
    main_funestra_cmd = rate_at_percent(command.argument)
    if main_funestra_cmd is None:
        return state, []
    return _speed(main_funestra_cmd, False, state, config, _target_path)


HANDLERS: dict[str, Handler] = {
    **{cmd: partial(_speed, verb, True) for cmd, verb in _SPEED_BY_DRIVER.items()},
    **{f"main_funestra_{act}": partial(_speed, verb, False)
       for act, verb in PLAYBACK_RATE_STEPS.items()},
    OSR2_CONTROL_BUTTONS[OSR2_PARKED]: partial(robot_hand_hold, OSR2_PARKED),
    OSR2_CONTROL_BUTTONS[OSR2_DRIVING]: _robot_hand_release,
    **{cmd: partial(_take_the_osr2, funestra) for cmd, funestra in TAKE_OSR2_COMMANDS.items()},
    **{f"{OSR2_SPEED}_{way}": partial(_osr2_speed_step, f"robot_hand_speed_{way}")
       for way in ("up", "down")},
}

VALUED: dict[str, Route] = {"main_funestra_speed": _main_funestra_speed,
                            OSR2_SPEED: _osr2_speed_at}
