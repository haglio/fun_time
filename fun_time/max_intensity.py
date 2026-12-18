from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from funestra.drive_layout import MAX_INTENSITY
from funestra.his_command import tell_the_max_intensity
from funestra.robot_hand import max_intensity_said, within_full_intensity

from .bridge_records import BridgeConfig, Route, WindowOp
from .command_value import Command
from .event_log import SOURCE_MAIN

if TYPE_CHECKING:
    from .shared_state import BridgeState



def funestras_that_can_drive_the_osr2(config) -> tuple[Path, ...]:
    return (config.genau.cmd_file,
            *(funestra.cmd_file for funestra in config.funestras.values()))


def set_max_intensity(command: Command, state: BridgeState, config: BridgeConfig,
                      _target_path: str) -> tuple[BridgeState, list[WindowOp]]:
    max_intensity = within_full_intensity(int(command.argument))
    tell_the_max_intensity(funestras_that_can_drive_the_osr2(config), max_intensity)
    return (replace(state, max_intensity=max_intensity),
            [WindowOp(op="message", key=max_intensity_said(max_intensity), source=SOURCE_MAIN)])


VALUED: dict[str, Route] = {MAX_INTENSITY: set_max_intensity}
