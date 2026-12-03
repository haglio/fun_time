from __future__ import annotations

from dataclasses import dataclass, fields

import pytest
from shared_ui.spacing import BUTTON_GAP, BUTTON_SIZE_HUD, MARGIN_STANDARD

from fun_time.dashboard_app import DashboardLaunchGeometry, parse_args
from fun_time.dashboard_layout import (
    BUTTON,
    GROUP_GAP,
    DashboardBarLayout,
    Rect,
    client_rect_filling_frame,
    compute_dashboard_bar_layout,
    dashboard_window_height,
    rect_from_arguments,
)
from fun_time.monitors import MonitorInfo
from fun_time.window_layout import MonitorRect, WindowRect


def test_the_bar_reads_left_to_right_in_the_order_it_is_written():
    layout = compute_dashboard_bar_layout()

    xs = [rect.x for rect in layout.every_rect]
    assert xs == sorted(xs)
    assert layout.app_icon.x == MARGIN_STANDARD


def test_the_vr_reset_stands_beside_the_crossing_it_belongs_with():
    layout = compute_dashboard_bar_layout()

    assert layout.vr_reset_button.y == layout.vr_button.y
    assert layout.vr_reset_button.x == layout.vr_button.x + layout.vr_button.width + BUTTON_GAP


def test_the_bar_is_wide_enough_for_the_control_only_a_headset_session_draws():
    layout = compute_dashboard_bar_layout()
    last = layout.vr_reset_button

    assert layout.width == last.x + last.width + GROUP_GAP
    assert all(layout.width >= rect.x + rect.width + GROUP_GAP for rect in layout.every_rect)


def test_nothing_in_the_bar_overlaps_anything_else():
    layout = compute_dashboard_bar_layout()

    for index, first in enumerate(layout.every_rect):
        for second in layout.every_rect[index + 1:]:
            assert (first.x + first.width <= second.x
                    or second.x + second.width <= first.x)


def test_the_microphone_is_a_button_in_the_run_not_a_light_adrift_past_a_gap():
    layout = compute_dashboard_bar_layout()

    assert layout.microphone_button.height == layout.quit_button.height == BUTTON
    assert layout.microphone_button.y == layout.quit_button.y
    assert layout.microphone_button.x == layout.help_button.x + BUTTON + BUTTON_GAP


def test_everything_sits_on_one_line_inside_the_bars_height():
    layout = compute_dashboard_bar_layout()

    for rect in layout.every_rect:
        assert rect.y >= 0
        assert rect.y + rect.height <= layout.height


def test_the_window_leaves_the_log_the_app_the_bar_does_not_take():
    layout = compute_dashboard_bar_layout()

    assert dashboard_window_height() - layout.height >= 150


def test_client_rect_filling_frame_insets_by_the_chrome():
    rect = Rect(100, 200, 400, 300)

    assert client_rect_filling_frame(rect, left=8, upper=31, right=8, lower=8) == (
        108, 231, 384, 261)
    assert client_rect_filling_frame(rect, left=0, upper=0, right=0, lower=0) == (
        100, 200, 400, 300)


def test_the_bars_buttons_match_the_huds_right_below_them_in_size():
    assert BUTTON == BUTTON_SIZE_HUD


def test_one_rectangle_under_every_name_the_session_calls_it():
    every_name = (MonitorRect, WindowRect, MonitorInfo, DashboardLaunchGeometry)

    assert all(name is Rect for name in every_name)


def test_a_rect_built_by_position_is_x_y_width_height_in_that_order():
    assert list(Rect._fields) == ["x", "y", "width", "height"]
    assert Rect(1, 2, 3, 4) == Rect(x=1, y=2, width=3, height=4)


def test_a_rect_unpacks_the_way_the_familys_pillow_painters_take_one():
    x, y, width, height = Rect(1, 2, 3, 4)

    assert (x, y, width, height) == (1, 2, 3, 4)


class TestARectOnACommandLine:
    def test_all_four_flags_name_a_rect(self):
        args = parse_args(["state/m.ini", "--x", "100", "--y", "200",
                           "--width", "300", "--height", "400"])

        assert rect_from_arguments(args) == Rect(100, 200, 300, 400)

    @pytest.mark.parametrize("given", ["--x", "--y", "--width", "--height"])
    def test_any_one_of_them_missing_is_not_a_rect(self, given: str):
        args = parse_args(["state/m.ini", given, "100"])

        assert rect_from_arguments(args) is None

    def test_a_prefixed_quartet_is_its_own_rect(self):
        args = parse_args(["state/m.ini", "--core-place-x", "1", "--core-place-y", "2",
                           "--core-place-width", "3", "--core-place-height", "4"])

        assert rect_from_arguments(args, prefix="core_place_") == Rect(1, 2, 3, 4)
        assert rect_from_arguments(args) is None


def test_a_control_declared_as_a_field_is_counted_in_the_bars_width():
    @dataclass(frozen=True)
    class WithOneMore(DashboardBarLayout):
        one_more: Rect

    bar = compute_dashboard_bar_layout()
    far_right = Rect(10_000, MARGIN_STANDARD, BUTTON, BUTTON)
    layout = WithOneMore(**{field.name: getattr(bar, field.name) for field in fields(bar)},
                         one_more=far_right)

    assert layout.every_rect[-1] == far_right
    assert layout.width == 10_000 + BUTTON + GROUP_GAP
