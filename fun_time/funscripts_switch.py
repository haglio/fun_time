from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from funestra.funestra_verbs import SET_FUNSCRIPTS_ON
from funestra.his_command import tell_a_funestra
from funestra.main_hud import FUNSCRIPTS_ON_OFF

from .bridge_records import BridgeConfig, Handler, WindowOp
from .event_log import SOURCE_MAIN

if TYPE_CHECKING:
    from .shared_state import BridgeState


def funestras_that_play_funscripts(config: BridgeConfig) -> tuple[Path, ...]:
    return tuple(funestra.cmd_file for funestra in config.funestras.values())


def publish_funscripts_on(command_files: Iterable[Path], *, on: bool) -> None:
    for command_file in command_files:
        tell_a_funestra(command_file, f"{SET_FUNSCRIPTS_ON} {int(on)}")


def turn_funscripts_on_or_off(state: BridgeState, config: BridgeConfig,
                              _target_path: str) -> tuple[BridgeState, list[WindowOp]]:
    on = not state.funscripts_on
    publish_funscripts_on(funestras_that_play_funscripts(config), on=on)
    return (replace(state, funscripts_on=on),
            [WindowOp(op="message", key=f"FunScripts {'on' if on else 'off'}", source=SOURCE_MAIN)])


HANDLERS: dict[str, Handler] = {FUNSCRIPTS_ON_OFF: turn_funscripts_on_or_off}
