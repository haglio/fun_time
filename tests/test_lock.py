from __future__ import annotations

from pathlib import Path
from unittest.mock import call, patch

from app_support import favorites
from funestra.watch_stats import load_watch_stats, watch_stats_path

from fun_time.content import WebProvider, load_web_providers
from fun_time.lock import a_hosted_lock_holds, a_lock_holds, go_to_line
from fun_time.media_metadata import metadata_path_for, recorded_for
from fun_time.shared_state import BridgeState
from tests.made_up_genau import kino_upscales_at
from tests.test_windows_bridge_dispatch_loop import make_config


def test_a_lock_with_nothing_on_screen_holds_nothing(tmp_path):
    config = make_config(tmp_path, regen_metadata_root=tmp_path / "metadata")

    assert a_lock_holds("", BridgeState(), config) == (BridgeState(), [])
    assert not config.regen_metadata_root.exists()
    assert not watch_stats_path(config.state_dir).exists()


def test_a_lock_marks_the_items_record_a_favorite_with_the_page_its_website_made_it_on(tmp_path):
    config = make_config(tmp_path, regen_metadata_root=tmp_path / "metadata")
    video = tmp_path / "videos" / "alpha" / "abc_123.mp4"
    providers = (WebProvider(marker="alpha", gallery_url="https://example.com/alpha/{id}"),)

    with patch("fun_time.lock.load_web_providers", return_value=providers):
        a_lock_holds(str(video), BridgeState(), config)

    record = recorded_for(video, config.regen_metadata_root)
    assert favorites.is_favorite(record)
    assert favorites.page_of(record) == "https://example.com/alpha/abc"


def _hosting(tmp_path):
    return make_config(tmp_path, regen_metadata_root=tmp_path / "metadata")


def _asked_of_the_hosted_app(config) -> list[str]:
    asked = config.origenerator.cmd_file
    return asked.read_text(encoding="utf-8").splitlines() if asked.exists() else []


def test_a_lock_the_hosted_app_tells_of_on_a_file_with_no_record_makes_none_counts_the_lock_and_shows_it_in_core(
        tmp_path):
    config = _hosting(tmp_path)
    video = str(tmp_path / "videos" / "made here" / "scene one.mp4")
    up = BridgeState(origenerator_core_ready=True)

    assert a_hosted_lock_holds(video, up, config) == (up, [])

    assert _asked_of_the_hosted_app(config) == [go_to_line(video)]
    assert not config.regen_metadata_root.exists()
    assert [counts["locks"] for counts in load_watch_stats(watch_stats_path(config.state_dir)).values()] == [1]


def test_a_hosted_lock_on_a_recorded_video_no_site_made_is_made_a_favorite_and_shown_in_core_once(
        tmp_path):
    config = _hosting(tmp_path)
    video = tmp_path / "videos" / "made here" / "scene one.mp4"
    record = metadata_path_for(video, config.regen_metadata_root)
    record.parent.mkdir(parents=True)
    record.write_text("{}", encoding="utf-8")

    a_hosted_lock_holds(str(video), BridgeState(origenerator_core_ready=True), config)

    assert favorites.is_favorite(recorded_for(video, config.regen_metadata_root))
    assert _asked_of_the_hosted_app(config) == [go_to_line(str(video))]


def test_a_hosted_lock_on_an_ai_video_leaves_its_record_to_origenerator_and_counts_the_lock(
        tmp_path, monkeypatch):
    config = _hosting(tmp_path)
    video = kino_upscales_at(monkeypatch, tmp_path) / "portrait" / "made here" / "scene one.mp4"
    record = metadata_path_for(video, config.regen_metadata_root)
    record.parent.mkdir(parents=True)
    record.write_text("{}", encoding="utf-8")

    a_hosted_lock_holds(str(video), BridgeState(origenerator_core_ready=True), config)

    assert record.read_text(encoding="utf-8") == "{}"
    assert [counts["locks"] for counts in load_watch_stats(watch_stats_path(config.state_dir)).values()] == [1]
    assert _asked_of_the_hosted_app(config) == [go_to_line(str(video))]


def test_a_hosted_lock_on_an_ai_video_with_no_record_makes_none(tmp_path, monkeypatch):
    config = _hosting(tmp_path)
    video = kino_upscales_at(monkeypatch, tmp_path) / "portrait" / "made here" / "scene one.mp4"

    a_hosted_lock_holds(str(video), BridgeState(origenerator_core_ready=True), config)

    assert not config.regen_metadata_root.exists()


def test_a_hosted_lock_on_a_sites_video_with_no_record_shows_it_in_core(tmp_path):
    config = _hosting(tmp_path)
    video = rf"C:\videos\{load_web_providers()[0].marker}\abc_123.mp4"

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
    video = rf"C:\videos\{load_web_providers()[0].marker}\abc_123.mp4"

    with patch("fun_time.lock.mark_favorite"):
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
