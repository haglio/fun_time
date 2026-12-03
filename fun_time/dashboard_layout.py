from __future__ import annotations

from dataclasses import dataclass, fields

from shared_ui.app_row import Rect, app_row
from shared_ui.spacing import (
    BUTTON_GROUP_GAP,
    BUTTON_SIZE_HUD,
    GAP_SMALL,
    MARGIN_STANDARD,
)


def add_rect_arguments(parser, *, prefix: str = "") -> None:
    for field in ("x", "y", "width", "height"):
        parser.add_argument(f"--{prefix}{field}".replace("_", "-"), type=int)


def rect_from_arguments(args, *, prefix: str = "") -> Rect | None:
    values = [getattr(args, f"{prefix}{field}") for field in ("x", "y", "width", "height")]
    return None if None in values else Rect(*values)


def client_rect_filling_frame(
    rect: Rect, *, left: int, upper: int, right: int, lower: int
) -> tuple[int, int, int, int]:
    # QWidget.setGeometry positions the client area, and the window manager draws the frame outside
    # it.
    return (
        rect.x + left,
        rect.y + upper,
        max(0, rect.width - left - right),
        max(0, rect.height - upper - lower),
    )


BUTTON = BUTTON_SIZE_HUD
GROUP_GAP = BUTTON_GROUP_GAP
PAD = MARGIN_STANDARD
_GROUPS = (4, 2, 2)
LOG_LIST_HEIGHT = 144
LOG_HEIGHT = MARGIN_STANDARD + BUTTON + GAP_SMALL + LOG_LIST_HEIGHT + MARGIN_STANDARD


@dataclass(frozen=True)
class DashboardBarLayout:
    height: int
    app_icon: Rect
    app_title: Rect
    quit_button: Rect
    omnipause_button: Rect
    help_button: Rect
    microphone_button: Rect
    favorites_button: Rect
    reset_all_button: Rect
    vr_button: Rect
    vr_reset_button: Rect

    @property
    def every_rect(self) -> tuple[Rect, ...]:
        placed = (getattr(self, field.name) for field in fields(self))
        return tuple(rect for rect in placed if isinstance(rect, Rect))

    @property
    def width(self) -> int:
        return max(rect.x + rect.width for rect in self.every_rect) + GROUP_GAP


def compute_dashboard_bar_layout() -> DashboardBarLayout:
    row = app_row(_GROUPS)
    room, every_funestra, crossing = row.buttons
    quit_button, omnipause_button, help_button, microphone_button = room
    favorites_button, reset_all_button = every_funestra
    vr_button, vr_reset_button = crossing
    return DashboardBarLayout(
        height=row.height,
        app_icon=row.logo,
        app_title=row.name,
        quit_button=quit_button,
        omnipause_button=omnipause_button,
        help_button=help_button,
        microphone_button=microphone_button,
        favorites_button=favorites_button,
        reset_all_button=reset_all_button,
        vr_button=vr_button,
        vr_reset_button=vr_reset_button,
    )


RFB_MODE_SELECTOR_HEIGHT = PAD * 2 + BUTTON


def dashboard_window_height() -> int:
    return compute_dashboard_bar_layout().height + LOG_HEIGHT + RFB_MODE_SELECTOR_HEIGHT
