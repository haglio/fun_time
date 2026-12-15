from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from app_support.folder_news import FolderNews
from funestra.funestra_verbs import play_next
from funestra.his_command import tell_a_funestra
from funestra.main_hud import kino_shows

from .arrivals import LOOKS_APART_S, Arrivals, LooksWhenTold
from .bridge_records import BridgeConfig
from .funestra_status import read_main_funestra_status
from .main_list import MainListSettings
from .modes import kinos_videos, scripted_item, source_roots
from .shared_state import BridgeState


@dataclass(frozen=True)
class _TheMainFunestra:
    config: BridgeConfig
    state: BridgeState
    name: str = "the Main Funestra"

    def in_latest(self) -> bool:
        return self.state.main_latest

    def plays_its_own_list(self) -> bool:
        return (kino_shows(self.state.main_mode)
                and not read_main_funestra_status(self.config.main_funestra.status_file).compilation)

    def lets_through(self, paths: list[str]) -> list[str]:
        return self.config.main_list.lets_through(paths, MainListSettings.of(self.state))

    def put_up_next(self, path: str) -> None:
        tell_a_funestra(self.config.main_funestra.cmd_file,
                       play_next(scripted_item(path, self.config.regen_metadata_root)))


class LatestArrivals:
    def __init__(self, config: BridgeConfig, *,
                 list_library: Callable[[], list[str]] | None = None,
                 looks_apart_s: float = LOOKS_APART_S) -> None:
        self._config = config
        self._main = Arrivals(list_library or (lambda: kinos_videos(source_roots(config.main_sources))))
        self._latest: bool | None = None
        self.looks = LooksWhenTold(
            self.look, lambda tell: FolderNews(source_roots(config.main_sources), on_change=tell),
            apart_s=looks_apart_s)

    def look(self) -> None:
        if self._latest is not False:
            self._main.look()

    def deliver(self, state: BridgeState) -> None:
        turned_on = state.main_latest and self._latest is False
        self._latest = state.main_latest
        if turned_on:
            self.looks.tell()
        if not state.main_latest:
            self._main.forget()
            return
        self._main.hand_to(_TheMainFunestra(self._config, state))
