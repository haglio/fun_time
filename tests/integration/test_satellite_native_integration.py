from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from app_support.win32 import process_started
from funestra.funestra_verbs import LOCK_ON, NEXT, SET_PACE, SET_SPEED, SHOW_FRAME
from funestra.satellite_hud import HudModel, hud_text
from PIL import Image

from fun_time.hud_transport import HudPublisher, hosted_model
from fun_time.runtime_flow import write_flag_file
from fun_time.satellite_control import read_satellite_status
from fun_time.shared_state import SatelliteState
from fun_time.windows_bridge_startup import reap_orphaned_satellites

from .integration_support import let_seconds_pass, paused_position, published_status
from .lone_satellite import LoneSatellite, a_lone_satellite, library_videos_of

pytestmark = [
    pytest.mark.skipif(sys.platform != "win32",
                       reason="Fun Time integration tests require Windows"),
    pytest.mark.skipif(os.environ.get("FUN_TIME_RUN_INTEGRATION") != "1",
                       reason="Set FUN_TIME_RUN_INTEGRATION=1 to run"),
]


def _locked_against_auto_advance(satellite: LoneSatellite) -> str:
    satellite.send(LOCK_ON)
    satellite.wait_for(lambda: read_satellite_status(satellite.status).locked,
                       desc="the satellite to lock")
    return satellite.video()


def test_native_satellite_plays_and_obeys_commands():
    satellite = a_lone_satellite()
    with satellite.launched(library_videos_of("portrait", 3), width=800, height=600):
        first = satellite.wait_until_playing()
        locked_video = _locked_against_auto_advance(satellite)
        satellite.send(NEXT)
        satellite.wait_for(
            lambda: read_satellite_status(satellite.status).video not in ("", locked_video),
            desc="NEXT to change the clip while locked")
        satellite.send(f"{SET_SPEED} 2")
        satellite.wait_for(lambda: read_satellite_status(satellite.status).speed == 2.0,
                           desc="the satellite to report double speed")
        write_flag_file(satellite.paused, True)
        satellite.wait_for(lambda: read_satellite_status(satellite.status).paused,
                           desc="the satellite to report paused")
        pos_a = paused_position(read_satellite_status, satellite.status)
        let_seconds_pass(1.2)
        pos_b = published_status(read_satellite_status, satellite.status).position_ms
        assert pos_b == pos_a, f"paused satellite kept playing ({pos_a} -> {pos_b})"
        assert first.video


_THE_MODULE_EVERY_SATELLITE_ON_THE_MACHINE_RUNS = "satellite"


def test_another_sessions_startup_reap_leaves_this_satellite_alone():
    satellite = a_lone_satellite()
    with satellite.launched(library_videos_of("portrait", 2), width=800, height=600):
        satellite.wait_until_playing()

        elsewhere = satellite.folder.parent / "some_other_session"
        reap_orphaned_satellites(
            _THE_MODULE_EVERY_SATELLITE_ON_THE_MACHINE_RUNS,
            [elsewhere / "portrait_status.txt", elsewhere / "landscape_status.txt"],
        )
        let_seconds_pass(2.0)
        assert process_started(satellite.pid) is not None, (
            "another session's startup reap killed this satellite")

        reap_orphaned_satellites(_THE_MODULE_EVERY_SATELLITE_ON_THE_MACHINE_RUNS,
                                 [satellite.status])
        satellite.wait_for(lambda: process_started(satellite.pid) is None,
                           desc="our own reap to clear a satellite stranded on our files")


def test_the_satellite_survives_drawing_the_published_hud(tmp_path):
    videos = library_videos_of("portrait", 2)
    satellite = a_lone_satellite()
    publisher = HudPublisher({"portrait": satellite.hud})

    def publish(locked: bool) -> None:
        publisher.publish_text("portrait", hud_text(hosted_model(
            "portrait", HudModel(funestra="portrait", title="Stand-in slideshow", locked=locked),
            SatelliteState(), in_vr=False, crowned=False, active=True, osr2=None)))

    publish(locked=False)

    with satellite.launched(videos, width=800, height=600, hud=True):
        satellite.wait_until_playing()
        publish(locked=True)
        before = published_status(read_satellite_status, satellite.status).position_ms
        let_seconds_pass(2.0)
        after = published_status(read_satellite_status, satellite.status).position_ms
        assert after != before, (
            f"the satellite stopped publishing after the HUD redrew ({before} -> {after}); "
            "mpv draws the HUD into the video, so playing on is all that can be read of it")


def _images(folder: Path, count: int) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    images = [folder / f"image {i}.png" for i in range(count)]
    for i, image in enumerate(images):
        Image.new("RGB", (480, 640), (60 * i % 256, 90, 160)).save(image)
    return images


def _the_image_on_screen(satellite: LoneSatellite) -> str | None:
    status = read_satellite_status(satellite.status)
    return status.video if status.image else None


def test_a_satellite_holds_an_image_for_the_clip_seconds_it_is_sent_and_under_a_lock():
    satellite = a_lone_satellite()
    images = _images(satellite.sources / "images", 3)
    satellite.send(f"{SET_PACE} 0")

    with satellite.launched(images, width=480, height=640):
        first = satellite.wait_for(lambda: _the_image_on_screen(satellite),
                                   desc="the satellite to show an image")
        let_seconds_pass(6.0)
        assert satellite.video() == first, "an image held for clip seconds of nought moved on"

        satellite.send(f"{SET_PACE} 1")
        satellite.wait_for(lambda: read_satellite_status(satellite.status).video not in ("", first),
                           desc="the image to move on at one clip second")

        satellite.send(LOCK_ON)
        satellite.wait_for(lambda: read_satellite_status(satellite.status).locked,
                           desc="the satellite to lock")
        held = satellite.video()
        let_seconds_pass(3.0)
        assert satellite.video() == held, "a locked image moved on at one clip second"


CLIP_SECONDS_NO_RUN_OUTLASTS = 600


def test_a_frame_put_up_over_an_image_moves_on_when_the_image_would_have():
    satellite = a_lone_satellite()
    images = _images(satellite.sources / "images", 3)
    frames = _images(satellite.sources / "frames", 2)
    satellite.send(f"{SET_PACE} {CLIP_SECONDS_NO_RUN_OUTLASTS}")

    with satellite.launched(images, width=480, height=640):
        first = satellite.wait_for(lambda: _the_image_on_screen(satellite),
                                   desc="the satellite to show an image")
        satellite.send(NEXT)
        second = satellite.wait_for_video(other_than=first)
        for frame in frames:
            satellite.send(f"{SHOW_FRAME} {frame}")
        satellite.send(f"{SET_SPEED} 2")
        satellite.wait_for(lambda: read_satellite_status(satellite.status).speed == 2.0,
                           desc="the satellite to have read every command sent after the frames")
        let_seconds_pass(1.5)
        assert satellite.video() == second, (
            "an image with frames put up over it moved on at the first frame")

        satellite.send(f"{SET_PACE} 1")
        satellite.wait_for(lambda: read_satellite_status(satellite.status).video not in ("", second),
                           desc="the image under the frames to move on at its clip seconds")
