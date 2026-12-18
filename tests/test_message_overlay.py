from __future__ import annotations

import logging

import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from shared_ui.icons import icon_then_text
from shared_ui.message_shape import (
    ERROR,
    FAVORITE,
    HEARD_MARK,
    INFO,
    MESSAGE_INK,
    MESSAGE_TOP_MARGIN,
    WARNING,
    time_to_read_ms,
)

from fun_time.dashboard_layout import Rect
from fun_time.event_log import FAVORITE as FAVORITE_LEVEL
from fun_time.event_log import MESSAGE, EventRecord
from fun_time.message_overlay import MessageOverlay

_A_SATELLITE = Rect(100, 50, 1000, 800)


class _Stacking:
    def __init__(self) -> None:
        self.asked: list[int] = []

    def __call__(self, _own: int, beneath: int) -> bool:
        self.asked.append(beneath)
        return True


@pytest.fixture
def stacking() -> _Stacking:
    return _Stacking()


@pytest.fixture
def overlay(stacking):
    made = MessageOverlay(stack=stacking)
    yield made
    made.shutdown()


def test_a_message_sits_directly_on_its_funestra_so_a_window_over_the_funestra_covers_it(
        overlay, stacking):
    overlay.flash(_record("Videos only"), _A_SATELLITE, window=4242)

    assert (stacking.asked, bool(overlay.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)) == (
        [4242], False)


def _once_read(overlay: MessageOverlay) -> QTimer:
    return overlay.findChild(QTimer, "once read")


def _record(message: str, level: int = MESSAGE, mark: str = "") -> EventRecord:
    return EventRecord(1.0, level, "portrait", message, mark=mark)


@pytest.mark.parametrize("said", ["Videos only", "Including no other items, so this one stays "
                                                "up a while longer than a word or two would"])
def test_a_message_stays_up_as_long_as_its_words_take_to_read(overlay, said):
    overlay.flash(_record(said), _A_SATELLITE)

    assert _once_read(overlay).interval() == time_to_read_ms(said), (
        "the reading time of its words, the same rule a message over Origenerator's own "
        "slideshow follows")


@pytest.mark.parametrize(("level", "kind"), [(MESSAGE, INFO), (logging.WARNING, WARNING),
                                             (logging.ERROR, ERROR), (FAVORITE_LEVEL, FAVORITE)])
def test_a_message_is_drawn_in_the_color_of_its_kind(overlay, level, kind):
    overlay.flash(_record("scene one", level), _A_SATELLITE)

    assert f"color: {QColor(*MESSAGE_INK[kind]).name()};" in overlay.styleSheet()


def test_a_message_that_answers_what_was_said_starts_with_the_microphone(overlay):
    overlay.flash(_record("Locked", mark=HEARD_MARK), _A_SATELLITE)

    assert overlay.text() == icon_then_text(HEARD_MARK, "Locked", color=QColor(*MESSAGE_INK[INFO]),
                                            size=overlay.fontMetrics().height())


def test_a_message_with_no_mark_is_its_plain_text(overlay):
    overlay.flash(_record("Videos only"), _A_SATELLITE)

    assert overlay.text() == "Videos only"


def test_a_message_too_long_for_its_funestra_is_elided_to_fit(overlay):
    narrow = Rect(0, 0, 300, 800)

    overlay.flash(_record("an answer that runs on and on about every change it made, far "
                          "longer than any Funestra is wide"), narrow)

    assert (overlay.width() <= narrow.width - 2 * MESSAGE_TOP_MARGIN,
            "…" in overlay.text()) == (True, True)


def test_a_message_sits_at_the_top_center_of_its_funestra(overlay):
    overlay.flash(_record("Videos only"), _A_SATELLITE)

    assert (overlay.x(), overlay.y()) == (
        _A_SATELLITE.x + (_A_SATELLITE.width - overlay.width()) // 2,
        _A_SATELLITE.y + MESSAGE_TOP_MARGIN)


def _staying(message: str) -> EventRecord:
    return EventRecord(1.0, MESSAGE, "portrait", message, stays=True)


def test_a_message_that_stays_up_is_not_hidden_after_its_reading_time(overlay):
    overlay.flash(_staying("Request: no hat"), _A_SATELLITE)

    assert (overlay.text(), _once_read(overlay).isActive()) == ("Request: no hat", False)


def test_a_message_flashed_over_one_that_stays_up_gives_way_back_to_it_once_read(overlay):
    overlay.flash(_staying("working out no hat"), _A_SATELLITE)
    overlay.flash(_record("Videos only"), _A_SATELLITE)

    _once_read(overlay).timeout.emit()

    assert (overlay.text(), overlay.isHidden()) == ("working out no hat", False)


def test_the_end_of_a_message_that_stayed_up_takes_it_down(overlay):
    overlay.flash(_staying("working out no hat"), _A_SATELLITE)

    overlay.flash(_staying(""), _A_SATELLITE)

    assert overlay.isHidden()


def test_a_message_read_after_the_one_that_stayed_up_ended_is_hidden_once_read(overlay):
    overlay.flash(_staying("working out no hat"), _A_SATELLITE)
    overlay.flash(_staying(""), _A_SATELLITE)
    overlay.flash(_record("Hat taken off"), _A_SATELLITE)

    _once_read(overlay).timeout.emit()

    assert overlay.isHidden()
