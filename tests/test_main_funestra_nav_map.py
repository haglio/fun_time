from __future__ import annotations

import json
from pathlib import Path

from app_support import video_ids

from fun_time.funestra_status import kinos_nav_map_from
from fun_time.media_metadata import recorded_for
from main_funestra.clip_nav import ClipNav
from main_funestra.nav_map import KinoNavMap, kino_nav_map
from tests.clip_records import ClipRecord


def _video(lib: Path, meta: Path, rel: str, payload: dict) -> Path:
    video = lib / rel
    video.parent.mkdir(parents=True, exist_ok=True)
    video.write_bytes(b"x")
    sidecar = (meta / video.relative_to(lib)).with_suffix(".json")
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    sidecar.write_text(json.dumps(payload), encoding="utf-8")
    return video


class _Library:
    def __init__(self, tmp_path: Path) -> None:
        self.lib, self.meta = tmp_path / "videos" / "videos", tmp_path / "videos" / "metadata"
        self.full = _video(self.lib, self.meta, "other/Nora-Quill-2_1080-jx3sHGzf.mp4", {})
        full_id = video_ids.id_of((self.meta / self.full.relative_to(self.lib)).with_suffix(".json"))
        self.opening = self._clip("w/Jane Doe - Scene One.mp4", ClipRecord("Vol1", 1, "Scene One", "Jane Doe"))
        self.hers = self._clip("w/Nora Quill - Nora Quill To the Brink.mp4",
                               ClipRecord("Vol1", 4, "Nora Quill To the Brink", "Nora Quill",
                                          full_video_id=full_id, scene_offset=808.2))
        self.closing = self._clip("w/Ada Roe - Scene Five.mp4", ClipRecord("Vol1", 9, "Scene Five", "Ada Roe"))
        self.elsewhere = self._clip("w/Nora Quill - Crooked Lane.mp4",
                                    ClipRecord("Vol2", 3, "Crooked Lane", "Nora Quill",
                                               full_video_id=full_id, scene_offset=12.0))
        self.lonely = _video(self.lib, self.meta, "other/Example Studio - Lonely Scene.mp4", {})
        videos = [self.full, self.opening, self.hers, self.closing, self.elsewhere, self.lonely]
        self.nav = ClipNav.of({video: recorded_for(video, self.meta) for video in videos})

    def _clip(self, rel: str, record: ClipRecord) -> Path:
        return _video(self.lib, self.meta, rel, {"clip": record.recorded()})


def test_a_clip_s_row_is_its_compilation_in_order_with_the_clip_lit(tmp_path):
    library = _Library(tmp_path)

    shown = kino_nav_map(library.nav, library.hers, full=library.nav.full_vid_of(library.hers))

    assert shown.row == (library.opening, library.hers, library.closing)
    assert shown.at == 1


def test_a_clip_s_column_is_its_full_video_then_the_other_clips_from_it(tmp_path):
    library = _Library(tmp_path)

    assert kino_nav_map(library.nav, library.hers, full=library.nav.full_vid_of(library.hers)).column == (library.full, library.elsewhere)


def test_a_clip_s_map_names_its_full_video_and_a_full_video_s_map_names_none(tmp_path):
    library = _Library(tmp_path)

    clip_map = kino_nav_map(library.nav, library.hers, full=library.nav.full_vid_of(library.hers))
    full_map = kino_nav_map(library.nav, library.full, full=library.nav.full_vid_of(library.full))

    assert (clip_map.full, full_map.full) == (library.full, None)


def test_a_full_video_stands_alone_in_its_row_over_the_clips_from_it(tmp_path):
    library = _Library(tmp_path)

    shown = kino_nav_map(library.nav, library.full, full=library.nav.full_vid_of(library.full))

    assert (shown.row, shown.at) == ((library.full,), 0)
    assert sorted(shown.column) == sorted([library.hers, library.elsewhere])


def test_a_video_with_no_compilation_and_no_clips_is_a_map_of_one(tmp_path):
    library = _Library(tmp_path)

    assert kino_nav_map(library.nav, library.lonely, full=library.nav.full_vid_of(library.lonely)) == KinoNavMap(row=(library.lonely,))


def test_the_map_crosses_the_status_file_whole(tmp_path):
    library = _Library(tmp_path)
    shown = kino_nav_map(library.nav, library.hers, full=library.nav.full_vid_of(library.hers))

    assert kinos_nav_map_from(shown.text()) == shown


def test_a_status_without_a_map_reads_as_none():
    assert kinos_nav_map_from("") == KinoNavMap()
    assert kinos_nav_map_from("not json") == KinoNavMap()
