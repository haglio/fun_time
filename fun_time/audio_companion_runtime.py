from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app_support.bell import ListeningBell


class _Rung:
    def __init__(self, path: Path, on_heard: Callable[[], None]) -> None:
        self._rang = threading.Event()
        self._rang.set()

        def heard() -> None:
            self._rang.set()
            on_heard()

        self._bell = ListeningBell(path, on_ring=heard)

    def taken(self) -> bool:
        rang = self._rang.is_set()
        self._rang.clear()
        return rang

    def close(self) -> None:
        self._bell.close()


@dataclass
class AudioCompanionRuntime:
    sock: Any
    controller: Any
    mode_file: Path
    read_mode_active: Callable[[Path], bool]
    paused_file: Path
    read_paused_state: Callable[[Path], bool]
    volume_file: Path
    read_volume: Callable[[Path], int]
    on_heard: Callable[[], None] = lambda: None
    _rungs: dict[Path, _Rung] = field(init=False, default_factory=dict)

    def __post_init__(self) -> None:
        self._rungs = {path: _Rung(path, self.on_heard)
                       for path in (self.mode_file, self.paused_file, self.volume_file)}

    def receive_udp_line(self) -> str:
        try:
            data, _addr = self.sock.recvfrom(4096)
        except TimeoutError:
            return ""
        return data.decode("utf-8", errors="replace").strip()

    def process_iteration(self) -> None:
        line = self.receive_udp_line()
        self.read_the_files()
        if line:
            self.controller.handle_udp_line(line)

    def read_the_files(self) -> None:
        if self._rungs[self.mode_file].taken():
            self.controller.set_mode_active(self.read_mode_active(self.mode_file))
        if self._rungs[self.paused_file].taken():
            self.controller.set_manual_paused(self.read_paused_state(self.paused_file))
        if self._rungs[self.volume_file].taken():
            self.controller.set_volume(self.read_volume(self.volume_file))

    def run_forever(self) -> None:
        self.read_the_files()
        while True:
            self.process_iteration()

    def close(self) -> None:
        for rung in self._rungs.values():
            rung.close()
        self.sock.close()
