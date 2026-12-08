from __future__ import annotations

from collections.abc import Callable, Iterable

from funestra.funestra_verbs import set_speed
from funestra.his_command import tell_a_funestra

from .config import FunestraChannel
from .funestra_status import MainFunestraStatus


class SatelliteSpeeds:
    def __init__(self, *, main_funestra_status: Callable[[], MainFunestraStatus],
                 satellites: Iterable[FunestraChannel]) -> None:
        self._main_funestra_status = main_funestra_status
        self._satellite_cmd_files = tuple(satellite.cmd_file for satellite in satellites)
        self._last_rate: float | None = None

    def take_the_main_funestras_rate(self) -> None:
        last, self._last_rate = self._last_rate, self._main_funestra_status().speed
        if last is None or self._last_rate == last:
            return
        for cmd_file in self._satellite_cmd_files:
            tell_a_funestra(cmd_file, set_speed(self._last_rate))
