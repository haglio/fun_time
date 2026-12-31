from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path

from funestra.main_hud import OSR2_DRIVING, OSR2_RETRACTED, kino_shows
from funestra.omnipause import ENTER, LEAVE, TOGGLE, Turn, turn, turn_the_room
from funestra.osr2_hold_asked import Osr2Hold, ask_as_it_changes

from .bridge_records import BridgeConfig, Handler, WindowOp
from .broker_control import write_broker_command
from .osr2_commands import robot_hand_hold
from .runtime_flow import write_flag_file
from .shared_state import BridgeState
from .sound_wake import tell_the_sound

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PausedFiles:
    portrait: str | Path
    landscape: str | Path
    genau: str | Path
    audio: str | Path
    main_funestra: str | Path
    origenerator: str | Path | None = None

    @classmethod
    def of(cls, config: BridgeConfig) -> PausedFiles:
        return cls(
            portrait=config.portrait.paused_file,
            landscape=config.landscape.paused_file,
            genau=config.genau.paused_file,
            audio=config.audio_paused_file,
            main_funestra=config.main_funestra.paused_file,
            origenerator=config.origenerator.paused_file,
        )


def apply_enter_omnipause(
    *,
    omni_paused: bool,
    paused: PausedFiles,
    broker_cmd_file: str | Path | None = None,
    osr2_control: str = OSR2_DRIVING,
    write_flag: Callable[[str | Path, bool], None] = write_flag_file,
    tell_the_broker: Callable[[str | Path, str], None] = write_broker_command,
) -> Turn:
    told: list[Callable[[Turn], None]] = []
    if broker_cmd_file is not None:
        told.append(_asking_the_broker(partial(tell_the_broker, broker_cmd_file),
                                       omni_paused, osr2_control))
    told += [_flagging(flag, write_flag) for flag in (
        paused.genau, paused.audio, paused.main_funestra, paused.portrait, paused.landscape,
        paused.origenerator) if flag is not None]
    return turn_the_room(ENTER, paused=omni_paused, told=told)


def apply_leave_omnipause(
    *,
    omni_paused: bool,
    main_mode: str,
    paused: PausedFiles,
    broker_cmd_file: str | Path | None = None,
    osr2_control: str = OSR2_DRIVING,
) -> Turn:
    told = [_flagging(paused.genau), _flagging(paused.audio)]
    if kino_shows(main_mode):
        told.append(_flagging(paused.main_funestra))
    if broker_cmd_file is not None:
        told.append(_asking_the_broker(partial(write_broker_command, broker_cmd_file),
                                       omni_paused, osr2_control))
    told += [_flagging(flag) for flag in (paused.portrait, paused.landscape, paused.origenerator)
             if flag is not None]
    return turn_the_room(LEAVE, paused=omni_paused, told=told)


def _asking_the_broker(ask: Callable[[str], None], was_paused: bool,
                       osr2_control: str) -> Callable[[Turn], None]:
    was = Osr2Hold(was_paused, osr2_control)
    return lambda turned: ask_as_it_changes(ask, was, replace(was, paused=turned.paused))


def _flagging(flag: str | Path,
              write_flag: Callable[[str | Path, bool], None] = write_flag_file,
              ) -> Callable[[Turn], None]:
    return lambda turned: write_flag(flag, turned.paused)


def _dispatch_omnipause_toggle(
    state: BridgeState, config: BridgeConfig
) -> tuple[BridgeState, list[WindowOp]]:
    if turn(TOGGLE, paused=state.omni_paused).paused:
        return _dispatch_enter_omnipause(state, config)
    return _leave_as_only_the_toggle_does(state, config)


def _dispatch_enter_omnipause(
    state: BridgeState, config: BridgeConfig
) -> tuple[BridgeState, list[WindowOp]]:
    turned = apply_enter_omnipause(
        omni_paused=state.omni_paused,
        paused=PausedFiles.of(config),
        broker_cmd_file=config.broker_cmd_file,
        osr2_control=state.osr2_control,
    )
    tell_the_sound(config.state_dir)
    logger.info(turned.log_line)
    return (replace(state, omni_paused=turned.paused),
            [WindowOp(op="disable_all_topmost"), WindowOp(op="suspend_hotkeys")])


def _leave_as_only_the_toggle_does(
    state: BridgeState, config: BridgeConfig
) -> tuple[BridgeState, list[WindowOp]]:
    turned = apply_leave_omnipause(
        omni_paused=state.omni_paused,
        main_mode=state.main_mode,
        paused=PausedFiles.of(config),
        broker_cmd_file=config.broker_cmd_file,
        osr2_control=state.osr2_control,
    )
    tell_the_sound(config.state_dir)
    logger.info(turned.log_line)
    return (replace(state, omni_paused=turned.paused),
            [WindowOp(op="restore_parked"), WindowOp(op="restore_all_topmost"),
             WindowOp(op="unsuspend_hotkeys"), WindowOp(op="activate_window", key="main_funestra")])


def _omnipause_toggle(state: BridgeState, config: BridgeConfig,
                      _target_path: str) -> tuple[BridgeState, list[WindowOp]]:
    return _dispatch_omnipause_toggle(state, config)


def _enter_omnipause(state: BridgeState, config: BridgeConfig,
                     _target_path: str) -> tuple[BridgeState, list[WindowOp]]:
    return _dispatch_enter_omnipause(state, config)


def _relief_omnipause(state: BridgeState, config: BridgeConfig,
                      target_path: str) -> tuple[BridgeState, list[WindowOp]]:
    state, ops = _dispatch_enter_omnipause(state, config)
    state, _ = robot_hand_hold(OSR2_RETRACTED, state, config, target_path)
    return state, ops


HANDLERS: dict[str, Handler] = {
    "omnipause_toggle": _omnipause_toggle,
    "enter_omnipause": _enter_omnipause,
    "relief_omnipause": _relief_omnipause,
}
