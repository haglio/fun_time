from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

from shared_ui.loading_panel import render
from shared_ui.loading_relay import LoadingRelay, panel_said

from fun_time import core_placeholder
from fun_time.core_placeholder import stand_unseen_over
from fun_time.window_layout import WindowRect
from tests.integration.integration_support import environment_with_this_checkouts_siblings

RECT = WindowRect(x=10, y=20, width=300, height=400)


def _stood(*, found: int = 777, **kwargs):
    start = MagicMock(return_value=MagicMock(pid=5))
    with patch.object(core_placeholder, "tie_to_this_process"), \
            patch.object(core_placeholder, "wait_for_window_by_title",
                         side_effect=lambda _title, **_kw: found):
        placeholder = stand_unseen_over(RECT, sibling_checkouts="", start=start, **kwargs)
    return placeholder, start


def test_the_placeholder_is_a_process_of_its_own_over_cores_place():
    placeholder, start = _stood()

    argv = start.call_args.args[0]
    assert argv[1:] == ["-m", "fun_time.core_placeholder", "10", "20", "300", "400"]
    assert placeholder.hwnd == 777


def test_taking_it_down_ends_its_process():
    placeholder, _start = _stood()
    placeholder.process.poll.return_value = None

    placeholder.take_it_down()

    placeholder.process.kill.assert_called_once()


class _Feed:
    def __init__(self):
        self.followers = []

    def follow(self, hear):
        self.followers.append(hear)

    def let_go(self, hear):
        self.followers.remove(hear)


def test_a_placeholder_shown_for_origenerators_start_is_handed_each_panel_it_says():
    feed = _Feed()
    placeholder, _start = _stood(showing=feed)
    written = []
    placeholder.process.stdin.write.side_effect = written.append

    for hear in feed.followers:
        hear("a panel")

    assert written == ["a panel\n"]


def test_taking_it_down_stops_handing_it_panels():
    feed = _Feed()
    placeholder, _start = _stood(showing=feed)
    placeholder.process.poll.return_value = None

    placeholder.take_it_down()

    assert feed.followers == []


def test_the_placeholder_draws_the_panel_it_is_handed_as_origenerators_loading_screen_draws_it():
    sent = []
    LoadingRelay(wordmark="Origenerator", icon=None, preview=None, steps=("Starting...",),
                 send=sent.append).say("Starting...")

    assert core_placeholder.image_said(sent[-1]).tobytes() == render(panel_said(sent[-1])).tobytes()


def test_words_that_are_no_panel_draw_nothing():
    assert core_placeholder.image_said("not a panel") is None


def test_the_placeholder_keeps_only_the_latest_line_fun_time_said_and_says_each_arrived():
    said, told = [], []

    core_placeholder.keep_the_latest(["first\n", "second\n"], said, lambda: told.append(list(said)))

    assert told == [["first"], ["second"]]


def test_a_placeholder_that_never_comes_up_is_said_and_fun_time_opens_without_it(caplog):
    with caplog.at_level(logging.WARNING, logger="fun_time.core_placeholder"):
        placeholder, _start = _stood(found=0)

    assert placeholder.hwnd == 0
    assert "was not up within" in caplog.text


def test_standing_the_placeholder_loads_no_tk_into_the_process_that_stands_it():
    loaded = subprocess.run(
        [sys.executable, "-c",
         "import sys\n"
         "from unittest.mock import MagicMock\n"
         "from fun_time import core_placeholder as b\n"
         "from fun_time.window_layout import WindowRect\n"
         "b.tie_to_this_process = lambda _p: None\n"
         "b.wait_for_window_by_title = lambda _t, **_kw: 0\n"
         "b.stand_unseen_over(WindowRect(0, 0, 1, 1), sibling_checkouts='', start=MagicMock())\n"
         "print('tkinter' in sys.modules)\n"],
        capture_output=True, text=True, cwd=str(Path(__file__).resolve().parent.parent),
        env=environment_with_this_checkouts_siblings(), check=False,
    )

    assert loaded.stdout.strip().splitlines()[-1:] == ["False"], loaded.stdout + loaded.stderr
