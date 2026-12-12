from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from functools import partial

from funestra.hud_place import HudPlace
from funestra.hud_placement import HudCorner

from .bridge_records import BridgeConfig, Handler, Result, Route, SatelliteHandler, WindowOp
from .command_value import Command
from .fun_time_funestras import FunTimeFunestra
from .hosted_contract import written_for_the_hosted_app
from .shared_state import BridgeState

type _Change = Callable[[HudPlace, bool], HudPlace]


def _moved(direction: str, place: HudPlace, in_vr: bool) -> HudPlace:
    return place.moved(direction, in_vr=in_vr)


def _put_in(corner: HudCorner, place: HudPlace, in_vr: bool) -> HudPlace:
    return place.put_in(corner, in_vr=in_vr)


def _opened_at(word: str, place: HudPlace, in_vr: bool) -> HudPlace:
    return place.opened_at(word, in_vr=in_vr)


def _minimized(minimized: bool, place: HudPlace, _in_vr: bool) -> HudPlace:
    return replace(place, minimized=minimized)


_CHANGES: dict[str, _Change] = {
    "hud_minimize": partial(_minimized, True),
    "hud_restore": partial(_minimized, False),
    **{f"hud_{direction}": partial(_moved, direction)
       for direction in ("left", "right", "up", "down")},
    **{f"hud_{corner}": partial(_put_in, corner) for corner in HudCorner},
}


def _main_hud(change: _Change, state: BridgeState, config: BridgeConfig,
              _target_path: str = "") -> Result:
    return replace(state, main_hud=change(state.main_hud, config.vr_main_funestra)), []


def _satellite_hud(change: _Change, funestra: FunTimeFunestra, state: BridgeState,
                   config: BridgeConfig, _target_path: str = "") -> Result:
    place = change(state.satellite(funestra).hud, config.vr_main_funestra)
    written_for_the_hosted_app([f"{funestra.label}_{fact}" for fact in place.facts()], config)
    return state.with_satellite(funestra, hud=place), []


def _main_hud_restored_at(command: Command, state: BridgeState, config: BridgeConfig,
                          _target_path: str) -> Result:
    return _main_hud(partial(_opened_at, command.argument), state, config)


def _satellite_hud_restored_at(command: Command, state: BridgeState, config: BridgeConfig,
                               _target_path: str) -> Result:
    return _satellite_hud(partial(_opened_at, command.argument), command.satellite, state, config)


def _parked(window_name: str, state: BridgeState, _config: BridgeConfig,
            _target_path: str) -> Result:
    return state, [WindowOp(op="minimize_window", key=window_name)]


def _parked_satellite(funestra: FunTimeFunestra, state: BridgeState, config: BridgeConfig,
                      target_path: str) -> Result:
    return _parked(funestra.label, state, config, target_path)


HANDLERS: dict[str, Handler] = {
    "main_minimize": partial(_parked, "main_funestra"),
    **{f"main_{action}": partial(_main_hud, change) for action, change in _CHANGES.items()},
}

VALUED: dict[str, Route] = {"main_hud_restore_at": _main_hud_restored_at}

SATELLITE_ACTIONS: dict[str, SatelliteHandler] = {
    "minimize": _parked_satellite,
    **{action: partial(_satellite_hud, change) for action, change in _CHANGES.items()},
}

SATELLITE_VALUED: dict[str, Route] = {"hud_restore_at": _satellite_hud_restored_at}
