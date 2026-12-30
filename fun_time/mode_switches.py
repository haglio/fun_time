from __future__ import annotations

import logging
from dataclasses import replace
from functools import partial
from pathlib import Path

from funestra.funestra_verbs import play_file, show_genau
from funestra.his_command import tell_a_funestra
from funestra.modes import MainMode
from funestra.playlist import PlaylistItem

from .bridge_records import BridgeConfig, Handler, Op, Route, WindowOp
from .command_value import Command
from .dashboard_actions import ORIGENERATOR_ACTIVATE
from .mode_plan import MAIN_GENAU_MODE, MAIN_KINO_MODE
from .modes import scripted_item
from .origenerators_column import leave_kino_a_list_with_something_to_show, play_and_hold
from .runtime_flow import apply_mode_switch
from .shared_state import BridgeState

logger = logging.getLogger(__name__)


def _main_funestra_ops() -> list[WindowOp]:
    return [
        WindowOp(op="show_window", key="main_funestra"),
        WindowOp(op="activate_window", key="main_funestra"),
    ]


_MODE_SWITCH_COMMANDS: dict[str, str] = {
    "genau_activate": MAIN_GENAU_MODE,
    "main_kino_activate": MAIN_KINO_MODE,
    "kino_activate": MAIN_KINO_MODE,
}


def _dispatch_mode_switch(
    target_mode: str, state: BridgeState, config: BridgeConfig, ops: list[WindowOp]
) -> tuple[BridgeState, list[WindowOp]]:
    if target_mode == MAIN_KINO_MODE:
        leave_kino_a_list_with_something_to_show(state, config)
    result = apply_mode_switch(
        current_mode=state.main_mode,
        target_mode=target_mode,
        main_funestra_cmd_file=config.main_funestra.cmd_file,
    )
    state = replace(state, main_mode=result.next_mode)
    if result.is_transition:
        ops.extend(_main_funestra_ops())
    if result.log_message:
        logger.info(result.log_message)
    return state, ops


def _mode_switch(target: str, state: BridgeState, config: BridgeConfig,
                 _target_path: str) -> tuple[BridgeState, list[WindowOp]]:
    return _dispatch_mode_switch(target, state, config, [])


WHAT_SAYING_IT_EARLY_SHOWS = "Origenerator is still starting"


def core_comes_forward() -> list[WindowOp]:
    return [
        WindowOp(op="show_window", key="origenerator"),
        WindowOp(op="activate_window", key="origenerator"),
        WindowOp(op="restack_core"),
    ]


def core_takes_its_place(state: BridgeState) -> list[WindowOp]:
    if state.omni_paused:
        return [WindowOp(op=Op.SEAT_CORE)]
    return core_comes_forward()


def _core_picked(state: BridgeState, _config: BridgeConfig,
                 _target_path: str) -> tuple[BridgeState, list[WindowOp]]:
    if not state.origenerator_core_ready:
        return state, [WindowOp(op="message", key=WHAT_SAYING_IT_EARLY_SHOWS,
                                level=logging.WARNING)]
    logger.info("Origenerator mode")
    return replace(state, core_named_last=True), core_comes_forward()


PLAY_IN_KINO = "kino_play"


def _play_in_kino(command: Command, state: BridgeState, config: BridgeConfig,
                  _target_path: str) -> tuple[BridgeState, list[WindowOp]]:
    tell_a_funestra(config.main_funestra.cmd_file,
                   play_file(scripted_item(command.argument, config.regen_metadata_root)))
    return state, _comes_forward_to_show(MAIN_KINO_MODE, state)


def _comes_forward_to_show(mode: str, state: BridgeState) -> list[WindowOp]:
    return [] if state.main_mode == mode else _main_funestra_ops()


PLAY_IN_GENAU = "genau_play"


def _play_in_genau(command: Command, state: BridgeState, config: BridgeConfig,
                   _target_path: str) -> tuple[BridgeState, list[WindowOp]]:
    tell_a_funestra(config.main_funestra.cmd_file, show_genau(Path(command.argument)))
    return state, _comes_forward_to_show(MAIN_GENAU_MODE, state)


HOLD_IN_KINO = "kino_hold"
HOLD_IN_GENAU = "genau_hold"


def _hold(mode: MainMode, command: Command, state: BridgeState, config: BridgeConfig,
          _target_path: str) -> tuple[BridgeState, list[WindowOp]]:
    listed = scripted_item(command.argument, config.regen_metadata_root)
    item = PlaylistItem(listed.path, listed.funscript, in_genau=mode == MainMode.GENAU)
    return state, [*_comes_forward_to_show(mode, state), *play_and_hold(item, config)]


VALUED: dict[str, Route] = {
    PLAY_IN_KINO: _play_in_kino, PLAY_IN_GENAU: _play_in_genau,
    HOLD_IN_KINO: partial(_hold, MainMode.KINO), HOLD_IN_GENAU: partial(_hold, MainMode.GENAU)}

HANDLERS: dict[str, Handler] = {
    **{cmd: partial(_mode_switch, target) for cmd, target in _MODE_SWITCH_COMMANDS.items()},
    ORIGENERATOR_ACTIVATE: _core_picked,
}
