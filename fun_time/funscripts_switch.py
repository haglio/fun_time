from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from funestra.funscripts_verb import SET_FUNSCRIPTS_ON
from funestra.his_command import tell_a_funestra
from funestra.main_hud import FUNSCRIPTS_ON_OFF
from funestra.said_to_either_app import FUNSCRIPTS_OFF, FUNSCRIPTS_ON

from .bridge_records import BridgeConfig, Handler, WindowOp
from .event_log import SOURCE_MAIN

if TYPE_CHECKING:
    from .shared_state import BridgeState


def funestras_that_play_funscripts(config: BridgeConfig) -> tuple[Path, ...]:
    return tuple(funestra.cmd_file for funestra in config.funestras.values())


def publish_funscripts_on(command_files: Iterable[Path], *, on: bool) -> None:
    for command_file in command_files:
        tell_a_funestra(command_file, f"{SET_FUNSCRIPTS_ON} {int(on)}")


def _turned(state: BridgeState, config: BridgeConfig, *,
            on: bool) -> tuple[BridgeState, list[WindowOp]]:
    publish_funscripts_on(funestras_that_play_funscripts(config), on=on)
    return (replace(state, funscripts_on=on),
            [WindowOp(op="message", key=f"FunScripts {'on' if on else 'off'}", source=SOURCE_MAIN)])


HANDLERS: dict[str, Handler] = {
    FUNSCRIPTS_ON_OFF: lambda state, config, _target_path: _turned(
        state, config, on=not state.funscripts_on),
    FUNSCRIPTS_ON: lambda state, config, _target_path: _turned(state, config, on=True),
    FUNSCRIPTS_OFF: lambda state, config, _target_path: _turned(state, config, on=False),
}
