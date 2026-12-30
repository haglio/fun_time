from __future__ import annotations

import logging
from pathlib import Path

from funestra.modes import MessageLevel
from funestra.playlist import PlaylistItem

from .nav_map import KinoNavMap, kino_nav_map

logger = logging.getLogger(__name__)

ROW_LOOP = "seed"
COLUMN_LOOP = "action"


class ClipJumps:
    def __init__(self, nav, playback, funscripts: dict[Path, Path | None], messages) -> None:
        self._nav = nav
        self._playback = playback
        self._funscripts = funscripts
        self._messages = messages
        self._compilation = ""
        self._family: Path | None = None
        self._origenerators_column: dict[Path, PlaylistItem] = {}
        self._video_the_map_is_for: Path | None = None
        self._map = KinoNavMap()

    @property
    def compilation(self) -> str:
        return self._compilation

    @property
    def family(self) -> Path | None:
        return self._family

    @property
    def loop(self) -> str:
        if self._compilation:
            return ROW_LOOP
        return COLUMN_LOOP if self._family is not None else ""

    @property
    def nav_map(self) -> KinoNavMap:
        current = self._playback.current_video
        if current != self._video_the_map_is_for:
            self._video_the_map_is_for = current
            self._map = kino_nav_map(self._nav, current, full=self._nav.full_vid_of(current))
        return self._map

    def _item(self, video: Path) -> PlaylistItem:
        return (self._origenerators_column.get(video)
                or PlaylistItem(video, self._funscripts.get(video)))

    def take_origenerators_column(self, column: list[PlaylistItem],
                                  the_main_list: list[PlaylistItem]) -> None:
        was_looping = self._family in self._origenerators_column
        shown = {item.path: item for item in column}
        if was_looping and self._playback.current_video not in shown:
            self.end_compilation(the_main_list)
        self._origenerators_column = shown
        if was_looping and self.loop:
            self._enter_the_family(list(shown))

    def resume(self, compilation: str, video: Path | None) -> None:
        if not compilation or video is None:
            return
        if self._nav.compilation_of(video) != compilation:
            return
        self._playback.play_file(video, self._funscripts.get(video))
        self._enter(video)

    def resume_family(self, family: str, video: Path | None) -> None:
        if not family or video is None:
            return
        in_turn = self._family_of(video)
        if not in_turn or str(in_turn[0]) != family:
            return
        self._playback.play_file(video, self._funscripts.get(video))
        self._enter_the_family(in_turn)

    def leave_compilation(self) -> None:
        self._compilation = ""
        self._family = None

    def end_compilation(self, playlist: list[PlaylistItem]) -> None:
        if not self.loop:
            return
        self.leave_compilation()
        current = self._playback.current_video
        if current not in {item.path for item in playlist}:
            playlist = [self._item(current), *playlist]
        self._playback.take_the_list(playlist)

    def play_compilation(self) -> None:
        current = self._playback.current_video
        if not self._enter(current):
            self._messages.say("not a compilation clip", level=MessageLevel.WARNING)
            return
        self._messages.say(
            f"compilation: {len(self._playback.playlist)} clips", level=MessageLevel.NORMAL)

    def play_family(self) -> None:
        in_turn = self._family_of(self._playback.current_video)
        if not in_turn:
            self._messages.say("no full video or clips from it", level=MessageLevel.WARNING)
            return
        self._enter_the_family(in_turn)

    def _family_of(self, video: Path) -> list[Path]:
        if video in self._origenerators_column:
            return list(self._origenerators_column)
        full = self._nav.full_vid_of(video) or video
        clips = self._nav.clips_of(full)
        return [full, *clips] if clips else []

    def _enter_the_family(self, in_turn: list[Path]) -> None:
        self._playback.take_the_list([self._item(video) for video in in_turn])
        self._compilation = ""
        self._family = in_turn[0]

    def _enter(self, current: Path) -> bool:
        siblings = self._nav.compilation_playlist(current)
        if not siblings:
            return False
        self._playback.take_the_list([self._item(video) for video in siblings])
        self._compilation = self._nav.compilation_of(current)
        self._family = None
        return True

    def play_full_vid(self) -> None:
        self._jump(self._nav.full_vid_of(self._playback.current_video), "full video")

    def play_clip_jump(self) -> None:
        self._jump(self._nav.clip_of(self._playback.current_video), "clip jump")

    def _jump(self, target: Path | None, what: str) -> None:
        if target is None:
            logger.info("%s: nothing matches %s", what, self._playback.current_video.name)
            self._messages.say(f"{what} not available", level=MessageLevel.WARNING)
            return
        self._playback.play_file(target, self._funscripts.get(target))
        self._messages.say(what, level=MessageLevel.NORMAL)
