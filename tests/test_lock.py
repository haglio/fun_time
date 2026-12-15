from __future__ import annotations

from pathlib import Path
from unittest.mock import call, patch

from app_support import library_layout
from funestra.watch_stats import load_watch_stats, watch_stats_path

from fun_time.gallery import GalleryKeptOffTheLoop
from fun_time.lock import a_hosted_lock_holds, a_lock_holds, go_to_line, unfavorited
from fun_time.shared_state import BridgeState
from tests.made_up_gallery import FavoritesInTheGallery
from tests.test_windows_bridge_dispatch_loop import make_config


def test_a_lock_with_nothing_on_screen_holds_nothing(tmp_path):
    config = make_config(tmp_path, regen_metadata_root=tmp_path / "metadata")

    assert a_lock_holds("", BridgeState(), config) == (BridgeState(), [])
    assert not config.regen_metadata_root.exists()
    assert not watch_stats_path(config.state_dir).exists()


def test_a_lock_makes_the_item_a_favorite_in_the_gallery_and_writes_no_record(tmp_path, monkeypatch):
    config = make_config(tmp_path, regen_metadata_root=tmp_path / "metadata")
    video = str(tmp_path / "videos" / "alpha" / "abc_123.mp4")
    favorites = FavoritesInTheGallery(monkeypatch, config)

    a_lock_holds(video, BridgeState(), config)

    assert favorites.kept == {video}
    assert not config.regen_metadata_root.exists()


def test_a_video_just_locked_or_unfavorited_counts_so_before_the_gallery_has_written_it(tmp_path, monkeypatch):
    config = make_config(tmp_path, kept_gallery=GalleryKeptOffTheLoop(None))
    monkeypatch.setattr("fun_time.gallery._ask_the_gallery", lambda *_asked, **_kw: None)
    video = str(tmp_path / "videos" / "alpha" / "abc_123.mp4")

    a_lock_holds(video, BridgeState(), config)
    assert config.is_favorite(video)

    assert unfavorited(video, config)
    assert not config.is_favorite(video)


def _in_the_library(root: Path, *, made_by_a_model: bool) -> Path:
    place = library_layout.Place(
        library_layout.ORIGINALS, library_layout.VIDEOS, library_layout.FLAT, "landscape",
        library_layout.AI if made_by_a_model else library_layout.NON_AI, library_layout.FULL, "sample")
    return place.folder_in(root / "library", library_layout.ITEMS) / "scene one.mp4"


def _hosting(tmp_path):
    return make_config(tmp_path, regen_metadata_root=tmp_path / "metadata")


def _asked_of_the_hosted_app(config) -> list[str]:
    asked = config.origenerator.cmd_file
    return asked.read_text(encoding="utf-8").splitlines() if asked.exists() else []


def test_a_lock_the_hosted_app_tells_of_on_a_file_outside_the_library_favorites_nothing_counts_the_lock_and_shows_it_in_core(
        tmp_path, monkeypatch):
    config = _hosting(tmp_path)
    favorites = FavoritesInTheGallery(monkeypatch, config)
    video = str(tmp_path / "videos" / "made here" / "scene one.mp4")
    up = BridgeState(origenerator_core_ready=True)

    assert a_hosted_lock_holds(video, up, config) == (up, [])

    assert _asked_of_the_hosted_app(config) == [go_to_line(video)]
    assert not favorites.kept
    assert [counts["locks"] for counts in load_watch_stats(watch_stats_path(config.state_dir)).values()] == [1]


def test_a_hosted_lock_on_a_library_video_no_model_made_is_made_a_favorite_and_shown_in_core_once(
        tmp_path, monkeypatch):
    config = _hosting(tmp_path)
    video = str(_in_the_library(tmp_path, made_by_a_model=False))
    favorites = FavoritesInTheGallery(monkeypatch, config)

    a_hosted_lock_holds(video, BridgeState(origenerator_core_ready=True), config)

    assert favorites.kept == {video}
    assert _asked_of_the_hosted_app(config) == [go_to_line(video)]


def test_a_hosted_lock_on_an_ai_video_leaves_its_favorite_to_origenerator_and_counts_the_lock(
        tmp_path, monkeypatch):
    config = _hosting(tmp_path)
    video = str(_in_the_library(tmp_path, made_by_a_model=True))
    favorites = FavoritesInTheGallery(monkeypatch, config)

    a_hosted_lock_holds(video, BridgeState(origenerator_core_ready=True), config)

    assert not favorites.kept
    assert [counts["locks"] for counts in load_watch_stats(watch_stats_path(config.state_dir)).values()] == [1]
    assert _asked_of_the_hosted_app(config) == [go_to_line(video)]


def test_a_hosted_lock_on_a_sites_video_outside_the_library_shows_it_in_core(tmp_path):
    config = _hosting(tmp_path)
    video = r"C:\videos\alpha\abc_123.mp4"

    _state, ops = a_hosted_lock_holds(video, BridgeState(origenerator_core_ready=True), config)

    assert ops == []
    assert _asked_of_the_hosted_app(config) == [go_to_line(video)]
    assert not config.regen_metadata_root.exists()


def test_a_hosted_lock_asks_nothing_of_an_origenerator_still_starting(tmp_path):
    config = _hosting(tmp_path)

    a_hosted_lock_holds(str(tmp_path / "made here" / "scene one.mp4"), BridgeState(), config)

    assert _asked_of_the_hosted_app(config) == []


def test_a_lock_on_a_sites_video_shows_it_in_core_and_opens_no_page(tmp_path):
    config = make_config(tmp_path)
    video = r"C:\videos\alpha\abc_123.mp4"

    with patch("fun_time.lock.favorite_in_the_gallery"):
        _state, ops = a_lock_holds(video, BridgeState(origenerator_core_ready=True), config)

    assert ops == []
    assert _asked_of_the_hosted_app(config) == [go_to_line(video)]


def _an_ai_video(tmp_path) -> Path:
    return tmp_path / "videos" / "videos" / "kino" / "2D" / "AI" / "landscape" / "provider"         / "vid_00001__topaz.mp4"


def test_a_lock_on_an_ai_video_makes_it_a_favorite_in_the_gallery_and_writes_it_no_record(tmp_path):
    config = make_config(tmp_path, regen_metadata_root=tmp_path / "metadata",
                         librarys_origenerator=tmp_path / "made up origenerator")
    video = str(_an_ai_video(tmp_path))

    with patch("fun_time.lock.favorite_in_the_gallery") as favorite:
        a_lock_holds(video, BridgeState(), config)

    assert favorite.call_args_list == [call(video, tmp_path / "made up origenerator")]
    assert not config.regen_metadata_root.exists()
    assert [counts["locks"] for counts in load_watch_stats(watch_stats_path(config.state_dir)).values()] == [1]
