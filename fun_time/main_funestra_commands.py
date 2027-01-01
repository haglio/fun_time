from __future__ import annotations

import logging
from functools import partial
from pathlib import Path

from funestra.funestra_verbs import (
    JUMP_TO_FUNSCRIPT,
    LOCK_OFF,
    LOCK_ON,
    NEXT,
    PREV,
    SEEK_BACK,
    SEEK_FWD,
    TOGGLE_LOCK,
    TRASH,
    play_file,
)
from funestra.his_command import tell_a_funestra
from funestra.hud_controls import why_it_cannot_step
from funestra.hud_kinds import VIDEO
from funestra.main_hud import kino_shows

from main_funestra.controls import END_THE_LOOP
from main_funestra.snippet_verbs import RECORD_DOWN, RECORD_TAP, RECORD_UP

from .bridge_records import (
    IN_GENAU_MODE,
    OUTSIDE_VR,
    BridgeConfig,
    Handler,
    Op,
    Result,
    Route,
    WindowOp,
    ignored,
)
from .command_value import FUNESTRA_SOURCES, Command
from .event_log import SOURCE_MAIN
from .fun_time_funestras import FunTimeFunestra
from .funestra_status import read_main_funestra_status
from .hosted_contract import written_for_the_hosted_app
from .lock import SENT_TO_TRASH, UNFAVORITED, unfavorited
from .mode_plan import MAIN_GENAU_MODE
from .modes import same_file_to_windows, scripted_item
from .origenerator_trash import trash_file_line
from .origenerators_column import (
    MAIN_NAV_HOLD,
    MAIN_NAV_PLAY,
    ColumnOnScreen,
    ask_origenerator_to,
    column_on_screen,
    hold_what_the_list_plays,
    play_and_hold,
)
from .osr2_commands import FUNSCRIPT_MOVES, skip_ahead_refused
from .shared_state import BridgeState
from .vr_main_funestra_verbs import AIMED_AT_A_VIDEO, VR_MAIN_FUNESTRA_VERBS

logger = logging.getLogger(__name__)


PLAYHEAD_ACTS = {
    "nudge_prev": SEEK_BACK,
    "nudge_next": SEEK_FWD,
}


MAIN_FUNESTRA_CMD_MAP = {
    "main_funestra_record_down": "RECORD_DOWN",
    "main_funestra_record_up": "RECORD_UP",
    "main_funestra_record_tap": "RECORD_TAP",
    "main_funestra_snippet_cancel": "SNIPPET_CANCEL",
    "main_funestra_cycle_version": "CYCLE_VERSION",
    "main_funestra_cycle_version_back": "CYCLE_VERSION_BACK",
    "main_funestra_compilation": "PLAY_COMPILATION",
    "main_funestra_end_compilation": END_THE_LOOP,
    "main_funestra_full_vid": "PLAY_FULL_VID",
    "main_funestra_clip_jump": "PLAY_CLIP_JUMP",
    **{f"main_funestra_{act}": verb for act, verb in FUNSCRIPT_MOVES.items()},
}


LOOP_THE_COLUMN = "PLAY_FAMILY"


MAIN_LOCK_COMMANDS = {
    "main_lock": TOGGLE_LOCK,
    "main_lock_on": LOCK_ON,
    "main_lock_off": LOCK_OFF,
}


_PLAYHEAD_COMMANDS: dict[str, str] = {
    f"{FunTimeFunestra.MAIN.label}_{act}": verb for act, verb in PLAYHEAD_ACTS.items()
}


def step_refused(funestra: FunTimeFunestra, verb: str, config: BridgeConfig) -> list[WindowOp]:
    status = config.scripted_status(funestra, as_its_file_says_now=True)
    cannot = why_it_cannot_step(verb, status, VIDEO)
    if cannot is None:
        return []
    return [WindowOp(op="message", key=cannot.capitalize(),
                     source=FUNESTRA_SOURCES[funestra], level=logging.WARNING)]


def refused_on_a_satellite(funestra: FunTimeFunestra, act: str, state: BridgeState,
                           config: BridgeConfig) -> list[WindowOp]:
    if FUNSCRIPT_MOVES.get(act) == JUMP_TO_FUNSCRIPT:
        return skip_ahead_refused(funestra, state)
    verb = PLAYHEAD_ACTS.get(act)
    return step_refused(funestra, verb, config) if verb else []


def _step_through(verb: str, state: BridgeState, config: BridgeConfig,
                  _target_path: str) -> tuple[BridgeState, list[WindowOp]]:
    if refused := step_refused(FunTimeFunestra.MAIN, verb, config):
        return state, refused
    tell_a_funestra(config.main_funestra.cmd_file, verb)
    return state, []


def _kinos_list_is_on_screen(state: BridgeState, config: BridgeConfig) -> bool:
    if kino_shows(state.main_mode):
        return True
    column = column_on_screen(state, config)
    return column is not None and column.kinos_list_is_on_it


def _cmd_file_of_whatever_is_on_the_main_screen(state: BridgeState, config: BridgeConfig) -> Path:
    kinos = _kinos_list_is_on_screen(state, config)
    return config.main_funestra.cmd_file if kinos else config.genau.cmd_file


def _locked_as_whatever_is_on_the_main_screen_reports(state: BridgeState, config: BridgeConfig) -> bool:
    if _kinos_list_is_on_screen(state, config):
        return read_main_funestra_status(config.main_funestra.status_file).locked
    return config.genau_status().locked


def _forward_to_whatever_is_on_the_main_funestra(
    verb: str, state: BridgeState, config: BridgeConfig, _target_path: str,
) -> tuple[BridgeState, list[WindowOp]]:
    tell_a_funestra(_cmd_file_of_whatever_is_on_the_main_screen(state, config), verb)
    return state, []


def _step_the_list(verb: str, state: BridgeState, config: BridgeConfig, target_path: str) -> Result:
    column = column_on_screen(state, config)
    if column is not None and column.kinos_list_is_on_it:
        tell_a_funestra(config.main_funestra.cmd_file, LOCK_OFF)
    return _forward_to_whatever_is_on_the_main_funestra(verb, state, config, target_path)


def _forward_to_main_funestra_on_screen(verb: str, state: BridgeState, config: BridgeConfig,
                              _target_path: str) -> tuple[BridgeState, list[WindowOp]]:
    if not kino_shows(state.main_mode):
        return ignored(state, IN_GENAU_MODE)
    tell_a_funestra(config.main_funestra.cmd_file, verb)
    return state, []


_MARKED_WHERE_THE_PLAYHEAD_WAS = frozenset({RECORD_DOWN, RECORD_UP, RECORD_TAP})


def _mark_where_the_playhead_was(verb: str, command: Command, state: BridgeState,
                                 config: BridgeConfig, target_path: str) -> Result:
    pressed = verb if command.given_at is None else f"{verb} {command.given_at:.3f}"
    return _forward_to_main_funestra_on_screen(pressed, state, config, target_path)


def _skip_ahead_on_the_main_funestra(state: BridgeState, config: BridgeConfig,
                                     target_path: str) -> tuple[BridgeState, list[WindowOp]]:
    if kino_shows(state.main_mode) and (refused := skip_ahead_refused(FunTimeFunestra.MAIN, state)):
        return state, refused
    return _forward_to_main_funestra_on_screen(
        MAIN_FUNESTRA_CMD_MAP["main_funestra_funscript_jump"], state, config, target_path)


def _forward_to_the_vr_main_funestra(verb: str, state: BridgeState, config: BridgeConfig,
                                   target_path: str) -> tuple[BridgeState, list[WindowOp]]:
    if not config.vr_main_funestra:
        return ignored(state, OUTSIDE_VR)
    aimed = verb in AIMED_AT_A_VIDEO and target_path
    tell_a_funestra(config.main_funestra.cmd_file, f"{verb} {target_path}" if aimed else verb)
    return state, []


def _main_lock(verb: str, state: BridgeState, config: BridgeConfig,
               target_path: str) -> tuple[BridgeState, list[WindowOp]]:
    if kino_shows(state.main_mode) and _gone_from_kinos_screen(target_path, config):
        if verb == LOCK_OFF:
            return state, []
        tell_a_funestra(config.main_funestra.cmd_file,
                       play_file(scripted_item(target_path, config.regen_metadata_root)))
        verb = LOCK_ON
    holds = verb == LOCK_ON or (
        verb == TOGGLE_LOCK and not _locked_as_whatever_is_on_the_main_screen_reports(state, config))
    column = column_on_screen(state, config)
    if holds and column is not None and column.kinos_list_is_on_it:
        return state, hold_what_the_list_plays(state.main_mode, config)
    tell_a_funestra(_cmd_file_of_whatever_is_on_the_main_screen(state, config), verb)
    if holds:
        return state, [WindowOp(op=Op.FOLLOW_THE_LOCK, key=state.main_mode)]
    return state, []


def _play_from_the_nav_map(command: Command, state: BridgeState, config: BridgeConfig,
                           _target_path: str) -> tuple[BridgeState, list[WindowOp]]:
    if not command.argument:
        return state, []
    column = column_on_screen(state, config)
    if column is not None:
        _play_from_origenerators_map(command.argument, column, config)
        return state, []
    tell_a_funestra(_cmd_file_of_whatever_is_on_the_main_screen(state, config),
                    play_file(scripted_item(command.argument, config.regen_metadata_root)))
    return state, []


def _play_from_origenerators_map(path: str, column: ColumnOnScreen, config: BridgeConfig) -> None:
    tell_a_funestra(config.main_funestra.cmd_file, LOCK_OFF)
    item = column.item_at(path)
    if item is None:
        ask_origenerator_to(MAIN_NAV_PLAY, path, config)
    else:
        tell_a_funestra(config.main_funestra.cmd_file, play_file(item))


def _loop_the_column(state: BridgeState, config: BridgeConfig, target_path: str) -> Result:
    column = column_on_screen(state, config)
    if column is None:
        return _forward_to_main_funestra_on_screen(LOOP_THE_COLUMN, state, config, target_path)
    if not column.kinos_list_is_on_it:
        tell_a_funestra(config.main_funestra.cmd_file, play_file(column.on_screen))
    tell_a_funestra(config.main_funestra.cmd_file, LOOP_THE_COLUMN)
    tell_a_funestra(config.main_funestra.cmd_file, LOCK_OFF)
    return state, []


def _end_the_loop(state: BridgeState, config: BridgeConfig, target_path: str) -> Result:
    if column_on_screen(state, config) is None:
        return _forward_to_main_funestra_on_screen(END_THE_LOOP, state, config, target_path)
    tell_a_funestra(config.main_funestra.cmd_file, END_THE_LOOP)
    return state, []


def _hold_from_the_nav_map(command: Command, state: BridgeState, config: BridgeConfig,
                           target_path: str) -> tuple[BridgeState, list[WindowOp]]:
    column = column_on_screen(state, config)
    if column is None:
        state, _played = _play_from_the_nav_map(command, state, config, target_path)
        return _main_lock(LOCK_ON, state, config, "")
    pressed = column.item_at(command.argument)
    if pressed is None:
        ask_origenerator_to(MAIN_NAV_HOLD, command.argument, config)
        return state, []
    return state, play_and_hold(pressed, config)


def _gone_from_kinos_screen(target_path: str, config: BridgeConfig) -> bool:
    on_screen = read_main_funestra_status(config.main_funestra.status_file).video
    return bool(target_path) and bool(on_screen) and not same_file_to_windows(target_path, on_screen)


def _save_video(state: BridgeState, _config: BridgeConfig,
               _target_path: str) -> tuple[BridgeState, list[WindowOp]]:
    if state.main_mode == MAIN_GENAU_MODE:
        return ignored(state, IN_GENAU_MODE)
    return state, [WindowOp(op="save_clip")]


def _trash_kinos_video(state: BridgeState, config: BridgeConfig,
                       target_path: str) -> tuple[BridgeState, list[WindowOp]]:
    if not kino_shows(state.main_mode):
        return ignored(state, IN_GENAU_MODE)
    status = read_main_funestra_status(config.main_funestra.status_file)
    video = target_path or status.video
    if not video:
        return state, []
    on_screen = same_file_to_windows(video, status.video)
    if on_screen and status.locked:
        tell_a_funestra(config.main_funestra.cmd_file, LOCK_OFF)
    if unfavorited(video, config):
        if on_screen:
            tell_a_funestra(config.main_funestra.cmd_file, NEXT)
        return state, [WindowOp(op="message", key=UNFAVORITED, source=SOURCE_MAIN)]
    tell_a_funestra(config.main_funestra.cmd_file, f"{TRASH} {video}")
    written_for_the_hosted_app([trash_file_line(video)], config)
    return state, [WindowOp(op="message", key=SENT_TO_TRASH, source=SOURCE_MAIN)]


_MAIN_TRANSPORT = {"main_prev": PREV, "main_next": NEXT}

SKIP_AHEAD = "main_funestra_funscript_jump"

HANDLERS: dict[str, Handler] = {
    **{cmd: partial(_step_through, verb) for cmd, verb in _PLAYHEAD_COMMANDS.items()},
    **{cmd: partial(_step_the_list, verb)
       for cmd, verb in _MAIN_TRANSPORT.items()},
    **{cmd: partial(_main_lock, verb) for cmd, verb in MAIN_LOCK_COMMANDS.items()},
    **{cmd: partial(_forward_to_the_vr_main_funestra, verb)
       for cmd, verb in VR_MAIN_FUNESTRA_VERBS.items()},
    **{cmd: partial(_forward_to_main_funestra_on_screen, verb)
       for cmd, verb in MAIN_FUNESTRA_CMD_MAP.items()
       if cmd != SKIP_AHEAD and verb not in _MARKED_WHERE_THE_PLAYHEAD_WAS},
    SKIP_AHEAD: _skip_ahead_on_the_main_funestra,
    "main_seed_loop": partial(_forward_to_main_funestra_on_screen, "PLAY_COMPILATION"),
    "main_action_loop": _loop_the_column,
    "main_no_loop": _end_the_loop,
    "genaumacher_save": _save_video,
    "main_trash": _trash_kinos_video,
}

VALUED: dict[str, Route] = {
    cmd: partial(_mark_where_the_playhead_was, verb)
    for cmd, verb in MAIN_FUNESTRA_CMD_MAP.items() if verb in _MARKED_WHERE_THE_PLAYHEAD_WAS} | {
    "main_play_video": _play_from_the_nav_map,
    "main_lock_video": _hold_from_the_nav_map,
}
