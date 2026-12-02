from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import fields, replace
from pathlib import Path

from app_support.file_channel import read_flag
from funestra.file_channel import append_command
from funestra.flick_advance import FlickAdvanceState
from funestra.funestra_verbs import LOCK_OFF, LOCK_ON, SET_VOLUME, set_fill_height, set_speed
from funestra.main_hud import OSR2_DRIVING, OSR2_PARKED, OSR2_RETRACTED
from funestra.playback_rate import NORMAL_RATE
from funestra.playlist import read_playlist, write_playlist
from funestra.robot_hand import RobotHandState, WaveformShape

from main_funestra.snippet_verbs import SET_SNIPPET

from .fun_time_funestras import FunTimeFunestra
from .funestra_settings import FunestraReports, with_what_the_funestras_report
from .main_list import MainList, MainListSettings, new_shuffle_seed
from .modes import same_file_to_windows
from .shared_state import (
    BridgeState,
    SatelliteState,
    main_snippet_bounds,
    migrate_shared_state,
    read_shared_state,
    write_shared_state,
    written_with,
)

logger = logging.getLogger(__name__)

HAND_SPEED = "SPEED"
HAND_AMPLITUDE = "AMP"
HAND_CENTER = "CENTER"
FLICK_SECONDS = "FLICK_SECONDS"
CYCLE_SHAPE = "CYCLE_SHAPE"
LEARNED_ON = "LEARNED_ON"
ROBOT_HAND_OFF = "ROBOT_HAND_OFF"

_STARTUP_CLEARS_IT_BEFORE_THE_FUNESTRAS_LAUNCH = frozenset({"omni_paused"})
_A_KEYBOARD_SELECTION_ENDS_WITH_ITS_SESSION = frozenset({"active_funestra", "core_named_last"})
_A_FLICK_WAITED_FOR_IS_ASKED_OF_THIS_SESSIONS_GENAU = frozenset({"genau_waits_for"})

NOT_RESUMED = (
    _STARTUP_CLEARS_IT_BEFORE_THE_FUNESTRAS_LAUNCH
    | _A_KEYBOARD_SELECTION_ENDS_WITH_ITS_SESSION
    | _A_FLICK_WAITED_FOR_IS_ASKED_OF_THIS_SESSIONS_GENAU
    | frozenset({"origenerator_core_ready", "majority"})
)

RESUMED_FIELDS: tuple[str, ...] = tuple(
    field.name for field in fields(BridgeState) if field.name not in NOT_RESUMED
)


def playlist_opens_on(playlist_file: Path, video: str) -> bool:
    entries = read_playlist(playlist_file)
    return bool(entries) and same_file_to_windows(str(entries[0].path), video)


def empty_the_satellites_lists(playlist_files: Sequence[Path]) -> None:
    for playlist_file in playlist_files:
        write_playlist(playlist_file, [])
        playlist_file.with_name(f"{playlist_file.stem}.kept.tsv").unlink(missing_ok=True)


def drop_what_the_last_session_drew(status_files: Sequence[Path]) -> None:
    for status_file in status_files:
        Path(status_file).unlink(missing_ok=True)


def open_the_main_list(main_list: MainList, carried: BridgeState, *, state_file: Path,
                       on_screen: str) -> BridgeState:
    videos = main_list.write(MainListSettings.of(carried), on_screen=on_screen).videos
    if not videos:
        carried = MainListSettings(shuffle_seed=carried.main_shuffle_seed).into(carried)
        write_shared_state(state_file, carried)
        videos = main_list.write(MainListSettings.of(carried), on_screen=on_screen).videos
    logger.info("The Main Funestra opens on the video it was left on"
                if videos[:1] and same_file_to_windows(videos[0], on_screen)
                else "The Main Funestra opens at the top of its list")
    return carried


def _resend_a_lock_left_other_than_it_opens(
    command_file: Path, *, locked: bool, opens_locked: bool,
) -> None:
    if locked != opens_locked:
        append_command(Path(command_file), LOCK_ON if locked else LOCK_OFF)


def _cycles_to_the_shape_no_verb_names_outright(shape: str) -> list[str]:
    shapes = [kind.value for kind in WaveformShape]
    if shape not in shapes:
        return []
    opens_on = shapes.index(RobotHandState().shape.value)
    return [CYCLE_SHAPE] * ((shapes.index(shape) - opens_on) % len(shapes))


def resume_genau(genau_cmd_file: Path, carried: BridgeState) -> None:
    hand, advance = RobotHandState(), FlickAdvanceState()
    verbs = [f"{verb} {value}" for verb, value, opens_at in (
        (HAND_SPEED, carried.genau_speed, hand.speed),
        (HAND_AMPLITUDE, carried.genau_amplitude, hand.amplitude),
        (HAND_CENTER, carried.genau_center, hand.center),
        (FLICK_SECONDS, carried.genau_flick_seconds, advance.interval),
    ) if value != opens_at]
    verbs += _cycles_to_the_shape_no_verb_names_outright(carried.genau_shape)
    if carried.genau_robot_hand_off:
        verbs.append(ROBOT_HAND_OFF)
    elif carried.genau_learned:
        verbs.append(LEARNED_ON)
    if not carried.genau_locked:
        verbs.append(LOCK_OFF)
    for verb in verbs:
        append_command(Path(genau_cmd_file), verb)


def resume_main_lock(main_funestra_cmd_file: Path, *, locked: bool) -> None:
    _resend_a_lock_left_other_than_it_opens(
        main_funestra_cmd_file, locked=locked, opens_locked=BridgeState().main_locked)


def resume_main_fill(main_funestra_cmd_file: Path, *, fills_height: bool) -> None:
    if fills_height != BridgeState().main_fills_height:
        append_command(Path(main_funestra_cmd_file), set_fill_height(fills_height))


def resume_satellite_volumes(carried: BridgeState,
                             satellite_cmd_files: Mapping[FunTimeFunestra, Path]) -> None:
    opens_at = SatelliteState()
    for funestra, command_file in satellite_cmd_files.items():
        satellite = carried.satellite(funestra)
        if (satellite.volume, satellite.muted) != (opens_at.volume, opens_at.muted):
            append_command(Path(command_file), f"{SET_VOLUME} {satellite.volume} {int(satellite.muted)}")


def resume_rates(rates: Sequence[tuple[Path, float]]) -> None:
    for command_file, rate in rates:
        if rate != NORMAL_RATE:
            append_command(Path(command_file), set_speed(rate))


def resume_what_lives_in_a_funestra(
    carried: BridgeState,
    *,
    main_funestra_cmd_file: Path,
    satellite_cmd_files: Mapping[FunTimeFunestra, Path],
    genau_cmd_file: Path,
) -> None:
    resume_rates([(main_funestra_cmd_file, carried.main_speed)])
    resume_main_lock(main_funestra_cmd_file, locked=carried.main_locked)
    resume_main_fill(main_funestra_cmd_file, fills_height=carried.main_fills_height)
    resume_satellite_volumes(carried, satellite_cmd_files)
    resume_genau(genau_cmd_file, carried)


def resume_main_snippet(main_funestra_cmd_file: Path, carried: BridgeState,
                     playlist_file: Path) -> None:
    in_ms, out_ms = main_snippet_bounds(carried)
    had_a_snippet = out_ms > in_ms
    if had_a_snippet and playlist_opens_on(playlist_file, carried.main_snippet_video):
        append_command(Path(main_funestra_cmd_file),
                       f"{SET_SNIPPET} {in_ms} {out_ms}")


_OSR2_CONTROLS = (OSR2_DRIVING, OSR2_PARKED, OSR2_RETRACTED)


NOTHING_REPORTED = FunestraReports()


_RETIRED_MIC_OFF_FLAG = "mic_off.flag"


def _the_mic_was_left_off(state_dir: Path) -> bool:
    flag = state_dir / _RETIRED_MIC_OFF_FLAG
    was_off = read_flag(flag, default=False)
    flag.unlink(missing_ok=True)
    return was_off


def resume_shared_state(state_file: Path, *,
                        last_reported: FunestraReports = NOTHING_REPORTED) -> BridgeState:
    migrate_shared_state(state_file)
    previous = read_shared_state(state_file)
    if previous is not None:
        if not written_with(state_file, "mic_muted"):
            previous = replace(previous, mic_muted=_the_mic_was_left_off(Path(state_file).parent))
        previous = with_what_the_funestras_report(previous, last_reported)
    if previous is None:
        state = BridgeState(main_shuffle_seed=new_shuffle_seed())
    else:
        state = BridgeState(**{field: getattr(previous, field) for field in RESUMED_FIELDS})
    if state.osr2_control not in _OSR2_CONTROLS:
        state = replace(state, osr2_control=OSR2_PARKED)
    write_shared_state(state_file, state)
    return state
