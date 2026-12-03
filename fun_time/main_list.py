from __future__ import annotations

import hashlib
import random
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from functools import cache
from pathlib import Path
from types import MappingProxyType

from app_support.video_names import stable_title, strip_processing_suffixes
from app_support.vr_videos import in_a_vr_folder
from funestra.modes import LengthMode
from funestra.video_groups import normalize_path_key
from shared_ui.orientation import PORTRAIT

from .gallery import Gallery, the_gallery_in
from .media_metadata import (
    EXCERPT,
    FULL_LENGTH,
    SHORT,
    RecordsRead,
    recorded_orientation,
    video_type_of,
)
from .modes import (
    PLAYLIST_MAIN_FUNESTRA,
    VideoShapes,
    build_playlist_file_path,
    collect_video_files,
    rotated_onto,
    same_file_to_windows,
    sort_paths_by_recency,
    source_roots,
    write_playlist_file,
)


@dataclass(frozen=True)
class MainListSettings:
    plays_vr: bool = True
    plays_flat: bool = True
    plays_portrait: bool = True
    plays_landscape: bool = True
    favorites: bool = False
    enhanced: bool = False
    length: LengthMode = LengthMode.MIXED
    latest: bool = False
    shuffle_seed: int = 0

    @classmethod
    def of(cls, state) -> MainListSettings:
        return cls(plays_vr=state.main_plays_vr, plays_flat=state.main_plays_flat,
                   plays_portrait=state.main_plays_portrait,
                   plays_landscape=state.main_plays_landscape,
                   favorites=state.main_favorites_filter, enhanced=state.main_enhanced_filter,
                   length=state.main_length_mode,
                   latest=state.main_latest, shuffle_seed=state.main_shuffle_seed)

    def into(self, state):
        return replace(state, main_plays_vr=self.plays_vr, main_plays_flat=self.plays_flat,
                       main_plays_portrait=self.plays_portrait,
                       main_plays_landscape=self.plays_landscape,
                       main_favorites_filter=self.favorites, main_enhanced_filter=self.enhanced,
                       main_length_mode=self.length,
                       main_latest=self.latest, main_shuffle_seed=self.shuffle_seed)


_KINDS_OF_LENGTH = {
    LengthMode.CLIPS: frozenset({SHORT, EXCERPT}),
    LengthMode.FULL: frozenset({FULL_LENGTH}),
}

_NOTHING_ASKED_OF_THE_VR_DRIVE: Mapping = MappingProxyType({})


def new_shuffle_seed() -> int:
    return random.getrandbits(32)


def _family_of(video: str) -> tuple[Path, str]:
    path = Path(video)
    return path.parent, stable_title(path.stem)


def _made_by_an_upscaler(stem: str) -> bool:
    return strip_processing_suffixes(stem) != stem


def has_an_enhanced_version(every: list[str]) -> Callable[[str], bool]:
    enhanced: dict[tuple[Path, str], bool] = {}
    for video in every:
        family = _family_of(video)
        enhanced[family] = enhanced.get(family, False) or _made_by_an_upscaler(Path(video).stem)
    return lambda video: enhanced[_family_of(video)]


def _read_once(read: Callable[[], Gallery]) -> Callable[[], Gallery]:
    return cache(read)


def _shuffled(videos: list[str], seed: int) -> list[str]:
    def place(video: str) -> bytes:
        return hashlib.blake2b(f"{seed}:{normalize_path_key(video)}".encode(),
                               digest_size=8).digest()

    return sorted(videos, key=place)


def _the_one_on_screen(every: list[str], on_screen: str) -> list[str]:
    if not on_screen:
        return []
    return [video for video in every if same_file_to_windows(video, on_screen)][:1]


@dataclass(frozen=True)
class WrittenList:
    videos: list[str]
    nothing_left: bool


@dataclass(frozen=True)
class MainList:
    sources: str
    state_dir: Path
    vr_dirs: str = ""
    metadata_root: Path | None = None
    origenerator: Path | None = None

    @property
    def file(self) -> Path:
        return build_playlist_file_path(Path(self.state_dir), PLAYLIST_MAIN_FUNESTRA)

    def shapes(self, settings: MainListSettings) -> VideoShapes:
        return VideoShapes(vr_dirs=self.vr_dirs, plays_vr=settings.plays_vr,
                           plays_flat=settings.plays_flat)

    def _lets_through(self, video: str, settings: MainListSettings, records: RecordsRead) -> bool:
        narrows_length = settings.length is not LengthMode.MIXED
        if not narrows_length and settings.plays_portrait and settings.plays_landscape:
            return True
        record = self._what_evolver_recorded_of(video, records)
        kind = video_type_of(record) or FULL_LENGTH
        if narrows_length and kind not in _KINDS_OF_LENGTH.get(settings.length, frozenset()):
            return False
        portrait = recorded_orientation(record) == PORTRAIT
        return settings.plays_portrait if portrait else settings.plays_landscape

    def _what_evolver_recorded_of(self, video: str, records: RecordsRead) -> Mapping:
        if in_a_vr_folder(video, source_roots(self.vr_dirs)):
            return _NOTHING_ASKED_OF_THE_VR_DRIVE
        return records.recorded(video)

    def lets_through(self, videos: list[str], settings: MainListSettings) -> list[str]:
        records = RecordsRead(self.metadata_root, _read_once(lambda: the_gallery_in(self.origenerator)))
        kept = [video for video in self.shapes(settings).keep(videos)
                if self._lets_through(video, settings, records)]
        if settings.favorites:
            kept = [video for video in kept if records.favorite(video)]
        if settings.enhanced:
            enhanced = has_an_enhanced_version(videos)
            kept = [video for video in kept if enhanced(video)]
        return kept

    def videos(self, settings: MainListSettings, *, on_screen: str = "",
               from_the_top: bool = False) -> list[str]:
        return self._listed(settings, on_screen, from_the_top)[1]

    def _listed(self, settings: MainListSettings, on_screen: str,
                from_the_top: bool) -> tuple[list[str], list[str]]:
        every = collect_video_files(self.sources)
        let_through = set(self.lets_through(every, settings))
        ordered = rotated_onto(sort_paths_by_recency(every) if settings.latest
                               else _shuffled(every, settings.shuffle_seed),
                               "" if from_the_top else on_screen, path_of=str)
        return every, [video for video in ordered if video in let_through]

    def write(self, settings: MainListSettings, *, on_screen: str = "",
              from_the_top: bool = False) -> WrittenList:
        every, videos = self._listed(settings, on_screen, from_the_top)
        written = (WrittenList(videos, nothing_left=False) if videos
                   else WrittenList(_the_one_on_screen(every, on_screen), nothing_left=True))
        write_playlist_file(self.file, written.videos, metadata_root=self.metadata_root)
        return written
