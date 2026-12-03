from __future__ import annotations

import contextlib
import ctypes
import ctypes.wintypes
import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from unittest.mock import call, patch

from app_support.threading_utils import wait_until

from fun_time import loading_screen, preview_marker, win32, win32_process
from fun_time.dashboard_layout import Rect
from fun_time.fun_time_windows import find_origenerators_window
from fun_time.win32 import (
    GWL_EXSTYLE,
    HWND_NOTOPMOST,
    HWND_TOPMOST,
    SW_MINIMIZE,
    SW_RESTORE,
    SW_SHOWMINNOACTIVE,
    SWP_NOACTIVATE,
    SWP_NOZORDER,
    WS_EX_TOPMOST,
    StackedWindow,
    activate_window,
    close_window,
    describe_windows,
    find_window_by_pid,
    is_window_topmost,
    keep_in_topmost_band,
    minimize_window,
    move_window,
    restore_window,
    set_always_on_top,
    window_rect,
    window_title,
    windows_obscuring,
)
from fun_time.win32_process import (
    command_line_of,
    get_process_image_name,
    is_process_alive,
    process_table,
)
from fun_time.window_names import MANAGED_WINDOWS, ORIGENERATOR_TITLE
from fun_time.windows_bridge_startup import SATELLITE_LANDSCAPE_TITLE, SATELLITE_PORTRAIT_TITLE
from tests.child_reports import an_interpreter_asleep
from tests.conftest import _USER32_CALLS_THAT_CHANGE_A_WINDOW
from tests.sleeps import sleeps_in

SWP_ASYNCWINDOWPOS = 0x4000
WS_VISIBLE = 0x10000000


def _user32_mocked():
    return patch("fun_time.win32._user32")


class TestFindWindowByPid:
    @staticmethod
    def _mock_user32(mock, *, hwnd: int, pid: int, visible: bool, title_len: int = 8):
        def gwtpid(_hwnd, pid_byref):
            pid_byref._obj.value = pid
            return 1

        def enum(proc, _lparam):
            proc(hwnd, 0)
            return True

        mock.GetWindowThreadProcessId.side_effect = gwtpid
        mock.EnumWindows.side_effect = enum
        mock.IsWindowVisible.return_value = 1 if visible else 0
        mock.GetWindowTextLengthW.return_value = title_len

    def test_skips_hidden_window_by_default(self):
        with _user32_mocked() as mock:
            self._mock_user32(mock, hwnd=555, pid=42, visible=False)
            assert find_window_by_pid(42) == 0

    def test_include_hidden_finds_hidden_window(self):
        with _user32_mocked() as mock:
            self._mock_user32(mock, hwnd=555, pid=42, visible=False)
            assert find_window_by_pid(42, include_hidden=True) == 555

    def test_visible_window_found_regardless_of_flag(self):
        with _user32_mocked() as mock:
            self._mock_user32(mock, hwnd=777, pid=42, visible=True)
            assert find_window_by_pid(42) == 777

    def test_an_untitled_direct3d_surface_is_skipped_even_when_hidden_included(self):
        with _user32_mocked() as mock:
            self._mock_user32(mock, hwnd=555, pid=42, visible=False, title_len=0)
            assert find_window_by_pid(42, include_hidden=True) == 0


class TestMoveWindow:
    def test_a_move_restores_a_minimized_window_before_placing_it(self):
        calls: list[tuple[str, tuple]] = []

        def fake_show(hwnd, cmd):
            calls.append(("ShowWindow", (hwnd, cmd)))

        def fake_setpos(hwnd, *placement):
            calls.append(("SetWindowPos", (hwnd, *placement)))

        with _user32_mocked() as mock:
            mock.ShowWindow.side_effect = fake_show
            mock.SetWindowPos.side_effect = fake_setpos
            move_window(111, Rect(10, 20, 800, 600))

        assert calls[0] == ("ShowWindow", (111, SW_RESTORE))
        assert calls[1] == ("SetWindowPos", (111, 0, 10, 20, 800, 600, SWP_NOZORDER | SWP_NOACTIVATE))


class TestSetAlwaysOnTop:
    def test_true_pins_the_window_into_the_topmost_band(self):
        with _user32_mocked() as mock:
            set_always_on_top(111, True)

        args = mock.SetWindowPos.call_args[0]
        assert args[0] == 111
        assert args[1] == HWND_TOPMOST

    def test_false_drops_the_window_out_of_the_topmost_band(self):
        with _user32_mocked() as mock:
            set_always_on_top(111, False)

        args = mock.SetWindowPos.call_args[0]
        assert args[1] == HWND_NOTOPMOST

    def test_under_a_window_it_lands_directly_beneath_it(self):
        with _user32_mocked() as mock:
            set_always_on_top(111, True, under=2**40 + 7)

        insert_after = mock.SetWindowPos.call_args[0][1]
        assert isinstance(insert_after, ctypes.c_void_p)
        assert insert_after.value == 2**40 + 7

    def test_a_demotion_leaves_the_band_whatever_it_was_under(self):
        with _user32_mocked() as mock:
            set_always_on_top(111, False, under=99)

        assert mock.SetWindowPos.call_args[0][1] == HWND_NOTOPMOST

    def test_a_window_already_outside_the_band_is_not_asked_to_leave_it(self):
        with _user32_mocked() as mock:
            mock.GetWindowLongW.return_value = 0
            set_always_on_top(7301, False)

        assert mock.SetWindowPos.call_args_list == []

    def test_a_window_already_at_the_top_of_every_window_is_not_raised_again(self):
        with _user32_mocked() as mock:
            mock.GetWindowLongW.return_value = WS_EX_TOPMOST
            mock.GetTopWindow.return_value = 7302
            set_always_on_top(7302, True)

        assert mock.SetWindowPos.call_args_list == []

    def test_a_window_on_top_with_another_above_it_is_raised(self):
        with _user32_mocked() as mock:
            mock.GetWindowLongW.return_value = WS_EX_TOPMOST
            mock.GetTopWindow.return_value = 222
            set_always_on_top(7303, True)

        assert mock.SetWindowPos.call_args[0][:2] == (7303, HWND_TOPMOST)

    def test_a_window_already_directly_under_the_one_it_goes_under_is_left_there(self):
        with _user32_mocked() as mock:
            mock.GetWindowLongW.return_value = WS_EX_TOPMOST
            mock.GetWindow.side_effect = (
                lambda hwnd, which: 7304 if (hwnd, which) == (99, win32.GW_HWNDNEXT) else 0)
            set_always_on_top(7304, True, under=99)
            set_always_on_top(7304, True, under=98)

        assert [placed[0][1].value for placed in mock.SetWindowPos.call_args_list] == [98]

    def test_a_window_outside_the_band_goes_under_the_one_it_is_asked_to(self):
        with _user32_mocked() as mock:
            mock.GetWindowLongW.return_value = 0
            mock.GetWindow.return_value = 7305
            set_always_on_top(7305, True, under=99)

        assert mock.SetWindowPos.call_args[0][1].value == 99

    def test_a_band_change_moves_and_resizes_nothing(self):
        with _user32_mocked() as mock:
            set_always_on_top(111, True, under=99)

        flags = mock.SetWindowPos.call_args[0][6]
        assert flags & win32.SWP_NOSIZE
        assert flags & win32.SWP_NOMOVE
        assert flags & win32.SWP_NOACTIVATE


class _WaitsWrittenDown:
    def __init__(self) -> None:
        self.written: list[tuple[str, float, bool, int]] = []

    def waited(self, what, took, *, answered, hwnd) -> None:
        self.written.append((what, took, answered, hwnd))


class TestAWindowThatHasStoppedAnswering:
    WHAT_A_CALL_THAT_NEVER_GAVE_UP_WOULD_COST_S = 10

    @classmethod
    @contextlib.contextmanager
    def _stalled(cls, monkeypatch):
        monkeypatch.setattr(win32, "STALLED_WINDOW_TIMEOUT_S", 0.05)
        monkeypatch.setattr(win32, "_owned_by_this_process", lambda _hwnd: False)
        released = threading.Event()

        def block(*_args):
            released.wait(cls.WHAT_A_CALL_THAT_NEVER_GAVE_UP_WOULD_COST_S)

        try:
            with _user32_mocked() as mock:
                mock.SetWindowPos.side_effect = block
                mock.ShowWindow.side_effect = block
                mock.SendMessageW.side_effect = block
                yield
        finally:
            released.set()

    def test_our_own_windows_are_called_on_the_thread_that_would_answer_them(self, monkeypatch):
        monkeypatch.setattr(win32, "STALLED_WINDOW_TIMEOUT_S", 0.05)
        monkeypatch.setattr(win32, "_owned_by_this_process", lambda _hwnd: True)
        threads: list[str] = []

        with _user32_mocked() as mock:
            mock.SetWindowPos.side_effect = (
                lambda *_a: threads.append(threading.current_thread().name))
            set_always_on_top(111, True)

        assert threads == [threading.current_thread().name]

    def test_the_caller_gives_up_instead_of_waiting_for_ever(self, monkeypatch):
        with self._stalled(monkeypatch):
            started = time.monotonic()
            set_always_on_top(111, True)
            minimize_window(111, activate_the_next_window=False)
            restore_window(111, activate=False)
            move_window(111, Rect(0, 0, 10, 10))
            win32.set_the_icon_alt_tab_draws(111, "C:/example/fun_time.ico")

            assert time.monotonic() - started < self.WHAT_A_CALL_THAT_NEVER_GAVE_UP_WOULD_COST_S / 2

    def test_a_pass_over_every_managed_window_stalled_costs_a_few_seconds(self):
        assert len(MANAGED_WINDOWS) * win32.STALLED_WINDOW_TIMEOUT_S < 10

    def test_no_call_is_posted_for_the_window_to_take_out_of_order(self):
        with _user32_mocked() as mock:
            set_always_on_top(111, True)
            win32.place_window(111, 0, 0, 10, 10)
            move_window(111, Rect(0, 0, 10, 10))

        flags = [placed.args[-1] for placed in mock.SetWindowPos.call_args_list]
        assert len(flags) == 3
        assert not [flag for flag in flags if flag & SWP_ASYNCWINDOWPOS]

    def test_each_wait_on_another_programs_window_is_written_down(self, monkeypatch):
        monkeypatch.setattr(win32, "_owned_by_this_process", lambda _hwnd: False)
        clock = iter([10.0, 10.25])
        waits = _WaitsWrittenDown()

        win32._without_hanging(lambda *_a: None, 111, what="place_window(111)",
                               waits=waits, clock=lambda: next(clock))

        assert waits.written == [("place_window(111)", 0.25, True, 111)]

    def test_a_call_made_on_the_callers_own_thread_is_written_down_too(self):
        clock = iter([10.0, 10.25])
        waits = _WaitsWrittenDown()

        made = win32.on_the_record(lambda hwnd: hwnd == 222, 222,
                                   what="force_foreground_window(222)", waits=waits,
                                   clock=lambda: next(clock))

        assert (made, waits.written) == (
            True, [("force_foreground_window(222)", 0.25, True, 222)])

    def test_it_says_which_window_stopped_answering(self, monkeypatch, caplog):
        with (
            self._stalled(monkeypatch),
            caplog.at_level(logging.WARNING, logger="fun_time.win32"),
        ):
            set_always_on_top(4242, True)

        assert "4242" in caplog.text
        assert "stopped answering" in caplog.text

    def test_a_window_that_answers_is_not_slowed_down(self, monkeypatch):
        monkeypatch.setattr(win32, "STALLED_WINDOW_TIMEOUT_S", 30)
        monkeypatch.setattr(win32, "_owned_by_this_process", lambda _hwnd: False)
        order: list[int] = []

        with _user32_mocked() as mock:
            mock.SetWindowPos.side_effect = lambda hwnd, *_a: order.append(hwnd)
            started = time.monotonic()
            for hwnd in (1, 2, 3):
                set_always_on_top(hwnd, True)

        assert order == [1, 2, 3]
        assert time.monotonic() - started < 5

    def test_a_call_given_up_on_lands_after_whatever_was_placed_meanwhile(
            self, monkeypatch):
        monkeypatch.setattr(win32, "STALLED_WINDOW_TIMEOUT_S", 0.05)
        monkeypatch.setattr(win32, "_owned_by_this_process", lambda _hwnd: False)
        stalled, answers_at_once = 111, 222
        answering = threading.Event()
        late_one_landed = threading.Event()
        landed: list[int] = []

        def place(hwnd, *_args):
            if hwnd == stalled:
                answering.wait(10)
            landed.append(hwnd)
            if hwnd == stalled:
                late_one_landed.set()

        with _user32_mocked() as mock:
            mock.SetWindowPos.side_effect = place
            set_always_on_top(stalled, True)
            set_always_on_top(answers_at_once, True)
            assert landed == [answers_at_once]
            answering.set()
            assert late_one_landed.wait(5), "the call the caller gave up on never happened"

        assert landed == [answers_at_once, stalled]

    def test_a_window_that_is_not_answering_takes_its_calls_in_the_order_they_were_made(
            self, monkeypatch):
        monkeypatch.setattr(win32, "STALLED_WINDOW_TIMEOUT_S", 0.05)
        monkeypatch.setattr(win32, "_owned_by_this_process", lambda _hwnd: False)
        windows_wakes_every_waiting_call_at_once = threading.Event()
        both_landed = threading.Event()
        happened: list[str] = []

        def place(_hwnd, insert_after, *_args):
            band = "on top" if insert_after is HWND_TOPMOST else "not on top"
            happened.append(f"{band} sent")
            windows_wakes_every_waiting_call_at_once.wait(10)
            happened.append(f"{band} landed")
            if len(happened) == 4:
                both_landed.set()

        with _user32_mocked() as mock:
            mock.SetWindowPos.side_effect = place
            set_always_on_top(111, False)
            set_always_on_top(111, True)
            windows_wakes_every_waiting_call_at_once.set()
            assert both_landed.wait(5), f"only {happened} happened"

        assert happened == ["not on top sent", "not on top landed", "on top sent", "on top landed"]

    def test_a_call_after_one_still_waiting_is_made_whatever_the_window_reads_as_now(
            self, monkeypatch):
        monkeypatch.setattr(win32, "_owned_by_this_process", lambda _hwnd: False)
        answering = threading.Event()
        both_landed = threading.Event()
        landed: list = []

        def place(_hwnd, insert_after, *_args):
            answering.wait()
            landed.append(insert_after)
            if len(landed) == 2:
                both_landed.set()

        def ask(on_top: bool) -> None:
            threading.Thread(target=set_always_on_top, args=(7306, on_top), daemon=True).start()

        with _user32_mocked() as mock:
            mock.GetWindowLongW.return_value = 0
            mock.SetWindowPos.side_effect = place
            ask(True)
            wait_until(lambda: win32._ONE_CALL_AT_A_TIME.waiting(7306) == 1)
            ask(False)
            wait_until(lambda: win32._ONE_CALL_AT_A_TIME.waiting(7306) == 2)
            answering.set()
            both_landed.wait()

        assert landed == [HWND_TOPMOST, HWND_NOTOPMOST]

    def test_a_call_that_fails_is_named_and_holds_up_none_of_the_windows_later_calls(
            self, monkeypatch, caplog):
        monkeypatch.setattr(win32, "STALLED_WINDOW_TIMEOUT_S", 0.5)
        monkeypatch.setattr(win32, "_owned_by_this_process", lambda _hwnd: False)
        placed: list = []

        def place(_hwnd, insert_after, *_args):
            if insert_after is HWND_NOTOPMOST:
                raise OSError("the window went away")
            placed.append(insert_after)

        with _user32_mocked() as mock, \
                caplog.at_level(logging.ERROR, logger="fun_time.win32"):
            mock.SetWindowPos.side_effect = place
            set_always_on_top(222, False)
            set_always_on_top(222, True)

        assert placed == [HWND_TOPMOST]
        assert "set_always_on_top(222, False)" in caplog.text


class TestActivateWindow:
    def test_activating_asks_windows_to_bring_it_to_the_foreground(self):
        with _user32_mocked() as mock:
            activate_window(111)

        mock.SetForegroundWindow.assert_called_once_with(111)


class TestMinimizeWindow:
    def test_minimizing_animates_and_may_take_focus_by_default(self):
        with _user32_mocked() as mock_user32:
            minimize_window(99999)
        mock_user32.ShowWindow.assert_called_once_with(99999, SW_MINIMIZE)

    def test_a_minimize_that_leaves_the_next_window_inactive_uses_sw_showminnoactive(self):
        with _user32_mocked() as mock_user32:
            minimize_window(99999, activate_the_next_window=False)
        mock_user32.ShowWindow.assert_called_once_with(99999, SW_SHOWMINNOACTIVE)


class TestCloseWindow:
    def test_closing_asks_the_window_to_close_itself_not_the_process(self):
        with _user32_mocked() as mock:
            close_window(12345)

        mock.PostMessageW.assert_called_once_with(12345, 0x0010, 0, 0)

    def test_noop_for_zero_hwnd(self):
        with _user32_mocked() as mock:
            close_window(0)

        mock.PostMessageW.assert_not_called()


class TestIsWindowTopmost:
    def test_a_window_in_the_topmost_band_says_so(self):
        with _user32_mocked() as mock:
            mock.GetWindowLongW.return_value = WS_EX_TOPMOST | 0x100
            assert is_window_topmost(111) is True
        mock.GetWindowLongW.assert_called_once_with(111, GWL_EXSTYLE)

    def test_a_window_outside_the_topmost_band_says_so(self):
        with _user32_mocked() as mock:
            mock.GetWindowLongW.return_value = 0x100
            assert is_window_topmost(111) is False


class TestKeepInTopmostBand:
    def test_a_window_already_where_it_belongs_is_left_alone(self):
        with _user32_mocked() as mock:
            mock.GetWindowLongW.return_value = WS_EX_TOPMOST
            keep_in_topmost_band(111, topmost=True)
            mock.GetWindowLongW.return_value = 0
            keep_in_topmost_band(111, topmost=False)

        mock.SetWindowPos.assert_not_called()

    def test_a_window_that_drifted_out_of_the_band_is_put_back(self):
        with _user32_mocked() as mock:
            mock.GetWindowLongW.return_value = 0
            keep_in_topmost_band(111, topmost=True)

        assert mock.SetWindowPos.call_args[0][1] == HWND_TOPMOST

    def test_a_window_that_drifted_into_the_band_is_taken_out(self):
        with _user32_mocked() as mock:
            mock.GetWindowLongW.return_value = WS_EX_TOPMOST
            keep_in_topmost_band(111, topmost=False)

        assert mock.SetWindowPos.call_args[0][1] == HWND_NOTOPMOST


class TestGetProcessImageName:
    def test_this_process_resolves_to_its_own_executable(self):
        path = get_process_image_name(os.getpid())

        assert path is not None
        assert Path(path).name.lower() in {"python.exe", "pythonw.exe"}
        assert Path(path).is_file()

    def test_a_process_this_one_may_not_open_resolves_to_nothing(self):
        with patch("fun_time.win32_process._kernel32") as mock:
            mock.OpenProcess.return_value = None
            assert get_process_image_name(4242) is None

    def test_an_unanswerable_image_query_reads_as_no_name(self):
        with patch("fun_time.win32_process._kernel32") as mock:
            mock.OpenProcess.return_value = 42
            mock.QueryFullProcessImageNameW.return_value = 0
            assert get_process_image_name(4242) is None
        mock.CloseHandle.assert_called_once_with(42)


class TestIsProcessAlive:
    def test_false_when_process_cannot_be_opened(self):
        with patch("fun_time.win32_process._kernel32") as mock:
            mock.OpenProcess.return_value = None
            assert is_process_alive(4242) is False

    def test_true_for_own_process(self):
        assert is_process_alive(os.getpid()) is True

    def test_false_for_pid_zero(self):
        assert is_process_alive(0) is False

    def test_false_for_exited_process_whose_handle_is_still_open(self):
        proc = subprocess.Popen([sys.executable, "-c", ""])
        proc.wait()

        assert is_process_alive(proc.pid) is False


class TestCommandLineOf:
    def test_a_running_process_says_what_it_was_started_with(self):
        with an_interpreter_asleep("started-to-be-read") as child:
            assert "started-to-be-read" in command_line_of(child.pid)

    def test_a_process_this_one_may_not_open_has_none(self):
        with patch("fun_time.win32_process._kernel32") as mock:
            mock.OpenProcess.return_value = None
            assert command_line_of(4242) is None


class TestProcessTable:
    def test_this_process_is_listed_with_its_parent_and_its_image(self):
        listed = {entry.pid: entry for entry in process_table()}

        assert listed[os.getpid()].parent == os.getppid()
        assert listed[os.getpid()].image.lower() in {"python.exe", "pythonw.exe"}


class TestWindowsObscuring:
    INVISIBLE_FRAME_PX = 8

    @staticmethod
    def _w(hwnd, rect, *, topmost=False, title="w"):
        return StackedWindow(hwnd=hwnd, title=title, topmost=topmost, rect=rect)

    @classmethod
    def _maximized(cls, hwnd, *, on_a_monitor_at):
        left, top, width, height = on_a_monitor_at
        frame = cls.INVISIBLE_FRAME_PX
        return cls._w(hwnd, (left - frame, top - frame, width + 2 * frame, height + 2 * frame))

    @classmethod
    def _down_to(cls, lower_edge):
        top = -cls.INVISIBLE_FRAME_PX
        return cls._w(9, (0, top, 1440, lower_edge - top))

    def test_frontmost_target_is_unobscured(self):
        main_funestra = self._w(1, (0, 0, 100, 100))
        below = self._w(2, (0, 0, 100, 100))
        assert windows_obscuring(1, [main_funestra, below]) == []

    def test_overlapping_window_above_is_reported(self):
        loading_screen = self._w(9, (50, 50, 100, 100))
        main_funestra = self._w(1, (0, 0, 100, 100))
        assert windows_obscuring(1, [loading_screen, main_funestra]) == [loading_screen]

    def test_non_overlapping_window_above_is_ignored(self):
        elsewhere = self._w(9, (5000, 0, 100, 100))
        main_funestra = self._w(1, (0, 0, 100, 100))
        assert windows_obscuring(1, [elsewhere, main_funestra]) == []

    def test_overlapping_window_below_is_ignored(self):
        main_funestra = self._w(1, (0, 0, 100, 100))
        under = self._w(2, (0, 0, 100, 100))
        assert windows_obscuring(1, [main_funestra, under]) == []

    def test_target_absent_reports_nothing(self):
        assert windows_obscuring(1, [self._w(2, (0, 0, 100, 100))]) == []

    def test_edge_touching_rects_do_not_count_as_overlap(self):
        adjacent = self._w(9, (0, 0, 100, 100))
        main_funestra = self._w(1, (100, 0, 100, 100))
        assert windows_obscuring(1, [adjacent, main_funestra]) == []

    def test_a_ghost_frame_sliver_does_not_count_as_overlap(self):
        # A maximized window's GetWindowRect includes its INVISIBLE resize
        # frame, hanging ~8px onto the neighboring monitor — the startup log
        # warned that a maximized Chrome on one monitor "covered" the Funestra
        # on the monitor next to it, over pixels nobody can see.
        chrome = self._maximized(9, on_a_monitor_at=(0, 0, 2560, 1410))
        on_the_next_monitor_over = self._w(1, (2560, 0, 1440, 2560))
        assert windows_obscuring(1, [chrome, on_the_next_monitor_over]) == []

    def test_real_coverage_past_the_ghost_frame_still_counts(self):
        chrome = self._maximized(9, on_a_monitor_at=(0, 0, 2560, 1410))
        buried_on_the_same_monitor = self._w(1, (854, 0, 1706, 1410))
        assert windows_obscuring(1, [chrome, buried_on_the_same_monitor]) == [chrome]

    def test_the_ghost_frame_rule_holds_on_the_vertical_axis_too(self):
        main_funestras_top = 2500
        main_funestra_beneath = self._w(1, (0, main_funestras_top, 1440, 940))

        portrait_satellite_above = self._down_to(
            main_funestras_top + self.INVISIBLE_FRAME_PX)
        assert windows_obscuring(1, [portrait_satellite_above, main_funestra_beneath]) == []

        one_reaching_past_its_frame = self._down_to(main_funestras_top + 52)
        assert windows_obscuring(1, [one_reaching_past_its_frame, main_funestra_beneath]) == [
            one_reaching_past_its_frame]

    def test_a_topmost_window_is_still_covered_by_a_topmost_one_above_it(self):
        above = self._w(9, (0, 0, 100, 100), topmost=True)
        main_funestra = self._w(1, (0, 0, 100, 100), topmost=True)
        assert windows_obscuring(1, [above, main_funestra]) == [above]

    def test_what_covers_a_window_is_named_one_window_at_a_time(self):
        chrome = self._w(9, (0, 0, 2560, 1410), title="Example - Chrome")
        landscape = self._w(222, (854, 0, 1706, 1410), topmost=True, title="Landscape AI Funestra")
        assert describe_windows([chrome, landscape]) == (
            "'Example - Chrome' hwnd=9 topmost=False rect=(0, 0, 2560, 1410); "
            "'Landscape AI Funestra' hwnd=222 topmost=True rect=(854, 0, 1706, 1410)")


class TestConstants:
    def test_hwnd_topmost_is_64bit_pointer(self):
        assert isinstance(HWND_TOPMOST, ctypes.c_void_p)
        assert HWND_TOPMOST.value == (2**64 - 1)

    def test_hwnd_notopmost_is_64bit_pointer(self):
        assert isinstance(HWND_NOTOPMOST, ctypes.c_void_p)
        assert HWND_NOTOPMOST.value == (2**64 - 2)


class TestLiveWindowMutationGuard:
    @staticmethod
    def _reaches_windows(name):
        return isinstance(getattr(win32._user32, name), ctypes._CFuncPtr)

    def test_no_unit_test_moves_raises_activates_or_closes_a_real_window(self):
        for name in _USER32_CALLS_THAT_CHANGE_A_WINDOW:
            # Stubbed to an inert no-op for the whole unit suite: callable, returns the
            # sentinel, and can never reach the real Win32 API on any hwnd.
            assert not self._reaches_windows(name), name
            assert getattr(win32._user32, name)(0xDEAD, 0, 0, 0, 0, 0, 0) == 0
        assert set_always_on_top(0xDEAD, True) is None

    def test_the_real_main_funestra_a_unit_run_finds_cannot_be_forced_on_top(self):
        assert self._reaches_windows("EnumWindows")
        assert not self._reaches_windows("SetWindowPos")

    def test_a_reading_call_is_answered_by_windows_never_by_a_truthy_stub(self):
        assert is_window_topmost(0xDEAD) is False


class TestWindowRect:
    def test_reports_the_windows_position_and_size(self):
        def fill(_hwnd, rect_ref):
            rect = rect_ref._obj
            rect.left, rect.top, rect.right, rect.lower = 0, 400, 1080, 1920
            return 1

        with _user32_mocked() as mock:
            mock.GetWindowRect.side_effect = fill
            assert window_rect(123) == (0, 400, 1080, 1520)

    def test_reports_nothing_for_a_window_that_is_gone(self):
        with _user32_mocked() as mock:
            mock.GetWindowRect.return_value = 0
            assert window_rect(123) is None


class TestWindowTitle:
    def test_a_caption_past_256_characters_comes_back_whole(self):
        caption = "Made-up caption " * 20
        read_at: list[int] = []
        with _user32_mocked() as mock:
            mock.GetWindowTextLengthW.return_value = len(caption)
            mock.GetWindowTextW.side_effect = lambda _hwnd, buffer, cap: (
                read_at.append(cap), setattr(buffer, "value", caption))[0]
            assert window_title(123) == caption
        assert read_at == [len(caption) + 1]

    def test_an_untitled_window_has_an_empty_title(self):
        with _user32_mocked() as mock:
            mock.GetWindowTextLengthW.return_value = 0
            assert window_title(123) == ""


class TestFindWindowByTitle:
    DASHBOARD = preview_marker.APP_TITLE
    THE_SESSIONS_FUN_TIME_WINDOWS = (
        (11, loading_screen.WINDOW_TITLE), (12, f"{DASHBOARD} – made-up window"), (13, DASHBOARD))

    @staticmethod
    def _enumerating(mock, windows, *, visible=True):
        titles = dict(windows)

        def enum(proc, _lparam):
            for hwnd, _title in windows:
                if not proc(hwnd, 0):
                    break
            return True

        def text(hwnd, buf, _cap):
            buf.value = titles[hwnd]
            return len(titles[hwnd])

        mock.EnumWindows.side_effect = enum
        mock.GetWindowTextW.side_effect = text
        mock.IsWindowVisible.return_value = 1 if visible else 0

    def test_a_substring_matches_by_default(self):
        with _user32_mocked() as mock:
            self._enumerating(mock, [(11, "Genau — Example Studio")])
            assert win32.find_window_by_title("Genau") == 11

    def test_only_its_whole_caption_tells_the_dashboard_from_the_sessions_other_windows(self):
        assert loading_screen.WINDOW_TITLE.startswith(self.DASHBOARD)
        with _user32_mocked() as mock:
            self._enumerating(mock, self.THE_SESSIONS_FUN_TIME_WINDOWS)
            assert win32.find_window_by_title(self.DASHBOARD, exact=True) == 13

    def test_a_substring_would_have_taken_the_wrong_one_of_those(self):
        with _user32_mocked() as mock:
            self._enumerating(mock, self.THE_SESSIONS_FUN_TIME_WINDOWS)
            assert win32.find_window_by_title(self.DASHBOARD) == 11

    def test_the_dashboard_hidden_under_the_loading_screen_is_found_when_asked_for(self):
        with _user32_mocked() as mock:
            self._enumerating(mock, [(11, self.DASHBOARD)], visible=False)
            assert win32.find_window_by_title(self.DASHBOARD) == 0
        with _user32_mocked() as mock:
            self._enumerating(mock, [(11, self.DASHBOARD)], visible=False)
            assert win32.find_window_by_title(self.DASHBOARD, include_hidden=True) == 11

    def test_the_first_match_stops_the_walk(self):
        seen: list[int] = []

        def enum(proc, _lparam):
            for hwnd in (11, 12):
                seen.append(hwnd)
                if not proc(hwnd, 0):
                    break
            return True

        with _user32_mocked() as mock:
            mock.EnumWindows.side_effect = enum
            mock.GetWindowTextW.side_effect = lambda _h, buf, _c: setattr(buf, "value", "Main Funestra")
            mock.IsWindowVisible.return_value = 1
            assert win32.find_window_by_title("Main Funestra") == 11
        assert seen == [11]

    def test_every_title_is_read_into_ONE_buffer_of_256(self):
        buffers: list[int] = []
        caps: list[int] = []

        with _user32_mocked() as mock:
            self._enumerating(mock, [(11, "Genau"), (12, "Main Funestra")])
            mock.GetWindowTextW.side_effect = lambda hwnd, buf, cap: (
                buffers.append(id(buf)), caps.append(cap),
                setattr(buf, "value", "Main Funestra" if hwnd == 12 else "Genau"))[0]
            assert win32.find_window_by_title("Main Funestra", exact=True) == 12

        assert caps == [win32._ONE_SHARED_TITLE_BUFFER_CHARS] * 2
        assert len(set(buffers)) == 1, "a buffer per window, not one for the walk"

    def test_nothing_matching_is_no_window(self):
        with _user32_mocked() as mock:
            self._enumerating(mock, [(11, "Genau")])
            assert win32.find_window_by_title("Origenerator") == 0


class TestWaitForWindowByTitle:
    def test_the_first_hit_returns_without_spending_the_rest(self, monkeypatch):
        monkeypatch.setattr(win32, "find_window_by_title", lambda *_a, **_k: 77)

        with sleeps_in(win32) as slept:
            assert win32.wait_for_window_by_title("Main Funestra", timeout_s=5.0) == 77

        slept.assert_not_called()

    def test_a_window_that_never_arrives_is_no_window(self, monkeypatch):
        monkeypatch.setattr(win32, "find_window_by_title", lambda *_a, **_k: 0)

        with sleeps_in(win32):
            assert win32.wait_for_window_by_title("Main Funestra", timeout_s=0.0) == 0

    def test_it_keeps_asking_until_the_window_opens(self, monkeypatch):
        answers = iter([0, 0, 42])
        monkeypatch.setattr(win32, "find_window_by_title", lambda *_a, **_k: next(answers))

        with sleeps_in(win32):
            assert win32.wait_for_window_by_title("Main Funestra", timeout_s=5.0) == 42

    def test_both_switches_reach_the_lookup(self, monkeypatch):
        asked: list[tuple] = []
        monkeypatch.setattr(
            win32, "find_window_by_title",
            lambda title, **kwargs: (asked.append((title, kwargs)), 9)[1])

        with sleeps_in(win32):
            win32.wait_for_window_by_title("Fun Time", exact=True, include_hidden=True)

        assert asked == [("Fun Time", {"exact": True, "include_hidden": True})]


class TestFindWindowForProcess:
    @staticmethod
    def _enumerating(mock, windows):
        rows = [(*window, True)[:4] for window in windows]
        by_hwnd = {hwnd: (pid, title, visible) for hwnd, pid, title, visible in rows}

        def enum(proc, _lparam):
            for hwnd, *_rest in rows:
                if not proc(hwnd, 0):
                    break
            return True

        def gwtpid(hwnd, pid_ref):
            pid_ref._obj.value = by_hwnd[hwnd][0]
            return 1

        mock.EnumWindows.side_effect = enum
        mock.GetWindowThreadProcessId.side_effect = gwtpid
        mock.IsWindowVisible.side_effect = lambda hwnd: int(by_hwnd[hwnd][2])
        mock.GetWindowTextLengthW.side_effect = lambda hwnd: len(by_hwnd[hwnd][1])
        mock.GetWindowTextW.side_effect = lambda hwnd, buf, _cap: setattr(
            buf, "value", by_hwnd[hwnd][1])

    def test_one_process_owning_both_satellites_is_asked_for_one_by_title(self, monkeypatch):
        monkeypatch.setattr(win32, "list_child_pids", lambda _pid: [])
        with _user32_mocked() as mock:
            self._enumerating(mock, [(11, 500, SATELLITE_PORTRAIT_TITLE),
                                     (12, 500, SATELLITE_LANDSCAPE_TITLE)])
            assert win32.find_window_for_process(500, SATELLITE_LANDSCAPE_TITLE) == 12

    def test_a_title_that_merely_contains_the_name_is_not_it(self, monkeypatch):
        monkeypatch.setattr(win32, "list_child_pids", lambda _pid: [])
        with _user32_mocked() as mock:
            self._enumerating(mock, [(11, 500, "Origenerator — portrait")])
            assert win32.find_window_for_process(500, "Origenerator") == 0

    def test_a_caption_test_finds_the_window_whose_caption_it_accepts(self, monkeypatch):
        monkeypatch.setattr(win32, "list_child_pids", lambda _pid: [])
        with _user32_mocked() as mock:
            self._enumerating(mock, [(11, 500, "Origenerator loading"),
                                     (12, 500, "Origenerator — preview of a fabricated feature")])
            assert win32.find_window_for_process(
                500, lambda caption: caption.startswith("Origenerator — preview")) == 12

    def test_the_same_title_on_another_process_is_not_it(self, monkeypatch):
        monkeypatch.setattr(win32, "list_child_pids", lambda _pid: [])
        with _user32_mocked() as mock:
            self._enumerating(mock, [(11, 999, "Origenerator")])
            assert win32.find_window_for_process(500, "Origenerator") == 0

    def test_his_standalone_origenerator_under_the_same_caption_is_not_the_hosted_one(
            self, monkeypatch):
        monkeypatch.setattr(win32, "list_child_pids", lambda _pid: [])
        standalone, hosted = 999, 500
        with _user32_mocked() as mock:
            self._enumerating(mock, [(11, standalone, ORIGENERATOR_TITLE),
                                     (12, hosted, ORIGENERATOR_TITLE)])
            assert find_origenerators_window(hosted) == 12

    def test_a_launchers_child_owns_the_window_and_still_resolves(self, monkeypatch):
        monkeypatch.setattr(win32, "list_child_pids", lambda pid: [pid + 1])
        with _user32_mocked() as mock:
            self._enumerating(mock, [(11, 501, "Origenerator")])
            assert win32.find_window_for_process(500, "Origenerator") == 11

    def test_every_shown_window_of_a_process_and_its_launchers_child_is_its(self, monkeypatch):
        monkeypatch.setattr(win32, "list_child_pids", lambda pid: [pid + 1])
        with _user32_mocked() as mock:
            self._enumerating(mock, [(11, 500, "Fun Time"), (12, 501, "Hotkey reference"),
                                     (13, 501, ""), (14, 501, "Hidden", False),
                                     (15, 999, "Another app")])
            assert win32.windows_of_process(500) == {11, 12, 13}

    def test_no_process_has_no_windows(self):
        assert win32.windows_of_process(0) == set()

    def test_only_one_generation_of_children_counts(self, monkeypatch):
        asked: list[int] = []
        monkeypatch.setattr(
            win32, "list_child_pids", lambda pid: (asked.append(pid), [501])[1])
        with _user32_mocked() as mock:
            self._enumerating(mock, [(11, 502, "Origenerator")])
            assert win32.find_window_for_process(500, "Origenerator") == 0
        assert asked == [500]

    def test_an_untitled_window_is_never_the_match(self, monkeypatch):
        monkeypatch.setattr(win32, "list_child_pids", lambda _pid: [])
        with _user32_mocked() as mock:
            self._enumerating(mock, [(11, 500, "")])
            assert win32.find_window_for_process(500, "") == 0

    def test_each_title_is_read_into_a_buffer_of_its_own_exact_length(self, monkeypatch):
        caps: list[int] = []
        monkeypatch.setattr(win32, "list_child_pids", lambda _pid: [])
        long_title = "Origenerator " * 30
        assert len(long_title) > win32._ONE_SHARED_TITLE_BUFFER_CHARS
        with _user32_mocked() as mock:
            self._enumerating(mock, [(11, 500, long_title)])
            mock.GetWindowTextW.side_effect = lambda _h, buf, cap: (
                caps.append(cap), setattr(buf, "value", long_title))[0]
            assert win32.find_window_for_process(500, long_title) == 11

        assert caps == [len(long_title) + 1]

    def test_no_pid_is_no_window_and_no_enumeration(self, monkeypatch):
        monkeypatch.setattr(win32, "list_child_pids", lambda _pid: [])
        with _user32_mocked() as mock:
            assert win32.find_window_for_process(0, "Main Funestra") == 0
            mock.EnumWindows.assert_not_called()

    def test_a_hidden_window_is_skipped_when_nothing_names_the_one_wanted(self, monkeypatch):
        monkeypatch.setattr(win32, "list_child_pids", lambda _pid: [])
        with _user32_mocked() as mock:
            a_hidden_captioned_window_qt_gives_every_process = (11, 500, "_q_titlebar", False)
            self._enumerating(mock, [a_hidden_captioned_window_qt_gives_every_process,
                                     (12, 500, "made-up window", True)])
            assert win32.find_window_for_process(500) == 12

    def test_the_hosted_origenerator_starting_hidden_is_still_found(self, monkeypatch):
        monkeypatch.setattr(win32, "list_child_pids", lambda _pid: [])
        with _user32_mocked() as mock:
            self._enumerating(mock, [(11, 500, ORIGENERATOR_TITLE, False)])
            assert find_origenerators_window(500) == 11
            assert win32.find_window_for_process(
                500, ORIGENERATOR_TITLE, include_hidden=True) == 11
            assert win32.find_window_for_process(500, ORIGENERATOR_TITLE) == 0


def _answer_the_snapshot_with(mock, rows, *, handle=4321):
    remaining = list(rows)

    def fill(_snapshot, entry_ref):
        if not remaining:
            return 0
        pid, parent, *image = remaining.pop(0)
        entry_ref._obj.th32ProcessID = pid
        entry_ref._obj.th32ParentProcessID = parent
        entry_ref._obj.szExeFile = image[0] if image else ""
        return 1

    mock.CreateToolhelp32Snapshot.return_value = handle
    mock.Process32FirstW.side_effect = fill
    mock.Process32NextW.side_effect = fill


class TestListChildPids:
    def test_only_the_pids_whose_parent_is_the_one_asked_about(self):
        with patch("fun_time.win32_process._kernel32") as mock:
            _answer_the_snapshot_with(mock, [(501, 500), (502, 999), (503, 500)])
            assert win32_process.list_child_pids(500) == [501, 503]

    def test_the_snapshot_is_always_closed(self):
        with patch("fun_time.win32_process._kernel32") as mock:
            _answer_the_snapshot_with(mock, [(501, 500)], handle=4321)
            win32_process.list_child_pids(500)
            mock.CloseHandle.assert_called_once_with(4321)

    def test_a_snapshot_that_could_not_be_taken_is_no_children(self):
        with patch("fun_time.win32_process._kernel32") as mock:
            mock.CreateToolhelp32Snapshot.return_value = ctypes.wintypes.HANDLE(-1).value
            assert win32_process.list_child_pids(500) == []
            mock.CloseHandle.assert_not_called()

    def test_a_failed_snapshot_equals_invalid_handle_value_only_declared_a_handle(self):
        as_an_undeclared_restype_answers_it = -1

        assert as_an_undeclared_restype_answers_it != win32_process._INVALID_HANDLE_VALUE
        assert win32_process._kernel32.CreateToolhelp32Snapshot.restype is (
            ctypes.wintypes.HANDLE)
        assert win32_process._kernel32.CreateToolhelp32Snapshot.argtypes == [
            ctypes.wintypes.DWORD, ctypes.wintypes.DWORD]

    def test_a_walk_that_cannot_even_start_is_no_children(self):
        with patch("fun_time.win32_process._kernel32") as mock:
            mock.CreateToolhelp32Snapshot.return_value = 4321
            mock.Process32FirstW.return_value = 0
            assert win32_process.list_child_pids(500) == []
            mock.CloseHandle.assert_called_once_with(4321)


class TestProcessRunning:
    def test_a_program_is_running_when_a_process_wears_its_name_in_any_case(self):
        with patch("fun_time.win32_process._kernel32") as mock:
            _answer_the_snapshot_with(mock, [(501, 500, "Notepad.exe"), (502, 4, "pi_server.exe")])
            assert win32_process.process_running("PI_SERVER.EXE") is True

    def test_a_name_that_is_only_part_of_a_running_programs_name_is_not_running(self):
        with patch("fun_time.win32_process._kernel32") as mock:
            _answer_the_snapshot_with(mock, [(501, 500, "pi_server.exe")])
            assert win32_process.process_running("server.exe") is False


class TestIterZorder:
    @staticmethod
    def _stack(mock, windows):
        by_hwnd = {hwnd: rest for hwnd, *rest in windows}
        order = [hwnd for hwnd, *_ in windows]

        mock.GetTopWindow.return_value = order[0] if order else 0
        mock.GetWindow.side_effect = lambda hwnd, _rel: (
            order[order.index(hwnd) + 1] if order.index(hwnd) + 1 < len(order) else 0)
        mock.IsWindowVisible.side_effect = lambda hwnd: 1 if by_hwnd[hwnd][1] else 0
        mock.IsIconic.side_effect = lambda hwnd: 1 if by_hwnd[hwnd][2] else 0
        mock.GetWindowTextLengthW.side_effect = lambda hwnd: len(by_hwnd[hwnd][0])
        mock.GetWindowTextW.side_effect = lambda hwnd, buf, _cap: setattr(
            buf, "value", by_hwnd[hwnd][0])
        mock.GetWindowLongW.return_value = 0

        def rect_of(hwnd, rect_ref):
            left, top, width, height = by_hwnd[hwnd][3]
            rect = rect_ref._obj
            rect.left, rect.top = left, top
            rect.right, rect.lower = left + width, top + height
            return 1

        mock.GetWindowRect.side_effect = rect_of

    def test_the_walk_follows_the_stacking_order_which_enumwindows_does_not_promise(self):
        with _user32_mocked() as mock:
            self._stack(mock, [
                (11, "Main Funestra", True, False, (0, 0, 100, 200)),
                (12, "Fun Time", True, False, (100, 0, 300, 400)),
            ])
            stacked = win32.iter_zorder()

        mock.EnumWindows.assert_not_called()
        assert [w.hwnd for w in stacked] == [11, 12]
        assert [w.title for w in stacked] == ["Main Funestra", "Fun Time"]
        assert stacked[1].rect == (100, 0, 300, 400)

    def test_hidden_minimized_and_untitled_windows_are_left_out(self):
        with _user32_mocked() as mock:
            self._stack(mock, [
                (11, "Hidden", False, False, (0, 0, 10, 10)),
                (12, "Minimized", True, True, (0, 0, 10, 10)),
                (13, "", True, False, (0, 0, 10, 10)),
                (14, "Main Funestra", True, False, (0, 0, 10, 10)),
            ])
            assert [w.hwnd for w in win32.iter_zorder()] == [14]

    def test_each_window_carries_whether_it_rides_the_topmost_band(self):
        with _user32_mocked() as mock:
            self._stack(mock, [(11, "Main Funestra", True, False, (0, 0, 10, 10))])
            mock.GetWindowLongW.return_value = win32.WS_EX_TOPMOST
            assert win32.iter_zorder()[0].topmost is True

    def test_an_empty_desktop_is_an_empty_stack(self):
        with _user32_mocked() as mock:
            mock.GetTopWindow.return_value = 0
            assert win32.iter_zorder() == []


class TestIsWindowMinimized:
    def test_an_iconic_window_reads_as_minimized(self):
        with _user32_mocked() as mock:
            mock.IsIconic.return_value = 1
            assert win32.is_window_minimized(4242) is True

    def test_anything_else_does_not(self):
        with _user32_mocked() as mock:
            mock.IsIconic.return_value = 0
            assert win32.is_window_minimized(4242) is False


class TestTheWindowChromeThisProcessGivesItsOwn:
    def test_the_taskbar_pass_keeps_minimize_and_close_and_drops_maximize(self):
        with _user32_mocked() as mock:
            mock.GetWindowLongW.return_value = 0
            win32.set_taskbar_window_styles(4242)

        style = next(c for c in mock.SetWindowLongW.call_args_list
                     if c.args[1] == win32.GWL_STYLE).args[2]
        assert style & win32.WS_SYSMENU
        assert style & win32.WS_MINIMIZEBOX
        assert not style & win32.WS_MAXIMIZEBOX

    def test_the_taskbar_pass_claims_a_taskbar_button(self):
        with _user32_mocked() as mock:
            mock.GetWindowLongW.return_value = win32.WS_EX_TOOLWINDOW
            win32.set_taskbar_window_styles(4242)

        ex_style = next(c for c in mock.SetWindowLongW.call_args_list
                        if c.args[1] == win32.GWL_EXSTYLE).args[2]
        assert ex_style & win32.WS_EX_APPWINDOW
        assert not ex_style & win32.WS_EX_TOOLWINDOW

    def test_the_taskbar_pass_keeps_the_bits_already_on_the_window(self):
        other = 0x00000100
        with _user32_mocked() as mock:
            mock.GetWindowLongW.return_value = other
            win32.set_taskbar_window_styles(4242)

        assert all(c.args[2] & other for c in mock.SetWindowLongW.call_args_list)

    def test_the_taskbar_pass_asks_the_frame_to_be_recalculated(self):
        with _user32_mocked() as mock:
            mock.GetWindowLongW.return_value = 0
            win32.set_taskbar_window_styles(4242)

        flags = mock.SetWindowPos.call_args.args[6]
        assert flags & win32.SWP_FRAMECHANGED
        assert flags & win32.SWP_NOSIZE
        assert flags & win32.SWP_NOMOVE
        assert flags & win32.SWP_NOZORDER

    def test_showing_and_hiding_an_own_window(self):
        with _user32_mocked() as mock:
            win32.hide_own_window_without_animation(4242)
            win32.show_own_window(4242)

        assert mock.ShowWindow.call_args_list == [
            call(4242, win32.SW_HIDE), call(4242, win32.SW_SHOW)]

    def test_the_topmost_floor_is_topmost_never_shown_and_never_focused(self):
        with _user32_mocked() as mock:
            mock.CreateWindowExW.return_value = 4242
            assert win32.create_topmost_floor() == 4242

        ex_style, _class, _title, style = mock.CreateWindowExW.call_args.args[:4]
        assert ex_style & win32.WS_EX_TOPMOST
        assert ex_style & win32.WS_EX_NOACTIVATE
        assert not style & WS_VISIBLE


class TestWhatHeIsUsing:
    def test_the_foreground_window_is_the_one_windows_names(self):
        with _user32_mocked() as mock:
            mock.GetForegroundWindow.return_value = 4242
            assert win32.foreground_window() == 4242
            mock.GetForegroundWindow.return_value = None
            assert win32.foreground_window() == 0

    def test_the_window_under_the_cursor_is_the_whole_window_not_the_part_of_it(self):
        with _user32_mocked() as mock:
            mock.GetCursorPos.return_value = 1
            mock.WindowFromPoint.return_value = 5151
            mock.GetAncestor.side_effect = lambda hwnd, how: {5151: 4242}[hwnd] if how == win32.GA_ROOT else 0
            assert win32.window_under_cursor() == 4242

    def test_no_cursor_to_read_is_no_window(self):
        with _user32_mocked() as mock:
            mock.GetCursorPos.return_value = 0
            assert win32.window_under_cursor() == 0
        mock.WindowFromPoint.assert_not_called()

