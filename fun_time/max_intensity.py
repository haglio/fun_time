from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from funestra.drive_layout import MAX_INTENSITY
from funestra.funestra_verbs import SET_MAX_INTENSITY
from funestra.his_command import tell_a_funestra
from funestra.robot_hand import within_full_intensity

from .bridge_records import BridgeConfig, Route, WindowOp
from .command_value import Command
from .event_log import SOURCE_MAIN

if TYPE_CHECKING:
    from .shared_state import BridgeState



def funestras_that_can_drive_the_osr2(config) -> tuple[Path, ...]:
    return (config.genau.cmd_file,
            *(funestra.cmd_file for funestra in config.funestras.values()))


def publish_max_intensity(command_files: Iterable[Path], *, max_intensity: int) -> None:
    verb = f"{SET_MAX_INTENSITY} {max_intensity}"
    for command_file in command_files:
        tell_a_funestra(command_file, verb)


def set_max_intensity(command: Command, state: BridgeState, config: BridgeConfig,
                      _target_path: str) -> tuple[BridgeState, list[WindowOp]]:
    max_intensity = within_full_intensity(int(command.argument))
    publish_max_intensity(funestras_that_can_drive_the_osr2(config), max_intensity=max_intensity)
    return (replace(state, max_intensity=max_intensity),
            [WindowOp(op="message", key=f"Max intensity {max_intensity}%", source=SOURCE_MAIN)])


VALUED: dict[str, Route] = {MAX_INTENSITY: set_max_intensity}
