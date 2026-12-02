from __future__ import annotations

from dataclasses import replace
from functools import partial

from funestra.funestra_verbs import set_volume
from funestra.volume import SOUND_CHANGES, VolumeHud, changed_by, level_within, sound_message

from .audio_volume import publish_audio_level
from .bridge_records import BridgeConfig, Handler, Route, SatelliteHandler, WindowOp
from .command_value import FUNESTRA_SOURCES, Command
from .event_log import SOURCE_MAIN
from .fun_time_funestras import FunTimeFunestra
from .satellite_groups import send_satellite
from .shared_state import BridgeState
from .sound_wake import tell_the_sound

SET_VOLUME_COMMAND = "audio_set_volume"


def _level_another_process_wrote(argument: str) -> int | None:
    try:
        return level_within(int(argument))
    except ValueError:
        return None


def _dispatch_set_volume(
    argument: str, state: BridgeState, config: BridgeConfig
) -> tuple[BridgeState, list[WindowOp]]:
    level = _level_another_process_wrote(argument)
    if level is None:
        return state, []
    return _dispatch_audio(replace(state, volume=level, muted=False), config)


def _sound_message(sound: VolumeHud, source: str) -> WindowOp:
    return WindowOp(op="message", key=sound_message(sound), source=source)


def _dispatch_audio(
    state: BridgeState, config: BridgeConfig
) -> tuple[BridgeState, list[WindowOp]]:
    publish_audio_level(
        main_funestra_cmd_file=config.main_funestra.cmd_file,
        genau_cmd_file=config.genau.cmd_file,
        audio_volume_file=config.audio_volume_file,
        volume=state.volume,
        muted=state.muted,
    )
    tell_the_sound(config.state_dir)
    return state, [_sound_message(VolumeHud(state.volume, state.muted), SOURCE_MAIN)]


def _main_sound(change: str, state: BridgeState, config: BridgeConfig,
                _target_path: str) -> tuple[BridgeState, list[WindowOp]]:
    sound = changed_by(VolumeHud(state.volume, state.muted), change)
    return _dispatch_audio(replace(state, volume=sound.volume, muted=sound.muted), config)


def _set_volume(command: Command, state: BridgeState, config: BridgeConfig,
                _target_path: str) -> tuple[BridgeState, list[WindowOp]]:
    return _dispatch_set_volume(command.argument, state, config)


def _satellite_sound(change: str, funestra: FunTimeFunestra, state: BridgeState,
                     config: BridgeConfig, _target_path: str) -> tuple[BridgeState, list[WindowOp]]:
    satellite = state.satellite(funestra)
    sound = changed_by(VolumeHud(satellite.volume, satellite.muted), change)
    send_satellite(config, funestra, set_volume(sound.volume, muted=sound.muted))
    return (state.with_satellite(funestra, volume=sound.volume, muted=sound.muted),
            [_sound_message(sound, FUNESTRA_SOURCES[funestra])])


HANDLERS: dict[str, Handler] = {
    f"audio_{change}": partial(_main_sound, change) for change in SOUND_CHANGES
}

SATELLITE_ACTIONS: dict[str, SatelliteHandler] = {
    change: partial(_satellite_sound, change) for change in SOUND_CHANGES
}

VALUED: dict[str, Route] = {SET_VOLUME_COMMAND: _set_volume}
