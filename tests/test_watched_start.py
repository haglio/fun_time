from __future__ import annotations

import contextlib
import logging
import threading
from concurrent.futures import Future
from pathlib import Path

import pytest

from fun_time.overlay_progress import CANCEL_FILENAME, PhaseProgress, StartupCancelled
from fun_time.watched_start import (
    ESC_IS_LEFT_TO_THE_START_S,
    STALLED_AFTER_S,
    StartupStalled,
    _where_it_is,
    watched,
)


class _Time:
    def __init__(self) -> None:
        self.now = 0.0
        self.as_it_passes = lambda now: None

    def __call__(self) -> float:
        return self.now

    def wait(self, _work: Future) -> None:
        self.now += 1.0
        self.as_it_passes(self.now)


@contextlib.contextmanager
def _a_folder_read_that_never_returns():
    returned = threading.Event()
    try:
        yield returned.wait
    finally:
        returned.set()


def _progress(tmp_path: Path) -> PhaseProgress:
    progress = PhaseProgress(tmp_path / "progress.txt", cancel_file=tmp_path / CANCEL_FILENAME,
                             hint="Press Esc")
    progress.advance("services")
    return progress


def _press_esc(tmp_path: Path) -> None:
    (tmp_path / CANCEL_FILENAME).write_text("cancel\n", encoding="utf-8")


def test_a_start_that_finishes_gives_back_what_it_made(tmp_path):
    assert watched(lambda: "the session", _progress(tmp_path)) == "the session"


def test_a_start_that_fails_says_so_in_its_own_words(tmp_path):
    def fails():
        raise OSError("a made-up fault")

    with pytest.raises(OSError, match="a made-up fault"):
        watched(fails, _progress(tmp_path))


def test_esc_ends_a_start_stuck_in_a_folder_read(tmp_path):
    time = _Time()
    time.as_it_passes = lambda now: _press_esc(tmp_path) if now == 10.0 else None

    with _a_folder_read_that_never_returns() as stuck, pytest.raises(StartupCancelled):
        watched(stuck, _progress(tmp_path), clock=time, wait=time.wait)

    assert time.now <= 10.0 + ESC_IS_LEFT_TO_THE_START_S + 1.0


def test_a_start_that_stops_moving_ends_naming_what_the_loading_screen_said(tmp_path):
    time = _Time()

    with _a_folder_read_that_never_returns() as stuck, pytest.raises(StartupStalled) as stalled:
        watched(stuck, _progress(tmp_path), clock=time, wait=time.wait)

    assert STALLED_AFTER_S <= time.now <= STALLED_AFTER_S + 1.0
    assert stalled.value.why == (
        "Fun Time stopped starting up: “Preparing services...” never finished.")


def test_a_start_that_goes_on_to_its_next_step_is_given_the_whole_wait_again(tmp_path):
    time, progress = _Time(), _progress(tmp_path)
    time.as_it_passes = lambda now: (
        progress.announce("companions") if now == STALLED_AFTER_S - 1.0 else None)

    with _a_folder_read_that_never_returns() as stuck, pytest.raises(StartupStalled) as stalled:
        watched(stuck, progress, clock=time, wait=time.wait)

    assert time.now >= 2 * STALLED_AFTER_S - 1.0
    assert "Launching companions..." in stalled.value.why


def test_a_start_given_up_on_launches_nothing_more_when_its_folder_read_returns(tmp_path):
    time, progress = _Time(), _progress(tmp_path)

    with _a_folder_read_that_never_returns() as stuck, pytest.raises(StartupStalled):
        watched(stuck, progress, clock=time, wait=time.wait)

    with pytest.raises(StartupCancelled):
        progress.advance("companions")


def test_a_start_given_up_on_logs_where_its_thread_was_stuck(tmp_path, caplog):
    time = _Time()

    with _a_folder_read_that_never_returns() as stuck:
        def reading_the_main_list():
            stuck()

        with caplog.at_level(logging.ERROR, logger="fun_time"), pytest.raises(StartupStalled):
            watched(reading_the_main_list, _progress(tmp_path), clock=time, wait=time.wait)

    assert "reading_the_main_list" in caplog.text


def test_where_a_thread_was_says_when_it_had_already_ended():
    finished = threading.Thread(target=lambda: None)
    finished.start()
    finished.join()
    assert _where_it_is(finished) == "(the thread had ended)\n"
