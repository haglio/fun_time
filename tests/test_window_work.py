from __future__ import annotations

from dataclasses import replace

import pytest

from fun_time.bridge_records import Op, WindowOp
from fun_time.session_environment import SessionEnvironment
from fun_time.shared_state import BridgeState
from fun_time.window_names import ORIGENERATOR_WINDOW
from fun_time.window_work import WINDOW_OPS
from tests.loop_parts import WindowsThatWriteDownWhatTheyAreAsked, made_up_window_work

HOSTING = BridgeState(origenerator_core_ready=True)
PAUSED_WHILE_HOSTING = replace(HOSTING, omni_paused=True)


@pytest.mark.parametrize(("op", "state", "asked"), [
    (WindowOp(op=Op.SHOW_WINDOW, key="portrait"), HOSTING, ("show", "portrait")),
    (WindowOp(op=Op.HIDE_WINDOW, key="portrait"), HOSTING, ("hide_after_settle", "portrait")),
    (WindowOp(op=Op.ACTIVATE_WINDOW, key=ORIGENERATOR_WINDOW), HOSTING,
     ("activate", ORIGENERATOR_WINDOW)),
    (WindowOp(op=Op.MINIMIZE_WINDOW, key="landscape"), HOSTING, ("park", "landscape")),
    (WindowOp(op=Op.RESTORE_PARKED), HOSTING, ("restore_parked",)),
    (WindowOp(op=Op.RESTACK_CORE), PAUSED_WHILE_HOSTING, ("restack_core", True, True)),
    (WindowOp(op=Op.SEAT_CORE), PAUSED_WHILE_HOSTING, ("seat_core", True)),
    (WindowOp(op=Op.DISABLE_ALL_TOPMOST), HOSTING, ("remove_all_topmost",)),
    (WindowOp(op=Op.RESTORE_ALL_TOPMOST), HOSTING, ("restore_all_topmost", True)),
])
def test_each_window_op_asks_the_windows_for_its_own_move(tmp_path, op, state, asked):
    windows = WindowsThatWriteDownWhatTheyAreAsked()

    made_up_window_work(tmp_path, windows=windows).run(op, state)

    assert windows.asked == [asked]


def test_every_window_op_is_one_the_table_above_tries():
    tried = {Op.SHOW_WINDOW, Op.HIDE_WINDOW, Op.ACTIVATE_WINDOW, Op.MINIMIZE_WINDOW,
             Op.RESTORE_PARKED, Op.RESTACK_CORE, Op.SEAT_CORE, Op.DISABLE_ALL_TOPMOST,
             Op.RESTORE_ALL_TOPMOST}

    assert set(WINDOW_OPS) == tried


def test_an_integration_run_never_takes_the_foreground_for_a_window(tmp_path):
    windows = WindowsThatWriteDownWhatTheyAreAsked()
    work = made_up_window_work(tmp_path, windows=windows, env=SessionEnvironment(integration=True))

    work.run(WindowOp(op=Op.ACTIVATE_WINDOW, key=ORIGENERATOR_WINDOW), BridgeState())

    assert windows.asked == []


@pytest.mark.parametrize(("state", "core_is_among_them"), [(BridgeState(), False), (HOSTING, True)])
def test_omniminimize_minimizes_core_only_once_it_shows(tmp_path, state, core_is_among_them):
    windows = WindowsThatWriteDownWhatTheyAreAsked()

    made_up_window_work(tmp_path, windows=windows).minimize_all(state)

    (move, names), = windows.asked
    assert move == "minimize_all"
    assert "main_funestra" in names
    assert (ORIGENERATOR_WINDOW in names) is core_is_among_them


class APlaceholder:
    def __init__(self) -> None:
        self.down = 0
        self.hwnd = 8501

    def take_it_down(self) -> None:
        self.down += 1


class TestThePlaceholderOverCoresPlace:
    def test_it_stays_up_until_core_has_its_place(self, tmp_path):
        work = made_up_window_work(tmp_path)
        placeholder = APlaceholder()

        work.the_placeholder_holds_cores_place(placeholder)
        stayed_up = placeholder.down == 0
        work.core_has_its_place()

        assert (stayed_up, placeholder.down) == (True, 1)

    def test_it_stands_among_fun_times_windows_until_core_has_its_place(self, tmp_path):
        windows = WindowsThatWriteDownWhatTheyAreAsked()
        work = made_up_window_work(tmp_path, windows=windows)
        placeholder = APlaceholder()

        work.the_placeholder_holds_cores_place(placeholder)
        work.core_has_its_place()

        assert windows.asked == [("cover_cores_place", placeholder.hwnd), ("uncover_cores_place",)]

    def test_it_comes_down_at_once_when_core_already_has_its_place(self, tmp_path):
        work = made_up_window_work(tmp_path)
        placeholder = APlaceholder()

        work.core_has_its_place()
        work.the_placeholder_holds_cores_place(placeholder)

        assert placeholder.down == 1

    def test_it_comes_down_in_turn_after_the_moves_that_put_core_in_its_place(self, tmp_path):
        windows = WindowsThatWriteDownWhatTheyAreAsked()
        work = made_up_window_work(tmp_path, windows=windows)
        placeholder = APlaceholder()
        work.the_placeholder_holds_cores_place(placeholder)

        work.core_has_its_place()

        assert windows.turns == ["take_the_placeholder_down"]

    def test_it_comes_down_when_fun_time_closes_before_core_is_ready(self, tmp_path):
        work = made_up_window_work(tmp_path)
        placeholder = APlaceholder()
        work.the_placeholder_holds_cores_place(placeholder)

        work.close()

        assert placeholder.down == 1

    def test_core_holding_its_place_is_known_once_it_has(self, tmp_path):
        work = made_up_window_work(tmp_path)
        before = work.core_holds_its_place

        work.core_has_its_place()

        assert (before, work.core_holds_its_place) == (False, True)


class TestOrigeneratorWindowConverger:
    def test_no_converge_undoes_where_omnipause_put_the_hosted_window(self, tmp_path):
        windows = WindowsThatWriteDownWhatTheyAreAsked()

        made_up_window_work(tmp_path, windows=windows).converge_origenerator_window(
            PAUSED_WHILE_HOSTING)

        assert windows.asked == []

    @pytest.mark.parametrize("state", [BridgeState(), HOSTING])
    def test_outside_omnipause_the_windows_are_asked_whether_core_shows(self, tmp_path, state):
        windows = WindowsThatWriteDownWhatTheyAreAsked()

        made_up_window_work(tmp_path, windows=windows).converge_origenerator_window(state)

        assert windows.asked == [("converge_origenerator_window",
                                  state.origenerator_core_ready)]
