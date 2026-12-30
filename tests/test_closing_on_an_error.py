from __future__ import annotations

import logging
from pathlib import Path

import pytest

from fun_time.closing_on_an_error import WatchingLauncher
from fun_time.session_handoff import (
    VR,
    crossing_progress_path,
    headset_hold_asked,
    hold_the_headset,
    raise_transition_screen,
)

logger = logging.getLogger("fun_time.closing_on_an_error_under_test")


def _raising(error: BaseException):
    def run() -> int:
        raise error
    return run


def _ends(launcher: WatchingLauncher, tmp_path: Path, error: BaseException) -> int:
    return launcher.or_fun_time_says_why(
        _raising(error), state_dir=tmp_path, log_file=tmp_path / "orchestrator.log", log=logger)


def _a_launcher_that_stopped_watching() -> WatchingLauncher:
    launcher = WatchingLauncher(lambda: True)
    launcher.stop_watching()
    return launcher


def test_an_error_the_launcher_no_longer_watches_for_gets_one_window_naming_the_log(
        tmp_path: Path, error_windows_left_up: list[str]):
    assert _ends(_a_launcher_that_stopped_watching(), tmp_path, ValueError("a spoiled file")) == 1

    [said] = error_windows_left_up
    assert said.startswith("Fun Time closed because something in it went wrong.")
    assert said.endswith(str(tmp_path / "orchestrator.log"))


def test_the_log_the_window_names_already_holds_the_error(
        tmp_path: Path, monkeypatch, caplog):
    logged_when_shown: list[str] = []
    monkeypatch.setattr("fun_time.closing_on_an_error.leave_a_fun_time_error_up",
                        lambda _message: logged_when_shown.append(caplog.text))

    with caplog.at_level(logging.ERROR, logger=logger.name):
        _ends(_a_launcher_that_stopped_watching(), tmp_path, ValueError("a spoiled file"))

    [logged] = logged_when_shown
    assert "ValueError: a spoiled file" in logged


def test_an_error_the_launcher_still_watches_for_is_left_to_its_window(
        tmp_path: Path, error_windows_left_up: list[str]):
    with pytest.raises(ValueError, match="a spoiled file"):
        _ends(WatchingLauncher(lambda: True), tmp_path, ValueError("a spoiled file"))

    assert error_windows_left_up == []


def test_a_launcher_that_could_not_be_told_still_shows_the_window_itself(
        tmp_path: Path, error_windows_left_up: list[str]):
    launcher = WatchingLauncher(lambda: False)
    launcher.stop_watching()

    with pytest.raises(ValueError, match="a spoiled file"):
        _ends(launcher, tmp_path, ValueError("a spoiled file"))

    assert error_windows_left_up == []


@pytest.mark.parametrize("deliberate", [SystemExit(3), KeyboardInterrupt()])
def test_an_end_asked_for_shows_no_window(
        tmp_path: Path, error_windows_left_up: list[str], deliberate: BaseException):
    with pytest.raises(type(deliberate)):
        _ends(_a_launcher_that_stopped_watching(), tmp_path, deliberate)

    assert error_windows_left_up == []


def test_nothing_a_crossing_put_up_is_left_over_the_window(tmp_path: Path):
    raise_transition_screen(tmp_path, VR)
    hold_the_headset(tmp_path, stop_runtime=False)

    _ends(_a_launcher_that_stopped_watching(), tmp_path, ValueError("a spoiled file"))

    assert crossing_progress_path(tmp_path).read_text(encoding="utf-8") == "DONE\n"
    assert not headset_hold_asked(tmp_path)
