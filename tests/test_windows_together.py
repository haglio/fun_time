from __future__ import annotations

from unittest.mock import patch

import pytest
from app_support.testing import StandInWindows

from fun_time.calls_in_turn import AtOnce
from fun_time.command_answering import LOOP_COMMANDS
from fun_time.dashboard_actions import DASHBOARD_CAME_TO_THE_FRONT
from fun_time.fun_time_windows import ChildPids, FunTimeWindows
from fun_time.rfb_modes import RfbMode
from fun_time.windows_together import KEEP_OUT_OF_ALT_TAB_EVERY_S, WindowsTogether

DASHBOARD, MAIN, PORTRAIT, LANDSCAPE, BROWSER, CORE, STRANGER = 1, 2, 3, 4, 5, 6, 99
SEEN = {"dashboard": DASHBOARD, "main_funestra": MAIN, "portrait": PORTRAIT,
        "landscape": LANDSCAPE, "origenerator": CORE}


@pytest.fixture(autouse=True)
def _every_window_named_is_open():
    with patch("fun_time.fun_time_windows.window_exists", return_value=True):
        yield


def _fun_times_windows(windows: StandInWindows, *, stack: list[int] | None = None) -> FunTimeWindows:
    return FunTimeWindows(pids=ChildPids(), rfb_hwnd=BROWSER, hwnds_seen_while_visible=SEEN,
                          calls=AtOnce(), windows=windows,
                          stack=None if stack is None else lambda: stack)


def _brought_forward(windows: StandInWindows) -> set[int]:
    return {step[1] for step in windows.done if step[0] in ("under", "raise")}


def test_every_fun_time_window_but_the_dashboard_leaves_alt_tab():
    windows = StandInWindows()
    _fun_times_windows(windows).keep_out_of_alt_tab()
    assert windows.out_of_alt_tab == {MAIN, PORTRAIT, LANDSCAPE, BROWSER, CORE}


def test_the_end_of_fun_time_lets_every_window_back_into_alt_tab():
    windows = StandInWindows()
    fun_time = _fun_times_windows(windows)
    fun_time.keep_out_of_alt_tab()
    fun_time.let_back_into_alt_tab()
    assert windows.out_of_alt_tab == set()


def test_picking_the_dashboard_brings_every_window_showing_with_it():
    windows = StandInWindows()
    _fun_times_windows(windows).bring_forward_with(DASHBOARD, RfbMode.RFB)
    assert _brought_forward(windows) == {MAIN, PORTRAIT, LANDSCAPE, BROWSER}


def test_core_comes_forward_only_while_it_has_the_browsers_place():
    windows = StandInWindows()
    _fun_times_windows(windows).bring_forward_with(DASHBOARD, RfbMode.ORIGENERATOR)
    assert CORE in _brought_forward(windows)


def test_the_log_says_which_window_was_picked_and_how_many_others_still_sit_among_them(caplog):
    windows = StandInWindows()
    fun_time = FunTimeWindows(
        pids=ChildPids(), rfb_hwnd=BROWSER, hwnds_seen_while_visible=SEEN, calls=AtOnce(),
        windows=windows,
        stack=lambda: [STRANGER, DASHBOARD, MAIN, STRANGER + 1, PORTRAIT, LANDSCAPE, BROWSER])
    with caplog.at_level("INFO", logger="fun_time.fun_time_windows"):
        fun_time.bring_forward_with(DASHBOARD, RfbMode.RFB)
    assert ("You picked the Dashboard, and 1 other program's window still sits among "
            "Fun Time's 5 windows") in caplog.text
    assert "the Main Funestra was brought forward" in caplog.text


def test_the_log_says_when_a_window_of_another_program_is_picked(caplog):
    windows = StandInWindows()
    with caplog.at_level("INFO", logger="fun_time.fun_time_windows"):
        _fun_times_windows(windows).bring_forward_with(STRANGER, RfbMode.RFB)
    assert (f"Another program's window came to the front: window {STRANGER}; "
            f"the Dashboard is window {DASHBOARD}") in caplog.text


def test_picking_a_window_of_another_program_brings_nothing_forward():
    windows = StandInWindows()
    assert _fun_times_windows(windows).bring_forward_with(STRANGER, RfbMode.RFB) is None
    assert windows.done == []


def test_a_window_he_minimized_comes_back_with_the_dashboard():
    windows = StandInWindows(minimized={MAIN})
    _fun_times_windows(windows).bring_forward_with(DASHBOARD, RfbMode.RFB)
    assert ("restore", MAIN) in windows.done


def test_a_window_minimized_with_its_own_minimize_button_comes_back_with_the_dashboard():
    windows = StandInWindows()
    fun_time = _fun_times_windows(windows)
    with patch("fun_time.fun_time_windows.minimize_window"):
        fun_time.park("main_funestra")
    windows.minimized.add(MAIN)
    fun_time.bring_forward_with(DASHBOARD, RfbMode.RFB)
    assert ("restore", MAIN) in windows.done


def test_a_window_fun_time_minimized_for_its_mode_stays_minimized():
    windows = StandInWindows()
    fun_time = _fun_times_windows(windows)
    fun_time.clock = lambda: 0.0
    fun_time.hide_after_settle("main_funestra")
    fun_time.clock = lambda: 60.0
    with patch("fun_time.fun_time_windows.minimize_window"):
        fun_time.flush_pending_hides()
    windows.minimized.add(MAIN)
    fun_time.bring_forward_with(DASHBOARD, RfbMode.RFB)
    assert ("restore", MAIN) not in windows.done


def test_a_window_fun_time_shows_again_comes_back_with_the_dashboard_once_more():
    windows = StandInWindows()
    fun_time = _fun_times_windows(windows)
    with patch("fun_time.fun_time_windows.minimize_window"), \
         patch("fun_time.fun_time_windows.restore_window"):
        fun_time.park("main_funestra")
        fun_time.restore_parked()
    windows.minimized.add(MAIN)
    fun_time.bring_forward_with(DASHBOARD, RfbMode.RFB)
    assert ("restore", MAIN) in windows.done


class _Picks:
    def __init__(self, *picked: int, in_front: int = 0) -> None:
        self.picked = list(picked)
        self.in_front = in_front
        self.started = self.stopped = False

    def now_in_front(self) -> int:
        return self.in_front

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True

    def take_all(self) -> list[int]:
        picked, self.picked = self.picked, []
        return picked


class _Answering:
    def __init__(self, windows: FunTimeWindows) -> None:
        self.window_work = type("WindowWork", (), {"windows": windows})()
        self.state = type("State", (), {"rfb_mode": RfbMode.RFB})()


def test_the_loop_brings_the_windows_forward_when_one_of_them_is_picked():
    windows = StandInWindows()
    together = WindowsTogether(_Picks(DASHBOARD))
    together.tick(0.0, _Answering(_fun_times_windows(windows)))
    assert _brought_forward(windows) == {MAIN, PORTRAIT, LANDSCAPE, BROWSER}


def test_a_pick_followed_at_once_by_the_switcher_coming_to_the_front_still_counts():
    switcher = 77
    windows = StandInWindows(on_top={switcher})
    together = WindowsTogether(_Picks(DASHBOARD, switcher, in_front=DASHBOARD))
    together.tick(0.0, _Answering(_fun_times_windows(windows)))
    assert _brought_forward(windows) == {MAIN, PORTRAIT, LANDSCAPE, BROWSER}


def test_a_window_alt_tab_raises_without_the_keyboard_brings_the_others_forward():
    windows = StandInWindows(stacked=[DASHBOARD, STRANGER, MAIN, PORTRAIT, LANDSCAPE, BROWSER])
    together = WindowsTogether(_Picks(in_front=STRANGER))
    together.tick(0.0, _Answering(_fun_times_windows(windows)))
    assert _brought_forward(windows) == {MAIN, PORTRAIT, LANDSCAPE, BROWSER}


def test_a_window_raised_that_way_brings_the_others_forward_once():
    windows = StandInWindows(stacked=[DASHBOARD, STRANGER, MAIN, PORTRAIT, LANDSCAPE, BROWSER])
    answering = _Answering(_fun_times_windows(windows))
    together = WindowsTogether(_Picks(in_front=STRANGER))
    together.tick(0.0, answering)
    moves = len(windows.stacking())
    together.tick(0.05, answering)
    assert len(windows.stacking()) == moves


def test_alt_tab_keeping_the_keyboard_on_its_own_window_still_counts_as_a_pick():
    switcher = 77
    windows = StandInWindows(on_top={switcher}, stacked=[switcher, STRANGER, DASHBOARD, MAIN, PORTRAIT, LANDSCAPE, BROWSER])
    answering = _Answering(_fun_times_windows(windows))
    picks = _Picks(in_front=STRANGER)
    together = WindowsTogether(picks)
    together.tick(0.0, answering)
    picks.in_front = switcher
    windows.stacked = [switcher, DASHBOARD, STRANGER, MAIN, PORTRAIT, LANDSCAPE, BROWSER]
    together.tick(0.05, answering)
    assert _brought_forward(windows) == {MAIN, PORTRAIT, LANDSCAPE, BROWSER}


def test_nothing_comes_forward_while_the_window_in_front_is_above_every_fun_time_window():
    windows = StandInWindows(stacked=[STRANGER, DASHBOARD, MAIN, PORTRAIT, LANDSCAPE, BROWSER])
    together = WindowsTogether(_Picks(in_front=STRANGER))
    together.tick(0.0, _Answering(_fun_times_windows(windows)))
    assert windows.stacking() == []


def test_the_loop_puts_windows_back_out_of_alt_tab_once_a_second():
    windows = StandInWindows()
    answering = _Answering(_fun_times_windows(windows))
    together = WindowsTogether(_Picks())
    together.tick(0.0, answering)
    windows.out_of_alt_tab.clear()
    together.tick(KEEP_OUT_OF_ALT_TAB_EVERY_S / 2, answering)
    assert windows.out_of_alt_tab == set()
    together.tick(KEEP_OUT_OF_ALT_TAB_EVERY_S, answering)
    assert MAIN in windows.out_of_alt_tab


def test_the_watch_starts_and_stops_with_the_loop():
    picks = _Picks()
    together = WindowsTogether(picks)
    together.start()
    together.stop()
    assert picks.started
    assert picks.stopped


def test_with_no_watch_the_loop_does_nothing():
    together = WindowsTogether(None)
    together.start()
    together.tick(0.0, None)
    together.stop()


def test_the_dashboard_brought_in_front_of_another_program_brings_every_window_showing_with_it():
    windows = StandInWindows()
    fun_time = _fun_times_windows(
        windows, stack=[DASHBOARD, STRANGER, MAIN, PORTRAIT, LANDSCAPE, BROWSER])
    LOOP_COMMANDS[DASHBOARD_CAME_TO_THE_FRONT](_Answering(fun_time), None)
    assert _brought_forward(windows) == {MAIN, PORTRAIT, LANDSCAPE, BROWSER}


def test_the_dashboard_coming_to_the_front_with_nothing_else_among_fun_times_windows_moves_nothing():
    windows = StandInWindows()
    fun_time = _fun_times_windows(
        windows, stack=[STRANGER, DASHBOARD, MAIN, PORTRAIT, LANDSCAPE, BROWSER])
    LOOP_COMMANDS[DASHBOARD_CAME_TO_THE_FRONT](_Answering(fun_time), None)
    assert windows.stacking() == []
