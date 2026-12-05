from __future__ import annotations

import logging
from pathlib import Path
from typing import NamedTuple

from funestra.modes import MessageLevel
from funestra.playback import funscripts_of
from funestra.playlist import PlaylistItem

from .nav_map import KinoNavMap, kino_nav_map, marked_on

logger = logging.getLogger(__name__)

ROW_LOOP = "seed"
COLUMN_LOOP = "action"


class _Answers(NamedTuple):
    title: str = ""
    nav_map: KinoNavMap = KinoNavMap()


class ClipJumps:
    def __init__(self, nav, playback, funscripts: dict[Path, Path | None], messages) -> None:
        self._nav = nav
        self._playback = playback
        self._funscripts = funscripts
        self._messages = messages
        self._compilation = ""
        self._family: Path | None = None
        self._loop_began_on: Path | None = None
        self._video_the_answers_are_for: tuple[Path, Path | None] | None = None
        self._answers = _Answers()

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
    def title(self) -> str:
        return self._answers_for_the_video_on_screen().title

    @property
    def nav_map(self) -> KinoNavMap:
        return self._answers_for_the_video_on_screen().nav_map

    def _answers_for_the_video_on_screen(self) -> _Answers:
        current = self._playback.current_video
        mapped = self._loop_began_on or current
        if (current, mapped) != self._video_the_answers_are_for:
            self._video_the_answers_are_for = (current, mapped)
            answers = self._walk_the_library_for(mapped)
            self._answers = _Answers(self._nav.title_of(current) if mapped != current else answers.title,
                                     marked_on(answers.nav_map, current))
        return self._answers

    def _walk_the_library_for(self, video: Path) -> _Answers:
        return _Answers(
            self._nav.title_of(video),
            kino_nav_map(self._nav, video, full=self._nav.full_vid_of(video)),
        )

    def _item(self, video: Path) -> PlaylistItem:
        return PlaylistItem(video, self._funscripts.get(video))

    def _swap_the_list_in_memory(self, items: list[PlaylistItem]) -> None:
        self._playback.replace_playlist([item.path for item in items], funscripts_of(items))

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
        self._enter_the_family(in_turn, video)

    def leave_compilation(self) -> None:
        self._compilation = ""
        self._family = None
        self._loop_began_on = None

    def end_compilation(self, playlist: list[PlaylistItem]) -> None:
        if not self.loop:
            return
        self.leave_compilation()
        current = self._playback.current_video
        if current not in {item.path for item in playlist}:
            playlist = [self._item(current), *playlist]
        self._swap_the_list_in_memory(playlist)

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
        self._enter_the_family(in_turn, self._playback.current_video)

    def _family_of(self, video: Path) -> list[Path]:
        full = self._nav.full_vid_of(video) or video
        clips = self._nav.clips_of(full)
        return [full, *clips] if clips else []

    def _enter_the_family(self, in_turn: list[Path], began_on: Path) -> None:
        self._swap_the_list_in_memory([self._item(video) for video in in_turn])
        self._compilation = ""
        self._family = in_turn[0]
        self._loop_began_on = began_on

    def _enter(self, current: Path) -> bool:
        siblings = self._nav.compilation_playlist(current)
        if not siblings:
            return False
        self._swap_the_list_in_memory([self._item(video) for video in siblings])
        self._compilation = self._nav.compilation_of(current)
        self._family = None
        self._loop_began_on = None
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
