from __future__ import annotations

from unittest.mock import patch

import pytest
from app_support.testing import StandInWindows
from app_support.window_family import KEEP_OUT_OF_ALT_TAB_EVERY_S

from fun_time.calls_in_turn import AtOnce
from fun_time.command_answering import LOOP_COMMANDS
from fun_time.dashboard_actions import DASHBOARD_CAME_TO_THE_FRONT
from fun_time.fun_time_windows import ChildPids, FunTimeWindows
from fun_time.windows_together import WindowsTogether

DASHBOARD, MAIN, PORTRAIT, LANDSCAPE, CORE, PLACEHOLDER, STRANGER = 1, 2, 3, 4, 5, 6, 99
SEEN = {"dashboard": DASHBOARD, "main_funestra": MAIN, "portrait": PORTRAIT,
        "landscape": LANDSCAPE, "origenerator": CORE}


@pytest.fixture(autouse=True)
def _every_window_named_is_open():
    with patch("fun_time.fun_time_windows.window_exists", return_value=True):
        yield


def _fun_times_windows(windows: StandInWindows) -> FunTimeWindows:
    return FunTimeWindows(pids=ChildPids(), hwnds_seen_while_visible=SEEN,
                          calls=AtOnce(), windows=windows)


def _brought_forward(windows: StandInWindows) -> set[int]:
    return {step[1] for step in windows.done if step[0] in ("under", "raise")}


def test_every_fun_time_window_but_the_dashboard_leaves_alt_tab():
    windows = StandInWindows()
    _fun_times_windows(windows).keep_out_of_alt_tab()
    assert windows.out_of_alt_tab == {MAIN, PORTRAIT, LANDSCAPE, CORE}


def test_the_end_of_fun_time_lets_every_window_back_into_alt_tab():
    windows = StandInWindows()
    fun_time = _fun_times_windows(windows)
    fun_time.keep_out_of_alt_tab()
    fun_time.let_back_into_alt_tab()
    assert windows.out_of_alt_tab == set()


def test_picking_the_dashboard_brings_every_window_showing_with_it():
    windows = StandInWindows()
    _fun_times_windows(windows).bring_forward_with(DASHBOARD, core_shows=False)
    assert _brought_forward(windows) == {MAIN, PORTRAIT, LANDSCAPE}


def test_the_placeholder_over_cores_place_comes_forward_with_the_rest():
    windows = StandInWindows()
    fun_time = _fun_times_windows(windows)
    fun_time.cover_cores_place(PLACEHOLDER)
    fun_time.bring_forward_with(DASHBOARD, core_shows=False)
    assert PLACEHOLDER in _brought_forward(windows)


def test_picking_the_placeholder_over_cores_place_brings_the_rest_with_it():
    windows = StandInWindows()
    fun_time = _fun_times_windows(windows)
    fun_time.cover_cores_place(PLACEHOLDER)
    fun_time.bring_forward_with(PLACEHOLDER, core_shows=False)
    assert _brought_forward(windows) == {DASHBOARD, MAIN, PORTRAIT, LANDSCAPE}


def test_core_comes_forward_only_once_it_shows():
    windows = StandInWindows()
    _fun_times_windows(windows).bring_forward_with(DASHBOARD, core_shows=True)
    assert CORE in _brought_forward(windows)


def test_core_seated_during_a_pause_sits_just_under_the_highest_fun_time_window():
    windows = StandInWindows(stacked=[STRANGER, PORTRAIT, DASHBOARD, MAIN, LANDSCAPE],
                             minimized={CORE})
    with patch("fun_time.fun_time_windows.restore_window"):
        _fun_times_windows(windows).seat_core(core_shows=True)
    assert windows.stacking() == [("under", CORE, PORTRAIT)]


def test_the_log_says_which_window_was_picked_and_how_many_others_still_sit_among_them(caplog):
    windows = StandInWindows(
        stacked=[STRANGER, DASHBOARD, MAIN, STRANGER + 1, PORTRAIT, LANDSCAPE])
    with caplog.at_level("INFO", logger="fun_time.fun_time_windows"):
        _fun_times_windows(windows).bring_forward_with(DASHBOARD, core_shows=False)
    assert ("You picked the Dashboard, and 1 other program's window still sits among "
            "Fun Time's windows") in caplog.text
    assert "the Main Funestra was brought forward" in caplog.text


def test_the_log_says_when_a_window_of_another_program_is_picked(caplog):
    windows = StandInWindows()
    with caplog.at_level("INFO", logger="fun_time.fun_time_windows"):
        _fun_times_windows(windows).bring_forward_with(STRANGER, core_shows=False)
    assert (f"Another program's window came to the front: window {STRANGER}; "
            f"the Dashboard is window {DASHBOARD}") in caplog.text


def test_picking_a_window_of_another_program_brings_nothing_forward():
    windows = StandInWindows()
    assert _fun_times_windows(windows).bring_forward_with(STRANGER, core_shows=False) is None
    assert windows.done == []


def test_a_window_he_minimized_comes_back_with_the_dashboard():
    windows = StandInWindows(minimized={MAIN})
    _fun_times_windows(windows).bring_forward_with(DASHBOARD, core_shows=False)
    assert ("restore", MAIN) in windows.done


def test_a_window_minimized_with_its_own_minimize_button_comes_back_with_the_dashboard():
    windows = StandInWindows()
    fun_time = _fun_times_windows(windows)
    with patch("fun_time.fun_time_windows.minimize_window"):
        fun_time.park("main_funestra")
    windows.minimized.add(MAIN)
    fun_time.bring_forward_with(DASHBOARD, core_shows=False)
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
    fun_time.bring_forward_with(DASHBOARD, core_shows=False)
    assert ("restore", MAIN) not in windows.done


def test_a_window_fun_time_shows_again_comes_back_with_the_dashboard_once_more():
    windows = StandInWindows()
    fun_time = _fun_times_windows(windows)
    with patch("fun_time.fun_time_windows.minimize_window"), \
         patch("fun_time.fun_time_windows.restore_window"):
        fun_time.park("main_funestra")
        fun_time.restore_parked()
    windows.minimized.add(MAIN)
    fun_time.bring_forward_with(DASHBOARD, core_shows=False)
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
        self.state = type("State", (), {"origenerator_core_ready": False})()


def test_the_loop_brings_the_windows_forward_when_one_of_them_is_picked():
    windows = StandInWindows()
    together = WindowsTogether(_Picks(DASHBOARD))
    together.tick(0.0, _Answering(_fun_times_windows(windows)))
    assert _brought_forward(windows) == {MAIN, PORTRAIT, LANDSCAPE}


def test_a_pick_followed_at_once_by_the_switcher_coming_to_the_front_still_counts():
    switcher = 77
    windows = StandInWindows(on_top={switcher})
    together = WindowsTogether(_Picks(DASHBOARD, switcher, in_front=DASHBOARD))
    together.tick(0.0, _Answering(_fun_times_windows(windows)))
    assert _brought_forward(windows) == {MAIN, PORTRAIT, LANDSCAPE}


def _the_dashboard_rises_past_the_window_he_used(windows: StandInWindows) -> tuple:
    answering = _Answering(_fun_times_windows(windows))
    together = WindowsTogether(_Picks(in_front=STRANGER))
    windows.stacked = [STRANGER, DASHBOARD, MAIN, PORTRAIT, LANDSCAPE]
    together.tick(0.0, answering)
    windows.stacked = [DASHBOARD, STRANGER, MAIN, PORTRAIT, LANDSCAPE]
    together.tick(0.05, answering)
    return together, answering


def test_a_window_alt_tab_raises_without_the_keyboard_brings_the_others_forward():
    windows = StandInWindows()
    _the_dashboard_rises_past_the_window_he_used(windows)
    assert _brought_forward(windows) == {MAIN, PORTRAIT, LANDSCAPE}


def test_a_window_raised_that_way_brings_the_others_forward_once():
    windows = StandInWindows()
    together, answering = _the_dashboard_rises_past_the_window_he_used(windows)
    moves = len(windows.stacking())
    together.tick(0.1, answering)
    assert len(windows.stacking()) == moves


class _WindowWorkUnderWay(AtOnce):
    def waiting(self, _key) -> int:
        return 1


def test_a_window_fun_time_itself_is_moving_past_the_one_he_used_is_no_pick():
    windows = StandInWindows()
    fun_time = FunTimeWindows(pids=ChildPids(), hwnds_seen_while_visible=SEEN,
                              calls=_WindowWorkUnderWay(), windows=windows)
    together = WindowsTogether(_Picks(in_front=STRANGER))
    windows.stacked = [STRANGER, DASHBOARD, MAIN, PORTRAIT, LANDSCAPE]
    together.tick(0.0, _Answering(fun_time))
    windows.stacked = [DASHBOARD, STRANGER, MAIN, PORTRAIT, LANDSCAPE]
    together.tick(0.05, _Answering(fun_time))
    assert windows.stacking() == []


class _AltTabListStillBeingKept(AtOnce):
    def make(self, key, call, *, what):
        self.busy = key if what == "keep_out_of_alt_tab" else getattr(self, "busy", None)
        return super().make(key, call, what=what)

    def waiting(self, key) -> int:
        return int(key == getattr(self, "busy", None))


def test_a_window_alt_tab_raises_while_the_others_are_being_kept_out_of_alt_tab_still_counts():
    windows = StandInWindows(stacked=[STRANGER, DASHBOARD, MAIN, PORTRAIT, LANDSCAPE])
    answering = _Answering(FunTimeWindows(
        pids=ChildPids(), hwnds_seen_while_visible=SEEN, calls=_AltTabListStillBeingKept(),
        windows=windows))
    together = WindowsTogether(_Picks(in_front=STRANGER))
    together.tick(0.0, answering)
    windows.stacked = [DASHBOARD, STRANGER, MAIN, PORTRAIT, LANDSCAPE]
    together.tick(KEEP_OUT_OF_ALT_TAB_EVERY_S, answering)
    assert _brought_forward(windows) == {MAIN, PORTRAIT, LANDSCAPE}


def test_alt_tab_keeping_the_keyboard_on_its_own_window_still_counts_as_a_pick():
    switcher = 77
    windows = StandInWindows(on_top={switcher}, stacked=[switcher, STRANGER, DASHBOARD, MAIN, PORTRAIT, LANDSCAPE])
    answering = _Answering(_fun_times_windows(windows))
    picks = _Picks(in_front=STRANGER)
    together = WindowsTogether(picks)
    together.tick(0.0, answering)
    picks.in_front = switcher
    windows.stacked = [switcher, DASHBOARD, STRANGER, MAIN, PORTRAIT, LANDSCAPE]
    together.tick(0.05, answering)
    assert _brought_forward(windows) == {MAIN, PORTRAIT, LANDSCAPE}


def test_alt_tab_back_counts_when_the_switcher_took_the_keyboard_back_from_the_other_window_at_once():
    switcher = 77
    windows = StandInWindows(on_top={switcher}, stacked=[switcher, DASHBOARD, MAIN, PORTRAIT, LANDSCAPE, STRANGER])
    answering = _Answering(_fun_times_windows(windows))
    picks = _Picks(in_front=DASHBOARD)
    together = WindowsTogether(picks)
    together.tick(0.0, answering)
    picks.picked, picks.in_front = [STRANGER, switcher], switcher
    windows.stacked = [switcher, STRANGER, DASHBOARD, MAIN, PORTRAIT, LANDSCAPE]
    together.tick(0.05, answering)
    together.tick(0.1, answering)
    windows.stacked = [switcher, DASHBOARD, STRANGER, MAIN, PORTRAIT, LANDSCAPE]
    picks.picked = [switcher]
    together.tick(0.15, answering)
    together.tick(0.2, answering)
    assert _brought_forward(windows) == {MAIN, PORTRAIT, LANDSCAPE}


def test_nothing_comes_forward_while_the_window_in_front_is_above_every_fun_time_window():
    windows = StandInWindows(stacked=[STRANGER, DASHBOARD, MAIN, PORTRAIT, LANDSCAPE])
    together = WindowsTogether(_Picks(in_front=STRANGER))
    together.tick(0.0, _Answering(_fun_times_windows(windows)))
    assert windows.stacking() == []


def _stacking_once_the_window_he_last_used(goes) -> list[tuple]:
    windows = StandInWindows(stacked=[STRANGER, DASHBOARD, MAIN, PORTRAIT, LANDSCAPE])
    answering = _Answering(_fun_times_windows(windows))
    picks = _Picks(in_front=STRANGER)
    together = WindowsTogether(picks)
    together.tick(0.0, answering)
    picks.in_front = 0
    goes(windows)
    windows.stacked = [DASHBOARD, MAIN, PORTRAIT, LANDSCAPE, STRANGER]
    together.tick(0.05, answering)
    return windows.stacking()


def test_minimizing_the_window_he_last_used_brings_no_fun_time_window_forward():
    assert _stacking_once_the_window_he_last_used(lambda w: w.minimized.add(STRANGER)) == []


def test_closing_the_window_he_last_used_brings_no_fun_time_window_forward():
    assert _stacking_once_the_window_he_last_used(lambda w: w.hidden.add(STRANGER)) == []


def test_clicking_the_desktop_under_every_window_brings_no_fun_time_window_forward():
    desktop = 88
    windows = StandInWindows(stacked=[STRANGER, DASHBOARD, MAIN, PORTRAIT, LANDSCAPE, desktop])
    answering = _Answering(_fun_times_windows(windows))
    picks = _Picks(in_front=STRANGER)
    together = WindowsTogether(picks)
    together.tick(0.0, answering)
    picks.in_front = desktop
    together.tick(0.05, answering)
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
    windows = StandInWindows(stacked=[DASHBOARD, STRANGER, MAIN, PORTRAIT, LANDSCAPE])
    fun_time = _fun_times_windows(windows)
    LOOP_COMMANDS[DASHBOARD_CAME_TO_THE_FRONT](_Answering(fun_time), None)
    assert _brought_forward(windows) == {MAIN, PORTRAIT, LANDSCAPE}


def test_the_dashboard_coming_to_the_front_with_nothing_else_among_fun_times_windows_moves_nothing():
    windows = StandInWindows(stacked=[STRANGER, DASHBOARD, MAIN, PORTRAIT, LANDSCAPE])
    fun_time = _fun_times_windows(windows)
    LOOP_COMMANDS[DASHBOARD_CAME_TO_THE_FRONT](_Answering(fun_time), None)
    assert windows.stacking() == []
