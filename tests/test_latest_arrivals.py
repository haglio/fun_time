from __future__ import annotations

import json
import threading
from dataclasses import replace
from pathlib import Path

from app_support.recorded_geometry import RECORDED_GEOMETRY
from funestra.funestra_verbs import play_next
from funestra.modes import MainMode
from funestra.playlist import PlaylistItem

from fun_time.latest_arrivals import LatestArrivals
from fun_time.media_metadata import metadata_path_for
from fun_time.shared_state import BridgeState
from tests.made_up_gallery import a_row, made_up_origenerator
from tests.test_windows_bridge_dispatch_loop import make_config

MAIN_LATEST = replace(BridgeState(), main_latest=True)


def _video(folder: Path, name: str) -> str:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(b"\x00")
    return str(path)


def _watching(tmp_path, **config) -> tuple[LatestArrivals, object]:
    config = make_config(tmp_path, **config)
    if config.main_sources:
        _video(Path(config.main_sources), "already there.mp4")
    arrivals = LatestArrivals(config)
    arrivals.look()
    return arrivals, config


def _queued(cmd_file: Path) -> list[str]:
    return cmd_file.read_text(encoding="utf-8").splitlines() if cmd_file.exists() else []


def _next(path: str, funscript: Path | None = None) -> str:
    return play_next(PlaylistItem(Path(path), funscript))


class TestTheMainFunestraPlayingItsLatestList:
    def test_puts_what_arrives_in_its_library_up_next(self, tmp_path):
        library = tmp_path / "videos"
        arrivals, config = _watching(tmp_path, main_sources=str(library))
        newcomer = _video(library, "feature two.mp4")
        arrivals.look()

        arrivals.deliver(MAIN_LATEST)

        assert _queued(config.main_funestra.cmd_file) == [_next(newcomer)]

    def test_holds_what_arrives_while_genau_has_the_main_funestra(self, tmp_path):
        library = tmp_path / "videos"
        arrivals, config = _watching(tmp_path, main_sources=str(library))
        newcomer = _video(library, "feature two.mp4")
        arrivals.look()

        arrivals.deliver(replace(MAIN_LATEST, main_mode=MainMode.GENAU))
        held = _queued(config.main_funestra.cmd_file)
        arrivals.deliver(MAIN_LATEST)

        assert held == []
        assert _queued(config.main_funestra.cmd_file) == [_next(newcomer)]

    def test_holds_what_arrives_while_a_compilation_plays(self, tmp_path):
        library = tmp_path / "videos"
        arrivals, config = _watching(tmp_path, main_sources=str(library))
        newcomer = _video(library, "feature two.mp4")
        arrivals.look()
        config.main_funestra.status_file.write_text("compilation=Anthology One\n", encoding="utf-8")

        arrivals.deliver(MAIN_LATEST)
        held = _queued(config.main_funestra.cmd_file)
        config.main_funestra.status_file.write_text("compilation=\n", encoding="utf-8")
        arrivals.deliver(MAIN_LATEST)

        assert held == []
        assert _queued(config.main_funestra.cmd_file) == [_next(newcomer)]

    def test_with_favorites_puts_up_only_a_video_marked_a_favorite(self, tmp_path):
        library = tmp_path / "library"
        videos, metadata = library / "videos" / "videos", library / "videos" / "metadata"
        arrivals, config = _watching(tmp_path, main_sources=str(videos), regen_metadata_root=metadata,
                                     librarys_origenerator=made_up_origenerator(
                                         tmp_path, a_row("gen one", "feature two.mp4", favorite=1)))
        liked, _passed_over = _video(videos, "feature two.mp4"), _video(videos, "feature three.mp4")
        arrivals.look()

        arrivals.deliver(replace(MAIN_LATEST, main_favorites_filter=True))

        assert _queued(config.main_funestra.cmd_file) == [_next(liked)]

    def test_with_landscape_left_out_puts_up_only_a_portrait_video(self, tmp_path):
        library = tmp_path / "library"
        videos, metadata = library / "videos" / "videos", library / "videos" / "metadata"
        arrivals, config = _watching(tmp_path, main_sources=str(videos), regen_metadata_root=metadata)
        portrait, _landscape = _video(videos, "feature two.mp4"), _video(videos, "feature three.mp4")
        sidecar = metadata_path_for(Path(portrait), metadata)
        sidecar.parent.mkdir(parents=True, exist_ok=True)
        sidecar.write_text(json.dumps({"video": {RECORDED_GEOMETRY: "portrait"}}), encoding="utf-8")
        arrivals.look()

        arrivals.deliver(replace(MAIN_LATEST, main_plays_landscape=False))

        assert _queued(config.main_funestra.cmd_file) == [_next(portrait)]


    def test_a_video_a_model_made_is_never_put_up_next(self, tmp_path):
        videos = tmp_path / "items" / "enhanced" / "videos"
        arrivals, config = _watching(tmp_path, main_sources=str(videos))
        feature = _video(videos / "2D/landscape/non_AI/full/films", "feature two_topaz.mp4")
        _video(videos / "2D/landscape/AI/origenerator/A_Workflow", "made one_topaz.mp4")
        arrivals.look()

        arrivals.deliver(MAIN_LATEST)

        assert _queued(config.main_funestra.cmd_file) == [_next(feature)]


class TestHearingTheLibrary:
    def test_a_video_added_to_the_library_is_put_up_next_without_a_look_on_a_clock(self, tmp_path):
        library = tmp_path / "videos"
        _video(library, "already there.mp4")
        looked = threading.Semaphore(0)

        def listed() -> list[str]:
            found = [str(path) for path in library.iterdir()]
            looked.release()
            return found

        config = make_config(tmp_path, main_sources=str(library))
        arrivals = LatestArrivals(config, list_library=listed, looks_apart_s=0)
        arrivals.looks.start("a test's looks")
        try:
            looked.acquire()
            newcomer = _video(library, "feature two.mp4")
            looked.acquire()
        finally:
            arrivals.looks.stop()
        arrivals.deliver(MAIN_LATEST)

        assert _queued(config.main_funestra.cmd_file) == [_next(newcomer)]

    def test_turning_latest_on_looks_at_the_library_at_once(self, tmp_path):
        library = tmp_path / "videos"
        _video(library, "already there.mp4")
        looked = threading.Semaphore(0)
        arrivals = LatestArrivals(make_config(tmp_path, main_sources=str(library)),
                                  list_library=lambda: looked.release() or [], looks_apart_s=0)
        arrivals.deliver(BridgeState())
        arrivals.looks.start("a test's looks")
        try:
            arrivals.deliver(MAIN_LATEST)

            looked.acquire()
        finally:
            arrivals.looks.stop()


class TestWithLatestOff:
    def test_it_never_lists_the_library_and_nothing_that_came_while_off_is_put_up(self, tmp_path):
        library = tmp_path / "videos"
        config = make_config(tmp_path, main_sources=str(library))
        _video(library, "already there.mp4")
        listed = []
        arrivals = LatestArrivals(config, list_library=lambda: listed.append(1) or
                                  [str(path) for path in library.iterdir()])
        arrivals.look()
        arrivals.deliver(BridgeState())
        _video(library, "feature two.mp4")
        for _look in range(5):
            arrivals.look()
        while_off = len(listed)
        arrivals.deliver(MAIN_LATEST)
        arrivals.look()
        arrivals.deliver(MAIN_LATEST)

        assert (while_off, _queued(config.main_funestra.cmd_file)) == (1, [])
