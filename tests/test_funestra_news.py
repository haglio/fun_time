from __future__ import annotations

import os
import threading
from pathlib import Path

from app_support import broker_state
from app_support.bell import ring
from app_support.broker_state import BrokerState
from app_support.osr2_device import Osr2Mode
from funestra.file_channel import publish_whole
from funestra.messages import MessageWriter
from funestra.modes import MessageLevel
from funestra.osr2_visualizer import DriveHud, publish_drive

from fun_time.fun_time_funestras import FunTimeFunestra
from fun_time.funestra_news import FunestraNews
from fun_time_vr.layout import LAYOUT_FILENAME, Layout, write_layout


class Reads:
    def __init__(self) -> None:
        self.done = threading.Event()

    def after(self, news: FunestraNews, publish) -> bool:
        self.done.clear()
        publish()
        self.done.wait()
        return news.heard()


def _status(path: Path, text: str) -> None:
    publish_whole(path, text)


def _news(tmp_path: Path, **kwargs) -> FunestraNews:
    return FunestraNews(
        genau_status_file=tmp_path / "genau_status.txt",
        genau_drive_file=tmp_path / "genau_drive.txt",
        main_funestra_status_file=tmp_path / "main_funestra_status.txt",
        satellite_status_files={f: tmp_path / f"{f.label}_status.txt"
                                for f in FunTimeFunestra.SATELLITES},
        hosted_hud_files={f: tmp_path / f"origenerator_{f.label}_hud.json"
                          for f in FunTimeFunestra.SATELLITES},
        **kwargs)


def test_genau_says_what_it_shows_without_fun_time_reading_on_a_clock(tmp_path):
    status = tmp_path / "genau_status.txt"
    _status(status, "locked=0\nshape=sine\n")
    reads = Reads()
    news = _news(tmp_path, on_read=reads.done.set)
    try:
        assert news.status().shape == "sine"
        assert reads.after(news, lambda: _status(status, "locked=0\nshape=sawtooth\n")) is True
        assert news.status().shape == "sawtooth"
        assert news.heard() is False
    finally:
        news.close()


def test_only_the_moving_moment_of_a_stroke_is_no_news_for_the_hud(tmp_path):
    status = tmp_path / "genau_status.txt"
    _status(status, "locked=0\nposition_ms=10\nspeed=1.000\nread_at=1.000\n")
    reads = Reads()
    news = _news(tmp_path, on_read=reads.done.set)
    try:
        moved = reads.after(news, lambda: _status(
            status, "locked=0\nposition_ms=110\nspeed=1.000\nread_at=1.100\n"))
        assert (moved, news.status().moment.position_ms) == (False, 110)
    finally:
        news.close()


def test_genaus_drive_readout_is_news_the_moment_genau_publishes_it(tmp_path):
    drive = tmp_path / "genau_drive.txt"
    reads = Reads()
    news = _news(tmp_path, on_read=reads.done.set)
    try:
        assert news.drive() is None
        assert reads.after(news, lambda: publish_drive(
            drive, DriveHud(speed=50, amplitude=60, center=40, advance_interval=7))) is True
        assert (news.drive().amplitude, news.drive().center) == (60, 40)
    finally:
        news.close()


def test_genau_never_having_spoken_reads_as_genau_at_rest(tmp_path):
    news = _news(tmp_path)
    try:
        assert (news.published_status(), news.status().locked) == (None, True)
    finally:
        news.close()


def test_the_main_funestra_says_what_it_plays_without_fun_time_reading_on_a_clock(tmp_path):
    reads = Reads()
    news = _news(tmp_path, on_read=reads.done.set)
    try:
        assert news.main_funestra_status().video == ""
        assert reads.after(news, lambda: _status(
            tmp_path / "main_funestra_status.txt", "video=one.mp4\nspeed=1.0\nlocked=1\n")) is True
        assert (news.main_funestra_status().video, news.main_funestra_status().locked) == (
            "one.mp4", True)
    finally:
        news.close()


def test_a_status_that_cannot_be_read_keeps_the_last_one_heard(tmp_path):
    reads = Reads()
    news = _news(tmp_path, on_read=reads.done.set)
    main = tmp_path / "main_funestra_status.txt"
    try:
        reads.after(news, lambda: _status(main, "video=one.mp4\nspeed=1.5\n"))
        main.unlink()
        reads.after(news, lambda: ring(main))
        assert (news.main_funestra_status().video, news.main_funestra_status().speed) == (
            "one.mp4", 1.5)
    finally:
        news.close()


def test_each_satellite_says_what_it_plays(tmp_path):
    reads = Reads()
    news = _news(tmp_path, on_read=reads.done.set)
    try:
        assert reads.after(news, lambda: _status(
            tmp_path / f"{FunTimeFunestra.PORTRAIT.label}_status.txt", "video=two.mp4\nspeed=1.0\n")) is True
        assert (news.satellite_status(FunTimeFunestra.PORTRAIT).video,
                news.satellite_status(FunTimeFunestra.LANDSCAPE).video) == ("two.mp4", "")
    finally:
        news.close()


def test_what_the_funestras_report_is_heard_once_each_time_one_of_them_says_it(tmp_path):
    reads = Reads()
    news = _news(tmp_path, on_read=reads.done.set)
    try:
        first = news.reports_heard()
        reads.after(news, lambda: _status(
            tmp_path / "main_funestra_status.txt", "video=one.mp4\nspeed=1.5\n"))
        assert (first, news.reports_heard(), news.reports_heard(), news.reports().main.speed) == (
            True, True, False, 1.5)
    finally:
        news.close()


def test_the_headsets_layout_is_news_the_moment_the_headset_saves_it(tmp_path):
    reads = Reads()
    news = _news(tmp_path, headset_layout_file=tmp_path / LAYOUT_FILENAME,
                 on_read=reads.done.set)
    try:
        assert news.reports().headset_layout is None
        reads.after(news, lambda: write_layout(tmp_path / LAYOUT_FILENAME, Layout(tilt_deg=5.0)))
        assert news.reports().headset_layout == '{"tilt_deg":5.0}'
    finally:
        news.close()


def test_a_funestras_notice_is_news_the_moment_it_is_said(tmp_path):
    notice = tmp_path / "main_funestra_notice.txt"
    reads = Reads()
    news = _news(tmp_path, notice_files=[notice], on_read=reads.done.set)
    try:
        before = news.notice_rang(notice)
        reads.after(news, lambda: MessageWriter(notice).say(
            "full video not available", level=MessageLevel.WARNING))
        assert (before, news.notice_rang(notice), news.notice_rang(notice)) == (False, True, False)
    finally:
        news.close()


def test_origenerator_says_its_start_failed_the_moment_it_writes_so(tmp_path):
    status = tmp_path / "origenerator_status.txt"
    reads = Reads()
    news = _news(tmp_path, origenerator_status_file=status, on_read=reads.done.set)
    try:
        reads.after(news, lambda: _status(status, "ready=1\ncore_ready=1\nstart_failed=TypeError: example\n"))
        assert news.origenerator_says().start_failed == "TypeError: example"
    finally:
        news.close()


def test_origenerator_says_whether_core_is_ready_without_fun_time_reading_on_a_clock(tmp_path):
    status = tmp_path / "origenerator_status.txt"
    reads = Reads()
    news = _news(tmp_path, origenerator_status_file=status, on_read=reads.done.set)
    try:
        said_before = news.origenerator_says()
        reads.after(news, lambda: _status(status, "core_ready=0\n"))
        said_waiting = news.origenerator_says()
        reads.after(news, lambda: _status(status, "core_ready=1\n"))
        assert ((said_before.has_published, said_waiting.has_published, said_waiting.core_waits),
                news.origenerator_says().core_waits) == ((False, True, True), False)
    finally:
        news.close()


def test_what_the_broker_says_is_news_for_the_hud_the_moment_it_says_it(tmp_path):
    said = tmp_path / "broker_state.txt"
    reads = Reads()
    news = _news(tmp_path, broker_state_file=said, on_read=reads.done.set)
    try:
        before = news.broker()
        heard = reads.after(news, lambda: broker_state.publish(
            said, BrokerState(pid=os.getpid(), mode=Osr2Mode.AUTO, trouble=None)))
        assert (before, heard, news.broker()) == (
            None, True, BrokerState(pid=os.getpid(), mode=Osr2Mode.AUTO, trouble=None))
    finally:
        news.close()
