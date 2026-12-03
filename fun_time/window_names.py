from __future__ import annotations

from shared_ui.preview import Preview, window_title

from .win32 import name_the_window

FIXED_TOPMOST_WINDOWS: tuple[str, ...] = ("portrait", "landscape", "dashboard", "main_funestra")

ORIGENERATOR_WINDOW = "origenerator"

ORIGENERATOR_TITLE = "Origenerator"
_A_PREVIEWS_CAPTION = window_title(ORIGENERATOR_TITLE, Preview(feature=None))


def is_origenerators_caption(caption: str) -> bool:
    return caption == ORIGENERATOR_TITLE or caption.startswith(_A_PREVIEWS_CAPTION)

MANAGED_WINDOWS: tuple[str, ...] = (*FIXED_TOPMOST_WINDOWS, ORIGENERATOR_WINDOW)

WHAT_THE_RECORD_CALLS_EACH_WINDOW: dict[str, str] = {
    "main_funestra": "the Main Funestra",
    "portrait": "the Portrait Satellite",
    "landscape": "the Landscape Satellite",
    "dashboard": "the Dashboard",
    ORIGENERATOR_WINDOW: "Origenerator Core",
    "library": "the library",
}


def what_the_record_calls(window_name: str) -> str:
    return WHAT_THE_RECORD_CALLS_EACH_WINDOW[window_name]


def name_in_the_record(window_name: str, hwnd: int) -> None:
    name_the_window(hwnd, what_the_record_calls(window_name))


def window_is_topmost(window_name: str, *, core_shows: bool = False) -> bool:
    return window_name != ORIGENERATOR_WINDOW or core_shows


def visible_windows(*, core_shows: bool = False) -> list[str]:
    return [*FIXED_TOPMOST_WINDOWS, *((ORIGENERATOR_WINDOW,) if core_shows else ())]
