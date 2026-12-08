from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from fun_time.config import LayoutConfig
from fun_time.crown import Crown
from fun_time.event_log import (
    EVENT_LOG_FILENAME,
    SOURCE_DASH,
    EventRecord,
    is_announcement,
    read_events,
)
from fun_time.message_placement import FunestraRects, funestra_window, message_target_rect
from fun_time.overlay_progress import loading_screen_is_up
from fun_time.shared_state import read_shared_state, shared_state_path
from fun_time.unlogged_messages import UnloggedMessages
from fun_time.window_layout import ScreenLayout, screen_layout, secondary_monitor_rects

FLASH_POLL_MS = 250


def funestra_rects(screens: ScreenLayout, majority: Crown = Crown.PORTRAIT) -> FunestraRects:
    seats = secondary_monitor_rects(screens.secondary_monitor, screens.config, majority=majority)
    return FunestraRects(
        main=seats.main,
        portrait=seats.portrait,
        landscape=screens.plan.landscape,
        dash=screens.plan.dashboard,
    )


def screens_if_known(layout: LayoutConfig) -> ScreenLayout | None:
    try:
        return screen_layout(layout)
    except (ValueError, OSError):
        return None


class MessageFeed:
    def __init__(
        self,
        state_dir: Path,
        screens: ScreenLayout | None,
        *,
        make_overlay: Callable[[], object],
        held: bool,
        list_what_was_heard: Callable[[list[EventRecord]], None],
        list_records: Callable[[list[EventRecord]], None] = lambda _records: None,
        on_arrival: Callable[[], None] = lambda: None,
        dashboard_window: Callable[[], int | None] = lambda: None,
    ) -> None:
        self._dashboard_window = dashboard_window
        self._state_dir = state_dir
        self._offset = 0
        self._held = held
        self._list_what_was_heard = list_what_was_heard
        self._list_records = list_records
        self._waiting: list[EventRecord] = []
        self._screens = screens
        self.overlay = make_overlay() if self._screens is not None else None
        self._unlogged = (UnloggedMessages(state_dir, on_arrival=on_arrival)
                          if self.overlay is not None else None)

    @property
    def funestra_rects(self) -> FunestraRects | None:
        if self._screens is None:
            return None
        return funestra_rects(self._screens, self._majority())

    def _majority(self) -> Crown:
        state = read_shared_state(shared_state_path(self._state_dir))
        return Crown.PORTRAIT if state is None else state.majority

    def poll(self) -> None:
        records, self._offset = read_events(
            self._state_dir / EVENT_LOG_FILENAME, self._offset)
        self._flash(records)
        listed = [record for record in records if record.message]
        if listed:
            self._list_records(listed)

    def _flash(self, records: list[EventRecord]) -> None:
        if self.overlay is None or self._screens is None:
            return
        self._waiting.extend(filter(is_announcement, records))
        if self._held:
            if loading_screen_is_up(self._state_dir):
                return
            self._held = False
        unlogged = self._unlogged.take_all()
        if unlogged:
            self._list_what_was_heard(unlogged)
        announcements = sorted([*self._waiting, *unlogged], key=lambda record: record.ts)
        self._waiting = []
        if not announcements:
            return
        rects = self.funestra_rects
        for record in announcements:
            self.overlay.flash(record, message_target_rect(record.source, rects),
                               window=self._window_under(record.source))

    def _window_under(self, source: str) -> int | None:
        if source == SOURCE_DASH:
            return self._dashboard_window()
        return funestra_window(self._state_dir, source)

    def shutdown(self) -> None:
        if self._unlogged is not None:
            self._unlogged.stop()
        if self.overlay is not None:
            self.overlay.shutdown()
            self.overlay = None
