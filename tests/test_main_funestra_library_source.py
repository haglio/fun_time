from __future__ import annotations

import json
from pathlib import Path

import pygame
import pytest
from funestra.drive_testing import DiskLooks

import main_funestra.library_source
from main_funestra.clip_nav import ClipNav
from main_funestra.library import LibraryEntry
from main_funestra.library_source import (
    PHASE_DISCOVER,
    LibrarySource,
    NoGallery,
    build_library_source,
)
from main_funestra.loading import LoadingCanceled, stop_if_asked


def _make_video(path: Path, body: str = "x") -> Path:
    path.write_text(body)
    return path


class TestBuildLibrarySource:
    def test_version_index_covers_all_entries(self, tmp_path):
        vids = tmp_path / "videos"
        vids.mkdir()
        big = _make_video(vids / "Jane-1080p.mp4", body="a bigger body here")
        small = _make_video(vids / "Jane-540.mp4", body="sm")

        source = build_library_source([vids])

        assert source.version_index[big] == source.version_index[small]
        assert source.version_index[big][0][0] == big


class TestTheVersionIndexIsBuiltOnce:
    def test_the_version_index_reads_no_videos_record_and_is_built_once(self, tmp_path, monkeypatch):
        lib, meta = tmp_path / "videos" / "videos", tmp_path / "videos" / "metadata"
        entries = []
        for name in ("one", "two", "three"):
            video = lib / f"{name}.mp4"
            video.parent.mkdir(parents=True, exist_ok=True)
            video.write_bytes(b"x")
            entries.append(LibraryEntry(video=video, funscript=None, size=10))
        reads: list[Path] = []
        real = main_funestra.library_source.recorded_for
        monkeypatch.setattr(
            main_funestra.library_source, "recorded_for",
            lambda video, root: (reads.append(video), real(video, root))[1])
        source = LibrarySource(entries=entries, metadata_root=meta)

        the_playlists_collapse = source.version_index
        the_sessions_index = source.version_index

        assert reads == [], "which videos are versions of one scene is the gallery's, never a record's"
        assert the_sessions_index is the_playlists_collapse


    def test_the_clip_jumps_read_no_record_the_library_has_read(self, tmp_path, monkeypatch):
        lib, meta = tmp_path / "videos" / "videos", tmp_path / "videos" / "metadata"
        lib.mkdir(parents=True)
        entries = [LibraryEntry(video=_make_video(lib / f"video {number}.mp4"), funscript=None, size=1)
                   for number in range(5)]
        for entry in entries:
            meta.mkdir(parents=True, exist_ok=True)
            (meta / f"{entry.video.stem}.json").write_text(json.dumps({"title": entry.video.stem}),
                                                           encoding="utf-8")
        source = LibrarySource(entries=entries, metadata_root=meta)
        looks = DiskLooks(monkeypatch, under=meta)

        index = source.version_index
        nav = ClipNav.of(source.records)

        assert (len(index), nav.clips_of(entries[3].video), looks.made["open"]) == (5, [], 5)


class TestBuildProgress:
    def test_reports_the_walk(self, tmp_path):
        vids = tmp_path / "videos"
        vids.mkdir()
        _make_video(vids / "a.mp4")
        seen: list[str] = []

        build_library_source([vids], on_progress=seen.append)

        assert seen == [PHASE_DISCOVER]

    def test_a_window_closed_mid_wait_ends_the_build_before_its_walk(self, tmp_path, monkeypatch):
        walked: list[Path] = []
        monkeypatch.setattr(main_funestra.library_source, "discover_entries",
                            lambda folders, **_kwargs: walked.append(folders) or [])
        monkeypatch.setattr(pygame.event, "get", lambda: [pygame.event.Event(pygame.QUIT)])

        with pytest.raises(LoadingCanceled):
            build_library_source([tmp_path], on_progress=lambda _phase: stop_if_asked())

        assert walked == []


class _GalleryGrouping(NoGallery):
    def __init__(self, groups: dict[Path, str]) -> None:
        self._groups = groups

    def version_group_of(self, video: Path) -> str | None:
        return self._groups.get(video)


def test_version_index_groups_the_videos_the_gallery_calls_versions_of_one_scene(tmp_path):
    lib = tmp_path / "videos" / "videos"
    original = lib / "example" / "Scene-One-abc.mkv"
    upscale = lib / "example" / "wholly-different-name_apo8_iris2.mp4"
    ea = LibraryEntry(video=original, funscript=None, size=100)
    eb = LibraryEntry(video=upscale, funscript=None, size=900)
    source = LibrarySource(entries=[ea, eb],
                           gallery=_GalleryGrouping(dict.fromkeys((original, upscale), "Scene-One-abc")))

    index = source.version_index

    assert index[original] == index[upscale]
    assert index[original][0][0] == upscale


def test_version_index_falls_back_to_names_without_a_gallery(tmp_path):
    a = LibraryEntry(video=Path("Richard.mp4"), funscript=None, size=50)
    b = LibraryEntry(video=Path("Richard_topaz.mp4"), funscript=None, size=800)
    source = LibrarySource(entries=[a, b])

    assert source.version_index[a.video] == source.version_index[b.video]
