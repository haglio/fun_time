from __future__ import annotations

import json
from pathlib import Path

import pygame
import pytest
from funestra.drive_testing import DiskLooks

import main_funestra.library_source
from main_funestra.clip_nav import ClipNav
from main_funestra.library import LibraryEntry
from main_funestra.library_source import PHASE_DISCOVER, LibrarySource, build_library_source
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
    def test_startups_two_readers_share_one_read_of_each_videos_sidecar(self, tmp_path, monkeypatch):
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

        assert len(reads) == 3, "one walk, not one per reader"
        assert the_sessions_index is the_playlists_collapse


    def test_the_clip_jumps_read_no_sidecar_the_version_index_has_read(self, tmp_path, monkeypatch):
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

        assert (len(index), nav.title_of(entries[3].video), looks.made["open"]) == (5, "video 3", 5)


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


def test_version_index_groups_by_metadata_sidecar_when_metadata_root_set(tmp_path):
    lib = tmp_path / "videos" / "videos"
    meta = tmp_path / "videos" / "metadata"
    original = lib / "example" / "2_orig" / "Scene-One-abc.mkv"
    upscale = lib / "example" / "3_done" / "wholly-different-name_apo8_iris2.mp4"
    for video, _size in ((original, 100), (upscale, 900)):
        video.parent.mkdir(parents=True, exist_ok=True)
        video.write_bytes(b"x")
        satellite = (meta / video.relative_to(lib)).with_suffix(".json")
        satellite.parent.mkdir(parents=True, exist_ok=True)
        satellite.write_text(
            json.dumps({"version": {"group": "example/Scene-One-abc", "processed": video is upscale}}),
            encoding="utf-8",
        )
    ea = LibraryEntry(video=original, funscript=None, size=100)
    eb = LibraryEntry(video=upscale, funscript=None, size=900)
    source = LibrarySource(entries=[ea, eb], metadata_root=meta)

    index = source.version_index

    assert index[original] == index[upscale]
    assert index[original][0][0] == upscale


def test_version_index_falls_back_to_names_without_a_metadata_root(tmp_path):
    a = LibraryEntry(video=Path("Richard.mp4"), funscript=None, size=50)
    b = LibraryEntry(video=Path("Richard_topaz.mp4"), funscript=None, size=800)
    source = LibrarySource(entries=[a, b])

    assert source.version_index[a.video] == source.version_index[b.video]
