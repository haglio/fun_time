from __future__ import annotations

import threading
from pathlib import Path

from funestra.file_channel import publish_whole
from funestra.osr2_visualizer import DriveHud, publish_drive

from fun_time.genau_news import GenauNews


class Reads:
    def __init__(self) -> None:
        self.done = threading.Event()

    def after(self, news: GenauNews, publish) -> bool:
        self.done.clear()
        publish()
        self.done.wait()
        return news.heard()


def _status(path: Path, text: str) -> None:
    publish_whole(path, text)


def test_genau_says_what_it_shows_without_fun_time_reading_on_a_clock(tmp_path):
    status, drive = tmp_path / "genau_status.txt", tmp_path / "genau_drive.txt"
    _status(status, "locked=0\nshape=sine\n")
    reads = Reads()
    news = GenauNews(status, drive, on_read=reads.done.set)
    try:
        assert news.status().shape == "sine"
        assert reads.after(news, lambda: _status(status, "locked=0\nshape=sawtooth\n")) is True
        assert news.status().shape == "sawtooth"
        assert news.heard() is False
    finally:
        news.close()


def test_only_the_moving_moment_of_a_stroke_is_no_news_for_the_hud(tmp_path):
    status, drive = tmp_path / "genau_status.txt", tmp_path / "genau_drive.txt"
    _status(status, "locked=0\nposition_ms=10\nspeed=1.000\nread_at=1.000\n")
    reads = Reads()
    news = GenauNews(status, drive, on_read=reads.done.set)
    try:
        moved = reads.after(news, lambda: _status(
            status, "locked=0\nposition_ms=110\nspeed=1.000\nread_at=1.100\n"))
        assert (moved, news.status().moment.position_ms) == (False, 110)
    finally:
        news.close()


def test_genaus_drive_readout_is_news_the_moment_genau_publishes_it(tmp_path):
    status, drive = tmp_path / "genau_status.txt", tmp_path / "genau_drive.txt"
    reads = Reads()
    news = GenauNews(status, drive, on_read=reads.done.set)
    try:
        assert news.drive() is None
        assert reads.after(news, lambda: publish_drive(
            drive, DriveHud(speed=50, amplitude=60, center=40, advance_interval=7))) is True
        assert (news.drive().amplitude, news.drive().center) == (60, 40)
    finally:
        news.close()


def test_genau_never_having_spoken_reads_as_genau_at_rest(tmp_path):
    news = GenauNews(tmp_path / "genau_status.txt", tmp_path / "genau_drive.txt")
    try:
        assert (news.published_status(), news.status().locked) == (None, True)
    finally:
        news.close()
