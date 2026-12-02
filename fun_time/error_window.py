from __future__ import annotations

from app_support.work_on_this import WorkOnThis

from fun_time import preview_marker
from fun_time.project_paths import PROJECT_DIR, PROJECT_ICON

WORK_ON_THIS = WorkOnThis("Fun Time", PROJECT_DIR)


def show_fun_time_error(message: str) -> None:
    # Qt loads only for this: most of what calls it runs before, or without, any window.
    from shared_ui.alert import show_error  # noqa: PLC0415

    shown = preview_marker.shown_as()
    show_error(preview_marker.app_title(shown), message, icon=preview_marker.icon_file(PROJECT_ICON, shown),
               work_on_this=WORK_ON_THIS)
