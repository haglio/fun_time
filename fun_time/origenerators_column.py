from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

from funestra.funestra_verbs import LOCK_ON, play_file
from funestra.his_command import tell_a_funestra
from funestra.modes import MainMode
from funestra.playlist import PlaylistItem, read_playlist

from main_funestra.clip_jumps import COLUMN_LOOP
from main_funestra.controls import ORIGENERATORS_COLUMN

from .bridge_records import BridgeConfig, Op, Result, Route, WindowOp
from .command_value import Command
from .hosted_contract import written_for_the_hosted_app
from .modes import same_file_to_windows
from .shared_state import BridgeState

MAIN_NAV_MAP = "main_nav_map"
MAIN_NAV_PLAY = "MAIN_NAV_PLAY"
MAIN_NAV_HOLD = "MAIN_NAV_HOLD"

END_THE_LOOP = "END_COMPILATION"


def _take_the_map(command: Command, state: BridgeState, config: BridgeConfig,
                  _target_path: str) -> Result:
    nav_map, _, column = command.argument.partition("|")
    tell_a_funestra(config.main_funestra.cmd_file, f"{ORIGENERATORS_COLUMN} {column}")
    return replace(state, origenerators_map=nav_map, origenerators_column=column), []


@dataclass(frozen=True)
class ColumnOnScreen:
    on_screen: PlaylistItem
    items: tuple[PlaylistItem, ...]
    kinos_list_is_on_it: bool
    loops: bool

    @property
    def is_all_genaus(self) -> bool:
        return all(item.in_genau for item in self.items)

    def item_at(self, path: str) -> PlaylistItem | None:
        return _item_in(self.items, path)


def _item_in(items: tuple[PlaylistItem, ...], path: str) -> PlaylistItem | None:
    return next((item for item in items if same_file_to_windows(str(item.path), path)), None)


def column_on_screen(state: BridgeState, config: BridgeConfig) -> ColumnOnScreen | None:
    if not state.origenerators_column:
        return None
    items = tuple(read_playlist(Path(state.origenerators_column)))
    main = config.main_funestra_status(as_its_file_says_now=True)
    on_screen = _item_in(items, main.on_screen)
    if on_screen is None:
        return None
    return ColumnOnScreen(on_screen, items, same_file_to_windows(main.video, main.on_screen),
                          loops=main.loop == COLUMN_LOOP)


def leave_kino_a_list_with_something_to_show(state: BridgeState, config: BridgeConfig) -> None:
    column = column_on_screen(state, config)
    if column is not None and column.loops and column.is_all_genaus:
        tell_a_funestra(config.main_funestra.cmd_file, END_THE_LOOP)


def play_and_hold(item: PlaylistItem, config: BridgeConfig) -> list[WindowOp]:
    for verb in (play_file(item), LOCK_ON):
        tell_a_funestra(config.main_funestra.cmd_file, verb)
    return [WindowOp(op=Op.FOLLOW_THE_LOCK, key=MainMode.GENAU if item.in_genau else MainMode.KINO)]


def ask_origenerator_to(verb: str, path: str, config: BridgeConfig) -> None:
    written_for_the_hosted_app([f"{verb}|{path}"], config)


VALUED: dict[str, Route] = {MAIN_NAV_MAP: _take_the_map}
