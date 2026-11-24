from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from app_support import video_ids
from app_support.video_names import (
    full_video_id_of,
    stable_title,
    title_while_playing,
    version_group_of,
)

_TOKEN = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> set[str]:
    return set(_TOKEN.findall(text.lower()))


def _size_if_still_there(video: Path) -> int:
    try:
        return video.stat().st_size
    except OSError:
        return 0


_STOPWORDS = frozenset({"the", "and", "for", "of", "a", "an", "in", "to", "my", "it", "on"})
_LONGEST_FRAGMENT = 2


def _source_words_beyond_the_performer(source: str, performer: str) -> set[str]:
    perf = _tokens(performer)
    return {t for t in _tokens(source) - perf if len(t) > _LONGEST_FRAGMENT and t not in _STOPWORDS}


def _matches(meta: dict, text: set[str]) -> bool:
    perf = _tokens(str(meta.get("performer", "")))
    if not perf or not perf <= text:
        return False
    words = _source_words_beyond_the_performer(str(meta.get("source", "")), str(meta.get("performer", "")))
    return bool(words) and bool(words & text)


@dataclass(frozen=True)
class ClipNav:
    _clips: dict[Path, dict]
    _non_clips: tuple[Path, ...]
    _evolver_families: dict[Path, str]
    _titles: dict[Path, str]
    _by_id: dict[str, Path]

    @classmethod
    def of(cls, records: Mapping[Path, dict]) -> ClipNav:
        clips: dict[Path, dict] = {}
        non_clips: list[Path] = []
        evolver_families: dict[Path, str] = {}
        titles: dict[Path, str] = {}
        by_id: dict[str, Path] = {}
        for video, payload in records.items():
            given = video_ids.recorded_id(payload)
            if given is not None:
                by_id[given] = video
            titles[video] = title_while_playing(payload, video)
            meta = payload.get("clip")
            if isinstance(meta, dict):
                clips[video] = meta
            else:
                non_clips.append(video)
                evolver_families[video] = version_group_of(payload)
        return cls(clips, tuple(non_clips), evolver_families, titles, by_id)

    def _family(self, scene: Path) -> str:
        return self._evolver_families.get(scene) or stable_title(scene.stem)

    def title_of(self, video: Path) -> str:
        return self._titles.get(video) or video.stem

    def compilation_of(self, video: Path) -> str:
        meta = self._clips.get(video)
        return str(meta.get("compilation", "") or "") if meta is not None else ""

    def compilation_playlist(self, video: Path) -> list[Path]:
        by_index = self._clips_by_compilation.get(self.compilation_of(video))
        if not by_index:
            return []
        return [_the_one_the_playlist_would_show(by_index[i]) for i in sorted(by_index)]

    @cached_property
    def _clips_by_compilation(self) -> dict[str, dict[int, list[Path]]]:
        by_compilation: dict[str, dict[int, list[Path]]] = {}
        for clip, meta in self._clips.items():
            compilation = str(meta.get("compilation", "") or "")
            if compilation:
                by_compilation.setdefault(compilation, {}).setdefault(
                    meta.get("index", 0), []).append(clip)
        return by_compilation

    @cached_property
    def _clips_by_the_family_evolver_matched(self) -> dict[str | None, list[Path]]:
        by_family: dict[str | None, list[Path]] = {}
        for clip, meta in self._clips.items():
            by_family.setdefault(self._family_evolver_matched_frames_to(meta), []).append(clip)
        return by_family

    def full_vid_of(self, video: Path) -> Path | None:
        meta = self._clips.get(video)
        if meta is None:
            return None
        family = self._family_evolver_matched_frames_to(meta)
        matched_by_frames = _the_one_the_playlist_would_show(
            [s for s in self._non_clips if self._family(s) == family])
        if matched_by_frames is not None:
            return matched_by_frames
        return _resolve(meta, [c for c in self._non_clips if c != video])

    def _family_evolver_matched_frames_to(self, meta: dict) -> str | None:
        scene = self._by_id.get(full_video_id_of({"clip": meta}) or "")
        return self._family(scene) if scene is not None else None

    def clip_of(self, video: Path) -> Path | None:
        return _largest(self.clips_of(video))

    def clips_of(self, video: Path) -> list[Path]:
        if video in self._clips:
            return []
        matched_by_frames = self._clips_by_the_family_evolver_matched.get(self._family(video), [])
        if matched_by_frames:
            return _one_per_title(matched_by_frames)
        text = _tokens(video.stem)
        named = [v for v, m in self._clips.items() if v != video and _matches(m, text)]
        if named:
            return _one_per_title(named)
        candidates = [
            v for v, m in self._clips.items()
            if v != video and could_be_cut_from(m, video)
        ]
        only_clip = _only_candidate(candidates)
        if only_clip is None or _her_only_scene(self._clips[only_clip], self._non_clips) is None:
            return []
        return [only_clip]


def could_be_cut_from(meta: dict, scene: Path) -> bool:
    performer = _performer_of(meta)
    return bool(performer) and performer <= _tokens(scene.stem)


def _performer_of(meta: dict) -> set[str]:
    return _tokens(str(meta.get("performer", "")))


def _largest(candidates: list[Path]) -> Path | None:
    return max(candidates, key=_size_if_still_there) if candidates else None


def _the_one_the_playlist_would_show(versions_of_one_video: list[Path]) -> Path | None:
    return _largest(versions_of_one_video)


def _by_title(candidates: list[Path]) -> dict[str, list[Path]]:
    by_title: dict[str, list[Path]] = {}
    for candidate in candidates:
        by_title.setdefault(stable_title(candidate.stem), []).append(candidate)
    return by_title


def _one_per_title(candidates: list[Path]) -> list[Path]:
    return [_the_one_the_playlist_would_show(versions)
            for versions in _by_title(candidates).values()]


def _only_candidate(candidates: list[Path]) -> Path | None:
    if not candidates:
        return None
    by_title = _by_title(candidates)
    if len(by_title) != 1:
        return None
    return _the_one_the_playlist_would_show(next(iter(by_title.values())))


def _her_only_scene(meta: dict, scenes: Iterable[Path]) -> Path | None:
    return _only_candidate([s for s in scenes if could_be_cut_from(meta, s)])


def _resolve(meta: dict, candidates: list[Path]) -> Path | None:
    named = _largest([c for c in candidates if _matches(meta, _tokens(c.stem))])
    if named is not None:
        return named
    return _her_only_scene(meta, candidates)
