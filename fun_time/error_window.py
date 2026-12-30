from __future__ import annotations

from pathlib import Path

from app_support.work_on_this import WorkOnThis
from shared_ui.error_window import show_error_in_a_process_of_its_own

from fun_time import preview_marker
from fun_time.project_paths import PROJECT_DIR, PROJECT_ICON

WORK_ON_THIS = WorkOnThis("Fun Time", PROJECT_DIR)


def show_fun_time_error(message: str) -> None:
    # Qt loads only for this: most of what calls it runs before, or without, any window.
    from shared_ui.alert import show_error  # noqa: PLC0415

    show_error(*_titled(message), icon=_app_icon(), work_on_this=WORK_ON_THIS)


def leave_a_fun_time_error_up(message: str) -> None:
    show_error_in_a_process_of_its_own(*_titled(message), icon=_app_icon(), work_on_this=WORK_ON_THIS)


def show_fun_time_warning(message: str) -> None:
    from shared_ui.alert import show_warning  # noqa: PLC0415

    show_warning(*_titled(message), icon=_app_icon())


def _titled(message: str) -> tuple[str, str]:
    return preview_marker.app_title(preview_marker.shown_as()), message


def _app_icon() -> Path:
    return preview_marker.icon_file(PROJECT_ICON, preview_marker.shown_as())
