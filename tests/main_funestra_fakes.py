from __future__ import annotations

from pathlib import Path

from funestra.playlist import PlaylistItem


class PlaylistMovesWithRestartsCounted:
    def __init__(self, current: Path, playlist: list[Path]) -> None:
        self.current_video = current
        self.playlist = list(playlist)
        self.replaced: list[list[PlaylistItem]] = []
        self.restarts = 0

    @property
    def playlist_length(self) -> int:
        return len(self.playlist)

    def take_the_list(self, items) -> None:
        self._take(items)
        if self.current_video not in self.playlist:
            self._restart_on_the_first()

    def _take(self, items) -> None:
        self.replaced.append(items)
        self.playlist = [item.path for item in items]

    def _restart_on_the_first(self) -> None:
        self.restarts += 1
        self.current_video = self.playlist[0]
