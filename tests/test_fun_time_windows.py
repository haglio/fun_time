from __future__ import annotations

import threading
from functools import partial
from unittest.mock import patch

import pytest
from shared_ui.preview import Preview, window_title

from fun_time.calls_in_turn import AtOnce
from fun_time.fun_time_windows import (
    MAIN_BLANK_SETTLE_S,
    WINDOW_WORK_THREAD,
    ChildPids,
    FunTimeWindows,
)
from fun_time.window_layout import WindowRect
from fun_time.window_names import MANAGED_WINDOWS, ORIGENERATOR_TITLE, ORIGENERATOR_WINDOW
from fun_time.windows_bridge_sequencer import apply_topmost_bands
from fun_time.windows_bridge_startup import (
    SATELLITE_LANDSCAPE_TITLE,
    SATELLITE_PORTRAIT_TITLE,
)
from tests.fun_time_window_fakes import (
    CORE_PLACEHOLDER_HWND,
    DASHBOARD_HWND,
    DASHBOARD_PID,
    HOSTED_HWND,
    HOSTED_PID,
    LANDSCAPE_HWND,
    LANDSCAPE_PID,
    MAIN_FUNESTRA_HWND,
    MAIN_FUNESTRA_PID,
    PORTRAIT_HWND,
    PORTRAIT_PID,
    TOPMOST_HWNDS,
    HandDrivenClock,
    lookup_hosted,
    lookup_pid,
    lookup_title,
)


def _minimized(answer: bool):
    return patch("fun_time.fun_time_windows.is_window_minimized", return_value=answer)


def make_windows(**overrides) -> FunTimeWindows:
    pids = {"main_funestra": MAIN_FUNESTRA_PID, "portrait": PORTRAIT_PID,
                "landscape": LANDSCAPE_PID, "dashboard": DASHBOARD_PID}
    pids.update(overrides.pop("pids", {}))
    return FunTimeWindows(pids=ChildPids(**pids), **{"calls": AtOnce(), **overrides})


def test_a_window_hidden_since_startup_is_reached_by_its_startup_handle():
    windows = FunTimeWindows(pids=ChildPids(main_funestra=MAIN_FUNESTRA_PID),
                             hwnds_seen_while_visible={"main_funestra": MAIN_FUNESTRA_HWND},
                             calls=AtOnce())

    with patch("fun_time.fun_time_windows.find_window_by_pid", return_value=0), \
         patch("fun_time.fun_time_windows.find_window_by_title", return_value=0):
        assert windows.hwnd("main_funestra") == MAIN_FUNESTRA_HWND


def test_with_no_pids_and_no_window_found_every_window_op_is_a_no_op():
    clock = HandDrivenClock()
    windows = FunTimeWindows(pids=ChildPids(), calls=AtOnce(), clock=clock)

    with patch("fun_time.fun_time_windows.find_window_by_pid", return_value=0), \
         patch("fun_time.fun_time_windows.find_window_by_title", return_value=0), \
         patch("fun_time.fun_time_windows.find_window_for_process", return_value=0), \
         patch("fun_time.fun_time_windows.restore_window") as restore, \
         patch("fun_time.fun_time_windows.activate_window") as activate, \
         patch("fun_time.fun_time_windows.minimize_window") as minimize, \
         patch("fun_time.fun_time_windows.set_always_on_top") as topmost:
        windows.show("main_funestra")
        windows.activate("portrait")
        windows.hide_after_settle("landscape")
        clock.advance(MAIN_BLANK_SETTLE_S)
        windows.flush_pending_hides()
        windows.park("dashboard")
        windows.remove_all_topmost()

    assert [op.call_count for op in (restore, activate, minimize, topmost)] == [0, 0, 0, 0]


class TestResolveRole:
    def test_main_funestra_falls_back_to_exact_title_when_pid_fails(self):
        windows = make_windows()

        title_calls: list[tuple[str, bool]] = []

        def title_lookup(title, exact=False, **_kw):
            title_calls.append((title, exact))
            return 2002 if (title == "Main Funestra" and exact) else 0

        with patch("fun_time.fun_time_windows.find_window_by_pid", return_value=0), \
             patch("fun_time.fun_time_windows.find_window_by_title", side_effect=title_lookup):
            hwnd = windows.hwnd("main_funestra")

        assert ("Main Funestra", True) in title_calls, "must try the exact-title fallback"
        assert hwnd == 2002

    def test_a_window_found_by_title_is_one_its_own_program_opened(self):
        pids = {"main_funestra": 200, "portrait": 300, "landscape": 400, "dashboard": 500}
        windows = make_windows(pids=pids)

        with patch("fun_time.fun_time_windows.find_window_by_pid", return_value=0), \
             patch("fun_time.fun_time_windows.find_window_by_title", return_value=0) as by_title:
            for window_name in pids:
                windows.hwnd(window_name)

        assert [call.kwargs["opened_by"] for call in by_title.call_args_list] == list(pids.values())

    def test_dashboard_falls_back_to_title_when_pid_fails(self):
        windows = make_windows()

        def title_lookup(title, exact=False, **_kw):
            return 9999 if title == "Fun Time" else 0

        with patch("fun_time.fun_time_windows.find_window_by_pid", return_value=0), \
             patch("fun_time.fun_time_windows.find_window_by_title", side_effect=title_lookup):
            assert windows.hwnd("dashboard") == 9999

    def test_satellites_one_word_apart_are_each_found_by_the_whole_caption(self):
        assert SATELLITE_PORTRAIT_TITLE.split()[1:] == SATELLITE_LANDSCAPE_TITLE.split()[1:]
        windows = make_windows()

        def title_lookup(title, exact=False, **_kw):
            if not exact:
                return 0
            return {SATELLITE_PORTRAIT_TITLE: PORTRAIT_HWND,
                    SATELLITE_LANDSCAPE_TITLE: LANDSCAPE_HWND}.get(title, 0)

        with patch("fun_time.fun_time_windows.find_window_by_pid", return_value=0), \
             patch("fun_time.fun_time_windows.find_window_by_title", side_effect=title_lookup):
            assert windows.hwnd("portrait") == PORTRAIT_HWND
            assert windows.hwnd("landscape") == LANDSCAPE_HWND

    def test_a_dead_hosted_window_handle_is_dropped_and_re_resolved(self):
        windows = make_windows(pids={"origenerator": HOSTED_PID})

        its_loading_screen_found_first = 8888

        with patch("fun_time.fun_time_windows.find_window_for_process",
                   return_value=its_loading_screen_found_first):
            assert windows.hwnd("origenerator") == its_loading_screen_found_first

        with patch("fun_time.fun_time_windows.window_exists", return_value=False), \
             patch("fun_time.fun_time_windows.find_window_for_process",
                   side_effect=lookup_hosted):
            assert windows.hwnd("origenerator") == HOSTED_HWND

    def test_an_origenerator_he_had_open_as_a_preview_is_found_after_the_app_takes_it_over(self):
        windows = make_windows(pids={"origenerator": HOSTED_PID})
        the_preview = partial(lookup_hosted, caption=window_title(
            ORIGENERATOR_TITLE, Preview(feature="a fabricated feature")))

        with patch("fun_time.fun_time_windows.find_window_for_process", side_effect=the_preview):
            assert windows.hwnd("origenerator") == HOSTED_HWND


class TestParking:
    def test_a_mode_switch_holds_its_outgoing_funestra_up_for_the_settle(self):
        clock = HandDrivenClock()
        windows = make_windows(clock=clock, hwnds_seen_while_visible={"main_funestra": MAIN_FUNESTRA_HWND})

        minimized: list[int] = []
        with patch("fun_time.fun_time_windows.minimize_window",
                   side_effect=lambda h, **kw: minimized.append(h)):
            windows.hide_after_settle("main_funestra")
            windows.flush_pending_hides()
            assert minimized == [], "the Main Funestra minimized before it could paint the black"

            clock.advance(MAIN_BLANK_SETTLE_S)
            windows.flush_pending_hides()

        assert minimized == [MAIN_FUNESTRA_HWND]

    def test_the_settle_is_generous_next_to_the_two_frames_a_window_needs(self):
        two_frames_at_60_hz_s = 2 / 60

        assert 5 * two_frames_at_60_hz_s <= MAIN_BLANK_SETTLE_S


class TestTopmostBands:
    def _promotions(self, windows, method, **kwargs) -> list[tuple[int, bool]]:
        calls: list[tuple[int, bool]] = []
        with patch("fun_time.fun_time_windows.find_window_by_pid", side_effect=lookup_pid), \
             patch("fun_time.fun_time_windows.find_window_by_title", side_effect=lookup_title), \
             patch("fun_time.fun_time_windows.find_window_for_process", side_effect=lookup_hosted), \
             patch("fun_time.fun_time_windows.set_always_on_top",
                   side_effect=lambda h, v: calls.append((h, v))):
            getattr(windows, method)(**kwargs)
        return calls

    @staticmethod
    def _startup_bands(core_shows) -> dict[int, bool]:
        hwnds_by_window = {
            "portrait": PORTRAIT_HWND, "landscape": LANDSCAPE_HWND, "dashboard": DASHBOARD_HWND,
            "main_funestra": MAIN_FUNESTRA_HWND, ORIGENERATOR_WINDOW: HOSTED_HWND,
        }
        bands: dict[int, bool] = {}
        with patch("fun_time.windows_bridge_sequencer.set_always_on_top",
                   side_effect=lambda hwnd, on, *, under=0: bands.update({hwnd: on})):
            apply_topmost_bands(hwnds_by_window, core_shows=core_shows)
        return bands

    @pytest.mark.parametrize("core_shows", [True, False])
    def test_startup_leaving_omnipause_and_core_taking_its_place_agree_on_every_band(
            self, core_shows):
        windows = make_windows(pids={"origenerator": HOSTED_PID})
        startup_bands = self._startup_bands(core_shows)

        for later in ("restore_all_topmost", "restack_core"):
            disagreements = [
                (later, hwnd, on)
                for hwnd, on in self._promotions(windows, later, core_shows=core_shows)
                if startup_bands[hwnd] is not on]
            assert disagreements == []

    def test_remove_all_topmost_drops_every_managed_window(self):
        windows = make_windows()

        calls = self._promotions(windows, "remove_all_topmost")

        assert {h for h, on in calls if on is False} == TOPMOST_HWNDS

    def test_omnipause_lets_cores_placeholder_fall_behind_other_programs_like_the_rest(self):
        windows = make_windows()
        windows.cover_cores_place(CORE_PLACEHOLDER_HWND)

        calls = self._promotions(windows, "remove_all_topmost")

        assert (CORE_PLACEHOLDER_HWND, False) in calls

    def test_leaving_omnipause_floats_cores_placeholder_again_while_core_is_not_up(self):
        windows = make_windows()
        windows.cover_cores_place(CORE_PLACEHOLDER_HWND)

        calls = self._promotions(windows, "restore_all_topmost", core_shows=False)

        assert (CORE_PLACEHOLDER_HWND, True) in calls

    def test_a_placeholder_core_has_taken_over_from_is_left_alone(self):
        windows = make_windows()
        windows.cover_cores_place(CORE_PLACEHOLDER_HWND)
        windows.uncover_cores_place()

        calls = self._promotions(windows, "remove_all_topmost")

        assert CORE_PLACEHOLDER_HWND not in {hwnd for hwnd, _on in calls}

    def test_restore_all_topmost_floats_every_window_with_a_rect_of_its_own(self):
        windows = make_windows()

        calls = self._promotions(windows, "restore_all_topmost", core_shows=False)

        assert {h for h, on in calls if on is True} == TOPMOST_HWNDS

    def test_restore_all_topmost_floats_core_once_it_shows(self):
        windows = make_windows(pids={"origenerator": HOSTED_PID})

        calls = self._promotions(windows, "restore_all_topmost", core_shows=True)

        assert {PORTRAIT_HWND, LANDSCAPE_HWND, DASHBOARD_HWND, MAIN_FUNESTRA_HWND,
                HOSTED_HWND} <= {h for h, on in calls if on}

    def test_a_restack_while_paused_leaves_the_topmost_band_to_the_pause(self):
        windows = make_windows(pids={"origenerator": HOSTED_PID})
        with patch("fun_time.fun_time_windows.raise_above_every_window_not_on_top"):
            assert self._promotions(windows, "restack_core", core_shows=True, paused=True) == []

    def test_a_restack_while_paused_raises_core_over_every_other_window(self):
        windows = make_windows(pids={"origenerator": HOSTED_PID})
        with patch("fun_time.fun_time_windows.raise_above_every_window_not_on_top") as lift:
            self._promotions(windows, "restack_core", core_shows=True, paused=True)
        lift.assert_called_once_with(HOSTED_HWND)

    def test_core_not_yet_showing_is_left_out_of_a_restack(self):
        windows = make_windows(pids={"origenerator": HOSTED_PID})
        with patch("fun_time.fun_time_windows.raise_above_every_window_not_on_top") as lift:
            calls = self._promotions(windows, "restack_core", core_shows=False, paused=True)
        assert (calls, lift.call_count) == ([], 0)

    def test_core_taking_its_place_goes_into_the_band(self):
        windows = make_windows(pids={"origenerator": HOSTED_PID})

        calls = self._promotions(windows, "restack_core", core_shows=True)

        assert calls == [(HOSTED_HWND, True)]


class TestOrigeneratorWindowConverger:
    def test_core_in_its_place_restores_the_window_once_it_exists(self):
        windows = make_windows(pids={"origenerator": HOSTED_PID})
        with patch.object(windows, "hwnd", return_value=0), \
             patch("fun_time.fun_time_windows.restore_window") as restore:
            windows.converge_origenerator_window(core_shows=True)
        restore.assert_not_called()
        with patch.object(windows, "hwnd", return_value=4242), \
             _minimized(True), \
             patch("fun_time.fun_time_windows.restore_window") as restore, \
             patch("fun_time.fun_time_windows.set_always_on_top"):
            windows.converge_origenerator_window(core_shows=True)
        restore.assert_called_once_with(4242, activate=False)

    def test_a_restore_the_busy_app_dropped_is_retried_next_pass(self):
        windows = make_windows(pids={"origenerator": HOSTED_PID})
        with patch.object(windows, "hwnd", return_value=4242), \
             _minimized(True), \
             patch("fun_time.fun_time_windows.restore_window") as restore, \
             patch("fun_time.fun_time_windows.set_always_on_top"):
            windows.converge_origenerator_window(core_shows=True)
            windows.converge_origenerator_window(core_shows=True)
        assert restore.call_count == 2

    def test_a_shown_window_out_of_the_band_is_re_promoted(self):
        windows = make_windows(pids={"origenerator": HOSTED_PID})
        with patch.object(windows, "hwnd", return_value=4242), \
             _minimized(False), \
             patch("fun_time.fun_time_windows.is_window_topmost", return_value=False), \
             patch("fun_time.fun_time_windows.restore_window") as restore, \
             patch("fun_time.fun_time_windows.set_always_on_top") as promote:
            windows.converge_origenerator_window(core_shows=True)
        restore.assert_not_called()
        promote.assert_any_call(4242, True)

    def test_a_shown_window_in_the_band_is_left_alone(self):
        windows = make_windows(pids={"origenerator": HOSTED_PID})
        with patch.object(windows, "hwnd", return_value=4242), \
             _minimized(False), \
             patch("fun_time.fun_time_windows.is_window_topmost", return_value=True), \
             patch("fun_time.fun_time_windows.set_always_on_top") as promote:
            windows.converge_origenerator_window(core_shows=True)
        promote.assert_not_called()

    def test_core_not_yet_ready_parks_a_window_left_up(self):
        windows = make_windows(pids={"origenerator": HOSTED_PID})
        with patch.object(windows, "hwnd", return_value=4242), \
             _minimized(False), \
             patch("fun_time.fun_time_windows.minimize_window") as minimize:
            windows.converge_origenerator_window(core_shows=False)
        minimize.assert_called_once_with(4242, activate_the_next_window=False)

    def test_without_a_hosted_app_the_converger_is_inert(self):
        windows = make_windows()
        with patch.object(windows, "hwnd") as resolve:
            windows.converge_origenerator_window(core_shows=True)
        resolve.assert_not_called()


TOP_MODE_SELECTOR = WindowRect(2560, 0, 1440, 940)


def test_placing_a_window_moves_it_onto_its_rect():
    windows = make_windows(hwnds_seen_while_visible={"portrait": PORTRAIT_HWND})

    with patch("fun_time.fun_time_windows.window_rect", return_value=(2560, 0, 1440, 2500)), \
         _minimized(False), \
         patch("fun_time.fun_time_windows.place_window") as place:
        windows.place([("portrait", TOP_MODE_SELECTOR)])

    place.assert_called_once_with(PORTRAIT_HWND, 2560, 0, 1440, 940)


def test_a_window_already_on_its_rect_is_left_alone():
    windows = make_windows(hwnds_seen_while_visible={"portrait": PORTRAIT_HWND})

    with patch("fun_time.fun_time_windows.window_rect", return_value=(2560, 0, 1440, 940)), \
         _minimized(False), \
         patch("fun_time.fun_time_windows.place_window") as place:
        windows.place([("portrait", TOP_MODE_SELECTOR)])

    place.assert_not_called()


def test_a_minimized_window_is_left_where_it_was_until_it_is_back():
    windows = make_windows(hwnds_seen_while_visible={"portrait": PORTRAIT_HWND})

    with patch("fun_time.fun_time_windows.window_rect", return_value=(-32000, -32000, 160, 28)), \
         _minimized(True), \
         patch("fun_time.fun_time_windows.place_window") as place:
        windows.place([("portrait", TOP_MODE_SELECTOR)])

    place.assert_not_called()


def test_a_window_nobody_has_found_yet_is_not_placed():
    windows = make_windows()

    with patch("fun_time.fun_time_windows.find_window_by_pid", return_value=0), \
         patch("fun_time.fun_time_windows.find_window_by_title", return_value=0), \
         patch("fun_time.fun_time_windows.window_rect", return_value=None), \
         _minimized(False), \
         patch("fun_time.fun_time_windows.place_window") as place:
        windows.place([("portrait", TOP_MODE_SELECTOR)])

    place.assert_not_called()


def test_the_window_that_shrinks_moves_before_the_one_that_grows_into_its_app():
    windows = make_windows(hwnds_seen_while_visible={"portrait": PORTRAIT_HWND, "main_funestra": MAIN_FUNESTRA_HWND})
    now = {PORTRAIT_HWND: (2560, 0, 1440, 2500), MAIN_FUNESTRA_HWND: (2560, 2500, 1440, 940)}

    with patch("fun_time.fun_time_windows.window_rect", side_effect=now.get), \
         _minimized(False), \
         patch("fun_time.fun_time_windows.place_window") as place:
        windows.place([("main_funestra", WindowRect(2560, 940, 1440, 2500)), ("portrait", TOP_MODE_SELECTOR)])

    assert [call.args[0] for call in place.call_args_list] == [PORTRAIT_HWND, MAIN_FUNESTRA_HWND]


class TestParkedAndMinimized:
    def _windows(self) -> FunTimeWindows:
        return make_windows(
            clock=HandDrivenClock(),
            hwnds_seen_while_visible={"main_funestra": MAIN_FUNESTRA_HWND, "portrait": PORTRAIT_HWND},
        )

    def _restored_by(self, action) -> list[int]:
        restored: list[int] = []
        with patch("fun_time.fun_time_windows.minimize_window"), \
             patch("fun_time.fun_time_windows.restore_window",
                   side_effect=lambda h, **kw: restored.append(h)):
            action()
        return restored

    def test_showing_a_window_cancels_the_minimize_waiting_on_its_settle(self):
        clock = HandDrivenClock()
        windows = make_windows(clock=clock, hwnds_seen_while_visible={"main_funestra": MAIN_FUNESTRA_HWND})
        minimized: list[int] = []

        with patch("fun_time.fun_time_windows.minimize_window",
                   side_effect=lambda h, **kw: minimized.append(h)), \
             patch("fun_time.fun_time_windows.restore_window"):
            windows.hide_after_settle("main_funestra")
            windows.show("main_funestra")
            clock.advance(MAIN_BLANK_SETTLE_S)
            windows.flush_pending_hides()

        assert minimized == []

    def test_a_parked_satellite_keeps_its_taskbar_button_as_the_way_back(self):
        windows = self._windows()

        with patch("fun_time.fun_time_windows.minimize_window") as minimize:
            windows.park("portrait")

        minimize.assert_called_once_with(PORTRAIT_HWND, activate_the_next_window=False)

    def test_a_window_a_mode_minimizes_is_not_one_the_next_resume_restores(self):
        clock = HandDrivenClock()
        windows = make_windows(clock=clock,
                               hwnds_seen_while_visible={"main_funestra": MAIN_FUNESTRA_HWND})

        def switch_then_resume():
            with patch("fun_time.fun_time_windows.minimize_window"):
                windows.hide_after_settle("main_funestra")
                clock.advance(MAIN_BLANK_SETTLE_S)
                windows.flush_pending_hides()
            windows.restore_parked()

        assert self._restored_by(switch_then_resume) == []

    def test_a_window_a_button_parks_is_restored_once_however_often_it_was_parked(self):
        windows = self._windows()

        def park_twice_then_resume_twice():
            windows.park("portrait")
            windows.park("portrait")
            windows.restore_parked()
            windows.restore_parked()

        assert self._restored_by(park_twice_then_resume_twice) == [PORTRAIT_HWND]

    def test_restoring_the_minimized_windows_leaves_no_parked_one_to_restore_again(self):
        windows = self._windows()

        def minimize_all_then_come_back():
            windows.park("portrait")
            windows.minimize_all(["portrait", "main_funestra"])
            windows.restore_minimized()
            windows.restore_parked()

        assert self._restored_by(minimize_all_then_come_back) == [PORTRAIT_HWND, MAIN_FUNESTRA_HWND]


def test_each_window_found_is_named_in_the_record_of_slow_window_calls():
    windows = make_windows(pids={"origenerator": HOSTED_PID})
    named: list[tuple[int, str]] = []

    with patch("fun_time.fun_time_windows.find_window_by_pid", side_effect=lookup_pid), \
         patch("fun_time.fun_time_windows.find_window_by_title", side_effect=lookup_title), \
         patch("fun_time.fun_time_windows.find_window_for_process", side_effect=lookup_hosted), \
         patch("fun_time.fun_time_windows.window_exists", return_value=True), \
         patch("fun_time.window_names.name_the_window",
               side_effect=lambda hwnd, kind: named.append((hwnd, kind))):
        for window_name in MANAGED_WINDOWS:
            windows.hwnd(window_name)
            windows.hwnd(window_name)

    assert named == [
        (PORTRAIT_HWND, "the Portrait Satellite"),
        (LANDSCAPE_HWND, "the Landscape Satellite"),
        (DASHBOARD_HWND, "the Dashboard"),
        (MAIN_FUNESTRA_HWND, "the Main Funestra"),
        (HOSTED_HWND, "Origenerator Core"),
    ]


class TestTheWindowsMoveBehindWhoeverAsked:
    def test_a_move_is_made_on_the_window_works_own_thread_and_the_ask_returns_at_once(self):
        windows = FunTimeWindows(pids=ChildPids(),
                                 hwnds_seen_while_visible={"main_funestra": MAIN_FUNESTRA_HWND})
        answering = threading.Event()
        made_on: list[str] = []

        def a_window_that_has_not_answered_yet(_hwnd, *, activate):
            made_on.append(threading.current_thread().name)
            answering.wait()

        with patch("fun_time.fun_time_windows.restore_window",
                   side_effect=a_window_that_has_not_answered_yet):
            moved = windows.show("main_funestra")
            asked_by = threading.current_thread().name
            assert not moved.is_set()
            answering.set()
            moved.wait()

        assert made_on == [WINDOW_WORK_THREAD]
        assert asked_by != WINDOW_WORK_THREAD

    @staticmethod
    def _held_up() -> tuple[FunTimeWindows, threading.Event, HandDrivenClock]:
        clock = HandDrivenClock()
        windows = FunTimeWindows(pids=ChildPids(origenerator=HOSTED_PID), clock=clock,
                                 hwnds_seen_while_visible={"main_funestra": MAIN_FUNESTRA_HWND,
                                                           ORIGENERATOR_WINDOW: HOSTED_HWND})
        let_go = threading.Event()
        windows.in_turn("a window that has not answered yet", let_go.wait)
        return windows, let_go, clock

    def test_no_band_or_place_is_read_while_window_work_asked_before_it_is_still_being_made(self):
        windows, let_go, _clock = self._held_up()
        read: list[int] = []

        with patch("fun_time.fun_time_windows.window_exists", return_value=True), \
             patch("fun_time.fun_time_windows.is_window_minimized",
                   side_effect=lambda hwnd: read.append(hwnd) or True), \
             patch("fun_time.fun_time_windows.window_rect", side_effect=read.append):
            windows.converge_origenerator_window(core_shows=True)
            windows.place([("main_funestra", WindowRect(0, 0, 10, 10))])
            read_while_held_up = list(read)
            let_go.set()
            windows.in_turn("the test's own look", lambda: None).wait()
            windows.converge_origenerator_window(core_shows=True)

        assert read_while_held_up == []
        assert read[0] == HOSTED_HWND

    def test_a_hide_settles_from_when_it_was_asked_for_however_late_the_window_work_gets_to_it(
            self):
        windows, let_go, clock = self._held_up()
        minimized: list[int] = []

        with patch("fun_time.fun_time_windows.minimize_window",
                   side_effect=lambda hwnd, **_kw: minimized.append(hwnd)):
            windows.hide_after_settle("main_funestra")
            clock.advance(MAIN_BLANK_SETTLE_S)
            let_go.set()
            windows.in_turn("the test's own look", lambda: None).wait()
            windows.flush_pending_hides()
            windows.in_turn("the test's own look", lambda: None).wait()

        assert minimized == [MAIN_FUNESTRA_HWND]

    def test_window_work_is_made_in_the_order_it_was_asked_for(self):
        windows, let_go, _clock = self._held_up()
        made: list[tuple] = []

        with patch("fun_time.fun_time_windows.restore_window",
                   side_effect=lambda hwnd, **_kw: made.append(("restore", hwnd))), \
             patch("fun_time.fun_time_windows.minimize_window",
                   side_effect=lambda hwnd, **_kw: made.append(("minimize", hwnd))), \
             patch("fun_time.fun_time_windows.set_always_on_top",
                   side_effect=lambda hwnd, on_top: made.append(("on top", hwnd, on_top))), \
             patch("fun_time.fun_time_windows.window_exists", return_value=True):
            windows.park("main_funestra")
            windows.restack_core(core_shows=True)
            windows.restore_parked()
            let_go.set()
            windows.in_turn("the test's own look", lambda: None).wait()

        assert made == [("minimize", MAIN_FUNESTRA_HWND), ("on top", HOSTED_HWND, True),
                        ("restore", MAIN_FUNESTRA_HWND)]
