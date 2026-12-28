from __future__ import annotations

import pytest

from fun_time.monitors import (
    FAKE_MONITORS_ENV,
    MonitorInfo,
    enumerate_monitors,
    missing_monitor,
    primary_and_secondary,
)
from tests.monitors import HIS_MONITORS, LANDSCAPE_MONITOR, PORTRAIT_MONITOR


def _mi(x: int, y: int, w: int, h: int) -> MonitorInfo:
    return MonitorInfo(x=x, y=y, width=w, height=h)


@pytest.mark.parametrize("listed", [HIS_MONITORS, HIS_MONITORS[::-1]], ids=["landscape first", "portrait first"])
def test_the_landscape_monitor_is_primary_and_the_portrait_one_secondary_in_whatever_order_windows_lists_them(listed):
    assert primary_and_secondary(listed) == (LANDSCAPE_MONITOR, PORTRAIT_MONITOR)


def test_the_first_monitor_listed_of_each_geometry_is_the_one_used():
    another_landscape, another_portrait = _mi(4000, 0, 1920, 1080), _mi(6000, 0, 1080, 1920)

    assert primary_and_secondary([*HIS_MONITORS, another_landscape, another_portrait]) == HIS_MONITORS


@pytest.mark.parametrize(("here", "missing"), [
    (HIS_MONITORS, None),
    ([LANDSCAPE_MONITOR], "portrait"),
    ([LANDSCAPE_MONITOR, LANDSCAPE_MONITOR], "portrait"),
    ([PORTRAIT_MONITOR], "landscape"),
])
def test_the_monitor_that_is_missing_is_named_by_its_geometry(here, missing):
    assert missing_monitor(here) == missing


def test_a_layout_is_never_planned_with_a_monitor_missing():
    with pytest.raises(ValueError, match="The portrait monitor is missing"):
        primary_and_secondary([LANDSCAPE_MONITOR])


def test_the_monitors_this_machine_has_are_read_from_windows(monkeypatch):
    monkeypatch.delenv(FAKE_MONITORS_ENV)

    monitors = enumerate_monitors()

    assert monitors
    assert all(monitor.width > 0 and monitor.height > 0 for monitor in monitors)


def test_fake_monitors_replace_whatever_the_machine_lists(monkeypatch):
    monkeypatch.setenv(FAKE_MONITORS_ENV, "0,0,2560,1392;2560,0,1440,3440")

    assert enumerate_monitors() == [_mi(0, 0, 2560, 1392), _mi(2560, 0, 1440, 3440)]
