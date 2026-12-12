from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from functools import partial

from app_support.win32 import Win32Windows, window_exists
from app_support.window_family import (
    WindowFamily,
    Windows,
    bring_forward_with,
    keep_out_of_alt_tab,
    let_back_into_alt_tab,
    others_among,
    say_what_became,
)

from . import preview_marker
from .calls_in_turn import AtOnce, CallsInTurn
from .win32 import (
    activate_window,
    find_window_by_pid,
    find_window_by_title,
    find_window_for_process,
    is_window_minimized,
    is_window_topmost,
    minimize_window,
    place_window,
    raise_above_every_window_not_on_top,
    restore_window,
    set_always_on_top,
    window_process,
    window_rect,
)
from .window_layout import SecondaryMonitorRects, WindowRect
from .window_names import (
    FIXED_TOPMOST_WINDOWS,
    MANAGED_WINDOWS,
    ORIGENERATOR_WINDOW,
    is_origenerators_caption,
    name_in_the_record,
    visible_windows,
    what_the_record_calls,
)
from .windows_bridge_startup import (
    SATELLITE_LANDSCAPE_TITLE,
    SATELLITE_PORTRAIT_TITLE,
)

logger = logging.getLogger(__name__)


MAIN_BLANK_SETTLE_S = 0.25


def leave_alt_tab_to_the_dashboard(hwnds_by_window: Mapping[str, int]) -> None:
    keep_out_of_alt_tab(
        WindowFamily(everyone=lambda: list(hwnds_by_window.values()),
                     entry=lambda: hwnds_by_window.get("dashboard", 0)),
        Win32Windows())


def find_origenerators_window(pid: int) -> int:
    return find_window_for_process(pid, is_origenerators_caption, include_hidden=True)


def _by_pid_else_by_its_whole_caption(pid: int, caption: str) -> int:
    return find_window_by_pid(pid) or find_window_by_title(
        caption, exact=True, opened_by=pid)


def _minimize_to_its_taskbar_button(hwnd: int) -> None:
    minimize_window(hwnd, activate_the_next_window=False)


def _restore_where_windows_kept_it(hwnd: int) -> None:
    restore_window(hwnd, activate=False)


@dataclass(frozen=True)
class ChildPids:
    main_funestra: int = 0
    portrait: int = 0
    landscape: int = 0
    dashboard: int = 0
    origenerator: int = 0


WINDOW_WORK_THREAD = "fun-time-window-work"
_THE_WINDOW_WORK = "the window work"
_WHAT_ALT_TAB_LISTS = "what alt-tab lists"


class FunTimeWindows:
    def __init__(
        self,
        *,
        pids: ChildPids,
        hwnds_seen_while_visible: dict[str, int] | None = None,
        clock: Callable[[], float] = time.monotonic,
        calls: CallsInTurn | AtOnce | None = None,
        windows: Windows | None = None,
    ) -> None:
        self.pids = pids
        self._hwnds_kept_for_when_hidden: dict[str, int] = dict(hwnds_seen_while_visible or {})
        self.clock = clock
        self._calls = calls or CallsInTurn(lambda _key: WINDOW_WORK_THREAD)
        self._pending_hides: dict[str, float] = {}
        self._parked_hwnds: list[int] = []
        self._minimized_hwnds: list[int] = []
        self._windows = windows
        self._minimized_for_the_mode: set[int] = set()
        self._last_used_elsewhere = 0
        self._it_was_above_ours = False
        self._cores_placeholder = 0

    def in_turn(self, what: str, work: Callable[[], object]) -> threading.Event:
        return self._calls.make(_THE_WINDOW_WORK, work, what=what)

    def moving(self) -> bool:
        return bool(self._calls.waiting(_THE_WINDOW_WORK))

    def hwnd(self, window_name: str) -> int:
        if window_name == ORIGENERATOR_WINDOW:
            self._forget_origenerators_loading_screen_once_it_closes()
        hwnd = self._hwnds_kept_for_when_hidden.get(window_name, 0)
        if hwnd:
            return hwnd
        if window_name == "main_funestra":
            hwnd = _by_pid_else_by_its_whole_caption(self.pids.main_funestra, "Main Funestra")
        elif window_name == "portrait":
            hwnd = _by_pid_else_by_its_whole_caption(self.pids.portrait, SATELLITE_PORTRAIT_TITLE)
        elif window_name == "landscape":
            hwnd = _by_pid_else_by_its_whole_caption(self.pids.landscape, SATELLITE_LANDSCAPE_TITLE)
        elif window_name == "dashboard":
            hwnd = self._dashboard_hwnd()
        elif window_name == ORIGENERATOR_WINDOW:
            hwnd = find_origenerators_window(self.pids.origenerator)
        if hwnd:
            self._hwnds_kept_for_when_hidden[window_name] = hwnd
            name_in_the_record(window_name, hwnd)
        return hwnd

    def _forget_origenerators_loading_screen_once_it_closes(self) -> None:
        hwnd = self._hwnds_kept_for_when_hidden.get(ORIGENERATOR_WINDOW, 0)
        if hwnd and not window_exists(hwnd):
            self._hwnds_kept_for_when_hidden.pop(ORIGENERATOR_WINDOW, None)

    def _dashboard_hwnd(self) -> int:
        hwnd = find_window_by_pid(self.pids.dashboard) if self.pids.dashboard else 0
        if not hwnd:
            hwnd = find_window_by_title(
                preview_marker.app_title(preview_marker.shown_as()), exact=True,
                opened_by=self.pids.dashboard)
            if hwnd:
                logger.info(
                    "Dashboard found by title (hwnd=%d) but NOT by pid %d",
                    hwnd, self.pids.dashboard,
                )
        return hwnd

    def cover_cores_place(self, hwnd: int) -> None:
        self._cores_placeholder = hwnd

    def uncover_cores_place(self) -> None:
        self._cores_placeholder = 0

    def _the_windows(self) -> Windows:
        if self._windows is None:
            self._windows = Win32Windows()
        return self._windows

    def _family(self, window_names: Iterable[str]) -> WindowFamily:
        window_names = tuple(window_names)
        return WindowFamily(
            everyone=lambda: [*(self.hwnd(window_name) for window_name in window_names),
                              self._cores_placeholder],
            entry=lambda: self.hwnd("dashboard"),
            may_bring_back=lambda hwnd: hwnd not in self._minimized_for_the_mode)

    def keep_out_of_alt_tab(self) -> threading.Event:
        return self._calls.make(_WHAT_ALT_TAB_LISTS, lambda: keep_out_of_alt_tab(
            self._family(MANAGED_WINDOWS), self._the_windows()), what="keep_out_of_alt_tab")

    def let_back_into_alt_tab(self) -> threading.Event:
        return self._calls.make(_WHAT_ALT_TAB_LISTS, lambda: let_back_into_alt_tab(
            self._family(MANAGED_WINDOWS), self._the_windows()), what="let_back_into_alt_tab")

    def bring_forward_with(self, foreground: int, *, core_shows: bool) -> threading.Event | None:
        names = visible_windows(core_shows=core_shows)
        family = self._family(names)
        picked = self._the_windows().root_of(foreground)
        if picked not in family.present():
            logger.info("Another program's window came to the front: window %d; the Dashboard is "
                        "window %d", picked, self.hwnd("dashboard"))
            return None
        named = {self.hwnd(name): what_the_record_calls(name) for name in names}
        named[self._cores_placeholder] = "the Core placeholder"

        def bring_them() -> None:
            what_became = bring_forward_with(family, self._the_windows(), foreground) or []
            logger.info("You picked %s, and %d other program's window still sits among Fun "
                        "Time's windows", named[picked],
                        others_among(family, self._the_windows()))
            logger.info("Of the rest, %s", say_what_became(
                what_became, lambda hwnd: named.get(hwnd, f"window {hwnd}")))

        return self.in_turn("bring_forward_with", bring_them)

    def the_dashboard_came_to_the_front(self, *, core_shows: bool) -> threading.Event | None:
        dashboard = self.hwnd("dashboard")
        if not others_among(self._family(visible_windows(core_shows=core_shows)), self._the_windows()):
            logger.info("The Dashboard came to the front with no other program's window among "
                        "Fun Time's, so nothing else moves")
            return None
        return self.bring_forward_with(dashboard, core_shows=core_shows)

    def _ours_in_the_stack(self, *, core_shows: bool) -> list[int]:
        windows = self._the_windows()
        return [hwnd for hwnd in self._family(visible_windows(core_shows=core_shows)).present()
                if windows.is_shown(hwnd) and not windows.is_minimized(hwnd)
                and not windows.is_on_top(hwnd)]

    def note_in_front(self, in_front: int, *, core_shows: bool) -> None:
        self._remember_if_elsewhere(in_front, self._ours_in_the_stack(core_shows=core_shows))

    def _remember_if_elsewhere(self, in_front: int, ours: list[int]) -> None:
        windows = self._the_windows()
        in_front = windows.root_of(in_front) if in_front else 0
        if (in_front and in_front not in ours and not windows.is_on_top(in_front)
                and in_front != self._last_used_elsewhere):
            self._last_used_elsewhere, self._it_was_above_ours = in_front, False

    def raised_above(self, in_front: int, *, core_shows: bool) -> int:
        windows = self._the_windows()
        ours = self._ours_in_the_stack(core_shows=core_shows)
        self._remember_if_elsewhere(in_front, ours)
        used = self._last_used_elsewhere
        if used and (not windows.is_shown(used) or windows.is_minimized(used)):
            used = self._last_used_elsewhere = 0
        if not used or not ours or self.moving():
            self._it_was_above_ours = False
            return 0
        highest = windows.top_to_bottom([used, *ours])[0]
        it_was_above_ours, self._it_was_above_ours = self._it_was_above_ours, highest == used
        rose_past_it = it_was_above_ours and highest != used
        return highest if rose_past_it and windows.root_of(in_front) not in ours else 0

    def _minimize_for_the_mode(self, hwnd: int) -> None:
        self._minimized_for_the_mode.add(hwnd)
        _minimize_to_its_taskbar_button(hwnd)

    def _restore(self, hwnd: int) -> None:
        self._minimized_for_the_mode.discard(hwnd)
        _restore_where_windows_kept_it(hwnd)

    def show(self, window_name: str) -> threading.Event:
        return self.in_turn(f"show({window_name})", lambda: self._show(window_name))

    def _show(self, window_name: str) -> None:
        self._pending_hides.pop(window_name, None)
        hwnd = self.hwnd(window_name)
        if hwnd:
            self._restore(hwnd)

    def activate(self, window_name: str) -> threading.Event:
        return self.in_turn(f"activate({window_name})", lambda: self._activate(window_name))

    def _activate(self, window_name: str) -> None:
        hwnd = self.hwnd(window_name)
        if hwnd:
            activate_window(hwnd)

    def hide_after_settle(self, window_name: str) -> threading.Event:
        # Minimizing freezes a window's Alt-Tab thumbnail, since Windows stops compositing it, so
        # the window gets a frame or two first.
        due = self.clock() + MAIN_BLANK_SETTLE_S
        return self.in_turn(f"hide_after_settle({window_name})",
                            lambda: self._pending_hides.__setitem__(window_name, due))

    def flush_pending_hides(self) -> None:
        now = self.clock()
        if any(now >= due for due in list(self._pending_hides.values())):
            self.in_turn("flush_pending_hides", lambda: self._minimize_what_is_due(now))

    def _minimize_what_is_due(self, now: float) -> None:
        for window_name in [r for r, due in self._pending_hides.items() if now >= due]:
            del self._pending_hides[window_name]
            self._minimize(window_name)

    def _minimize(self, window_name: str) -> None:
        hwnd = self.hwnd(window_name)
        if hwnd:
            self._minimize_for_the_mode(hwnd)

    def park(self, window_name: str) -> threading.Event:
        return self.in_turn(f"park({window_name})", lambda: self._park(window_name))

    def _park(self, window_name: str) -> None:
        hwnd = self.hwnd(window_name)
        if not hwnd:
            return
        _minimize_to_its_taskbar_button(hwnd)
        if hwnd not in self._parked_hwnds:
            self._parked_hwnds.append(hwnd)

    def restore_parked(self) -> threading.Event:
        return self.in_turn("restore_parked", self._restore_parked)

    def _restore_parked(self) -> None:
        for hwnd in self._parked_hwnds:
            self._restore(hwnd)
        self._parked_hwnds = []

    def minimize_all(self, window_names: Iterable[str]) -> threading.Event:
        window_names = tuple(window_names)
        return self.in_turn("minimize_all", lambda: self._minimize_all(window_names))

    def _minimize_all(self, window_names: tuple[str, ...]) -> None:
        self._minimized_hwnds = []
        for window_name in window_names:
            hwnd = self.hwnd(window_name)
            if hwnd:
                _minimize_to_its_taskbar_button(hwnd)
                self._minimized_hwnds.append(hwnd)

    def restore_minimized(self) -> threading.Event:
        return self.in_turn("restore_minimized", self._restore_minimized)

    def _restore_minimized(self) -> None:
        for hwnd in self._minimized_hwnds:
            self._restore(hwnd)
        self._minimized_hwnds = []
        self._parked_hwnds = []

    def seat(self, rects: SecondaryMonitorRects) -> None:
        self.place([("portrait", rects.portrait), ("main_funestra", rects.main)])

    def takes_typing(self, window: int, process: int) -> bool:
        if not process:
            return False
        hwnd = self.hwnd(ORIGENERATOR_WINDOW)
        return bool(hwnd) and process == window_process(hwnd)

    def place(self, placements: Iterable[tuple[str, WindowRect]]) -> None:
        placements = tuple(placements)
        if self.moving() or not self._moves(placements):
            return
        self.in_turn("place", lambda: self._place(placements))

    def _moves(self, placements: tuple[tuple[str, WindowRect], ...]) -> list[tuple[int, WindowRect]]:
        moves = []
        for window_name, rect in placements:
            hwnd = self.hwnd(window_name)
            if not hwnd or is_window_minimized(hwnd):
                continue
            now = window_rect(hwnd)
            if now != (rect.x, rect.y, rect.width, rect.height):
                growth = rect.width * rect.height - (now[2] * now[3] if now else 0)
                moves.append((growth, hwnd, rect))
        return [(hwnd, rect) for _growth, hwnd, rect in sorted(moves, key=lambda move: move[0])]

    def _place(self, placements: tuple[tuple[str, WindowRect], ...]) -> None:
        for hwnd, rect in self._moves(placements):
            place_window(hwnd, rect.x, rect.y, rect.width, rect.height)

    def remove_all_topmost(self) -> threading.Event:
        return self.in_turn("remove_all_topmost", self._remove_all_topmost)

    def _remove_all_topmost(self) -> None:
        for hwnd in self._family(MANAGED_WINDOWS).present():
            set_always_on_top(hwnd, False)

    def restore_all_topmost(self, *, core_shows: bool) -> threading.Event:
        return self.in_turn("restore_all_topmost",
                            lambda: self._restore_all_topmost(core_shows=core_shows))

    def _restore_all_topmost(self, *, core_shows: bool) -> None:
        for hwnd in self._family(FIXED_TOPMOST_WINDOWS).present():
            set_always_on_top(hwnd, True)
        self._restack_core(core_shows=core_shows)

    def restack_core(self, *, core_shows: bool, paused: bool = False) -> threading.Event:
        return self.in_turn("restack_core",
                            lambda: self._restack_core(core_shows=core_shows, paused=paused))

    def _restack_core(self, *, core_shows: bool, paused: bool = False) -> None:
        hwnd = self.hwnd(ORIGENERATOR_WINDOW)
        if not (hwnd and core_shows):
            return
        if paused:
            raise_above_every_window_not_on_top(hwnd)
            return
        set_always_on_top(hwnd, True)

    def seat_core(self, *, core_shows: bool) -> threading.Event:
        return self.in_turn("seat_core", lambda: self._seat_core(core_shows=core_shows))

    def _seat_core(self, *, core_shows: bool) -> None:
        hwnd = self.hwnd(ORIGENERATOR_WINDOW)
        if not (hwnd and core_shows):
            return
        windows = self._the_windows()
        self._restore(hwnd)
        ours = [other for other in self._family(visible_windows(core_shows=False)).present()
                if windows.is_shown(other) and not windows.is_minimized(other)]
        if ours:
            windows.stack_under(hwnd, windows.top_to_bottom(ours)[0])

    def converge_origenerator_window(self, *, core_shows: bool) -> None:
        if self.moving() or not self._converging(core_shows=core_shows):
            return
        self.in_turn("converge_origenerator_window",
                     lambda: self._converge(core_shows=core_shows))

    def _converge(self, *, core_shows: bool) -> None:
        for step in self._converging(core_shows=core_shows):
            step()

    def _converging(self, *, core_shows: bool) -> list[Callable[[], None]]:
        if not self.pids.origenerator:
            return []
        hwnd = self.hwnd(ORIGENERATOR_WINDOW)
        if not hwnd:
            return []
        minimized = is_window_minimized(hwnd)
        if not core_shows:
            return [] if minimized else [partial(self._minimize_for_the_mode, hwnd)]
        steps: list[Callable[[], None]] = []
        if minimized:
            steps.append(partial(self._restore, hwnd))
        if minimized or not is_window_topmost(hwnd):
            steps.append(partial(self._restack_core, core_shows=True))
        return steps

    def topmost_report(self) -> str:
        parts = []
        for window_name in MANAGED_WINDOWS:
            hwnd = self.hwnd(window_name)
            state = is_window_topmost(hwnd) if hwnd else "n/a"
            parts.append(f"{window_name}={hwnd}:{state}")
        return "  ".join(parts)
