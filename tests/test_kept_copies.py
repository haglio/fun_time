from __future__ import annotations

import shutil
import threading
from pathlib import Path

import pytest

from tests.integration.kept_copies import DriveStoppedAnswering, KeptCopies
from tests.made_up_clocks import SleepDrivenClock, a_ticking_clock


def _a_video(folder: Path, name: str = "one.mp4", body: bytes = b"made up") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    video = folder / name
    video.write_bytes(body)
    return video


def _counting(copies):
    def copy(src, dest, moved):
        copies.append(Path(src).name)
        shutil.copyfile(src, dest)
    return copy


def test_a_copy_that_stops_moving_fails_with_how_long_it_stood_still(tmp_path):
    released = threading.Event()

    def stuck(src, dest, moved):
        released.wait()

    kept = KeptCopies(tmp_path / "kept", copy=stuck, stall_s=0.05, now=a_ticking_clock())
    try:
        with pytest.raises(DriveStoppedAnswering, match=r"0\.05s"):
            kept.copy_of(_a_video(tmp_path / "library"), Path("one.mp4"))
    finally:
        released.set()


def test_a_copy_that_keeps_moving_is_never_cut_off_however_long_it_takes(tmp_path):
    clock = SleepDrivenClock()

    def slow_but_moving(src, dest, moved):
        for _ in range(20):
            clock.sleep(0.04)
            moved(1)
        shutil.copyfile(src, dest)

    kept = KeptCopies(tmp_path / "kept", copy=slow_but_moving, stall_s=0.05, now=clock.monotonic)

    copy = kept.copy_of(_a_video(tmp_path / "library"), Path("sub") / "one.mp4")

    assert copy.read_bytes() == b"made up"
    assert copy.relative_to(tmp_path / "kept").parts[1:] == ("sub", "one.mp4")


def test_a_kept_video_is_not_copied_again_in_a_later_run(tmp_path):
    copies = []
    video = _a_video(tmp_path / "library")

    first = KeptCopies(tmp_path / "kept", copy=_counting(copies)).copy_of(video, Path("one.mp4"))
    later = KeptCopies(tmp_path / "kept", copy=_counting(copies))
    again = later.copy_of(video, Path("one.mp4"))

    assert first == again
    assert copies == ["one.mp4"]
    assert later.holds(Path("one.mp4"))
    assert not later.holds(Path("two.mp4"))
    assert not later.took_one_this_run


def test_a_copy_cut_off_midway_is_never_taken_for_a_kept_video(tmp_path):
    def broken(src, dest, moved):
        Path(dest).write_bytes(b"half")
        raise OSError("the drive went away")

    kept = KeptCopies(tmp_path / "kept", copy=broken)

    with pytest.raises(OSError, match="went away"):
        kept.copy_of(_a_video(tmp_path / "library"), Path("one.mp4"))

    assert not kept.holds(Path("one.mp4"))


def test_only_the_newest_copies_are_kept(tmp_path):
    kept = KeptCopies(tmp_path / "kept", kept_at_most=2)
    for name in ("first.mp4", "second.mp4", "third.mp4"):
        kept.copy_of(_a_video(tmp_path / "library", name), Path(name))

    kept.forget_all_but_the_newest()

    assert [kept.holds(Path(name)) for name in ("first.mp4", "second.mp4", "third.mp4")] == [False, True, True]


def test_the_default_copy_moves_every_byte(tmp_path):
    body = bytes(range(256)) * 5000
    kept = KeptCopies(tmp_path / "kept")

    copy = kept.copy_of(_a_video(tmp_path / "library", body=body), Path("one.mp4"))

    assert copy.read_bytes() == body
