from __future__ import annotations

from collections.abc import Iterable

from fun_time.dashboard_layout import Rect
from fun_time.monitors import FAKE_MONITORS_ENV

LANDSCAPE_MONITOR = Rect(0, 0, 2560, 1392)
PORTRAIT_MONITOR = Rect(2560, 0, 1440, 3440)
HIS_MONITORS = (LANDSCAPE_MONITOR, PORTRAIT_MONITOR)


def as_fake_monitors(monitors: Iterable[Rect]) -> str:
    return ";".join(f"{m.x},{m.y},{m.width},{m.height}" for m in monitors)


def only_these_monitors(monkeypatch, *monitors: Rect) -> None:
    monkeypatch.setenv(FAKE_MONITORS_ENV, as_fake_monitors(monitors))
