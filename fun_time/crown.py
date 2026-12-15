from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from enum import StrEnum
from functools import partial
from typing import TYPE_CHECKING

from funestra.funestra_verbs import set_fill_height
from funestra.his_command import tell_a_funestra
from funestra.hud_kinds import FILL_HEIGHT_COMMAND, crown_command
from funestra.main_hud import kino_shows

if TYPE_CHECKING:
    from funestra.genau_status import GenauStatus

    from .bridge_records import BridgeConfig, WindowOp
    from .fun_time_windows import FunTimeWindows
    from .funestra_status import MainFunestraStatus
    from .shared_state import BridgeState
    from .window_layout import SecondaryMonitorRects

class Crown(StrEnum):
    MAIN = "main"
    PORTRAIT = "portrait"

    @property
    def command(self) -> str:
        return crown_command(self)

    @property
    def other(self) -> Crown:
        return Crown.PORTRAIT if self is Crown.MAIN else Crown.MAIN


CROWNS = {crown.command: crown for crown in Crown}


def majority(crowned: Crown, *, main_portrait: bool | None, held: Crown,
             fills_height: bool = False) -> Crown:
    if crowned is Crown.PORTRAIT:
        return Crown.PORTRAIT
    if fills_height:
        return Crown.MAIN
    if main_portrait is None:
        return held
    return Crown.MAIN if main_portrait else Crown.PORTRAIT


def majority_now(state: BridgeState, main_funestra_status: Callable[[], MainFunestraStatus],
                 genau_status: Callable[[], GenauStatus]) -> Crown:
    if kino_shows(state.main_mode):
        main_portrait = main_funestra_status().portrait
    else:
        main_portrait = genau_status().portrait
    return majority(state.crowned, main_portrait=main_portrait, held=state.majority,
                    fills_height=state.main_fills_height)


class Seating:
    def __init__(self, rects: Callable[..., SecondaryMonitorRects] | None, *,
                 main_funestra_status: Callable[[], MainFunestraStatus],
                 genau_status: Callable[[], GenauStatus]) -> None:
        self._rects = rects
        self._main_funestra_status = main_funestra_status
        self._genau_status = genau_status

    def seat(self, state: BridgeState, windows: FunTimeWindows) -> BridgeState:
        if self._rects is None:
            return state
        most = majority_now(state, self._main_funestra_status, self._genau_status)
        windows.seat(self._rects(majority=most))
        return state if most is state.majority else replace(state, majority=most)


def _filling_the_height(state: BridgeState, config: BridgeConfig, fills: bool) -> BridgeState:
    if fills != state.main_fills_height:
        tell_a_funestra(config.main_funestra.cmd_file, set_fill_height(fills))
    return replace(state, main_fills_height=fills)


def crowned(pressed: Crown, state: BridgeState, config: BridgeConfig,
           _target_path: str) -> tuple[BridgeState, list[WindowOp]]:
    crown = pressed.other if pressed is state.crowned else pressed
    fills = state.main_fills_height and crown is Crown.MAIN
    return replace(_filling_the_height(state, config, fills), crowned=crown), []


def fill_the_main_funestras_height(state: BridgeState, config: BridgeConfig,
                                   _target_path: str) -> tuple[BridgeState, list[WindowOp]]:
    fills = not state.main_fills_height
    return replace(_filling_the_height(state, config, fills),
                   crowned=Crown.MAIN if fills else state.crowned), []


HANDLERS = {**{command: partial(crowned, crown) for command, crown in CROWNS.items()},
            FILL_HEIGHT_COMMAND: fill_the_main_funestras_height}
