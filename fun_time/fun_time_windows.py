from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import partial

from app_support.win32 import Win32Windows, window_exists
from app_support.window_family import (
    WindowFamily,
    Windows,
    bring_forward_with,
    keep_out_of_alt_tab,
    let_back_into_alt_tab,
)

from . import preview_marker
from .calls_in_turn import AtOnce, CallsInTurn
from .rfb_modes import RfbMode
from .win32 import (
    activate_window,
    find_window_by_pid,
    find_window_by_title,
    find_window_for_process,
    is_window_minimized,
    is_window_topmost,
    iter_zorder,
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
    RFB_MODE_WINDOWS,
    is_origenerators_caption,
    name_in_the_record,
    visible_windows,
    what_the_record_calls,
    window_is_topmost,
)
from .windows_bridge_startup import (
    SATELLITE_LANDSCAPE_TITLE,
    SATELLITE_PORTRAIT_TITLE,
)

logger = logging.getLogger(__name__)


MAIN_BLANK_SETTLE_S = 0.25


def find_origenerators_window(pid: int) -> int:
    return find_window_for_process(pid, is_origenerators_caption, include_hidden=True)


def _by_pid_else_by_its_whole_caption(pid: int, caption: str) -> int:
    return find_window_by_pid(pid) or find_window_by_title(caption, exact=True)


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


def windows_in_order() -> list[int]:
    return [window.hwnd for window in iter_zorder()]


class FunTimeWindows:
    def __init__(
        self,
        *,
        pids: ChildPids,
        rfb_hwnd: int = 0,
        hwnds_seen_while_visible: dict[str, int] | None = None,
        clock: Callable[[], float] = time.monotonic,
        calls: CallsInTurn | AtOnce | None = None,
        windows: Windows | None = None,
        stack: Callable[[], list[int]] | None = None,
    ) -> None:
        self.pids = pids
        self.rfb_hwnd = rfb_hwnd
        self._hwnds_kept_for_when_hidden: dict[str, int] = dict(hwnds_seen_while_visible or {})
        self.clock = clock
        self._calls = calls or CallsInTurn(lambda _key: WINDOW_WORK_THREAD)
        self._pending_hides: dict[str, float] = {}
        self._parked_hwnds: list[int] = []
        self._minimized_hwnds: list[int] = []
        self._windows = windows
        self._stack = stack
        self._minimized_for_the_mode: set[int] = set()
        self._last_used_elsewhere = 0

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
        elif window_name == "rfb":
            hwnd = self.rfb_hwnd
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
                preview_marker.app_title(preview_marker.shown_as()), exact=True)
            if hwnd:
                logger.info(
                    "Dashboard found by title (hwnd=%d) but NOT by pid %d",
                    hwnd, self.pids.dashboard,
                )
        return hwnd

    def _the_windows(self) -> Windows:
        if self._windows is None:
            self._windows = Win32Windows()
        return self._windows

    def _family(self, window_names: Iterable[str]) -> WindowFamily:
        window_names = tuple(window_names)
        return WindowFamily(
            everyone=lambda: [self.hwnd(window_name) for window_name in window_names],
            entry=lambda: self.hwnd("dashboard"),
            may_bring_back=lambda hwnd: hwnd not in self._minimized_for_the_mode)

    def keep_out_of_alt_tab(self) -> threading.Event:
        return self.in_turn("keep_out_of_alt_tab", lambda: keep_out_of_alt_tab(
            self._family(MANAGED_WINDOWS), self._the_windows()))

    def let_back_into_alt_tab(self) -> threading.Event:
        return self.in_turn("let_back_into_alt_tab", lambda: let_back_into_alt_tab(
            self._family(MANAGED_WINDOWS), self._the_windows()))

    def bring_forward_with(self, foreground: int, rfb_mode: RfbMode) -> threading.Event | None:
        names = visible_windows(rfb_mode)
        family = self._family(names)
        picked = self._the_windows().root_of(foreground)
        if picked not in family.present():
            logger.info("Another program's window came to the front: window %d; the Dashboard is "
                        "window %d", picked, self.hwnd("dashboard"))
            return None
        picked_name = next(name for name in names if self.hwnd(name) == picked)

        def bring_them() -> None:
            what_became = bring_forward_with(family, self._the_windows(), foreground) or []
            self._log_what_sits_among(family.present(), picked_name)
            named = {self.hwnd(name): what_the_record_calls(name) for name in names}
            logger.info("Of the rest, %s", "; ".join(
                f"{named.get(hwnd, f'window {hwnd}')} was {what}" for hwnd, what in what_became))

        return self.in_turn("bring_forward_with", bring_them)

    def the_dashboard_came_to_the_front(self, rfb_mode: RfbMode) -> threading.Event | None:
        dashboard = self.hwnd("dashboard")
        others, _ = self._others_among(self._family(visible_windows(rfb_mode)).present())
        if not others:
            logger.info("The Dashboard came to the front with no other program's window among "
                        "Fun Time's, so nothing else moves")
            return None
        return self.bring_forward_with(dashboard, rfb_mode)

    def raised_above(self, in_front: int, rfb_mode: RfbMode) -> int:
        windows = self._the_windows()
        in_front = windows.root_of(in_front) if in_front else 0
        ours = [hwnd for hwnd in self._family(visible_windows(rfb_mode)).present()
                if windows.is_shown(hwnd) and not windows.is_minimized(hwnd)
                and not windows.is_on_top(hwnd)]
        if in_front and in_front not in ours and not windows.is_on_top(in_front):
            self._last_used_elsewhere = in_front
        used = self._last_used_elsewhere
        if not used or not ours or in_front in ours:
            return 0
        highest = windows.top_to_bottom([used, *ours])[0]
        return highest if highest != used else 0

    def _others_among(self, fun_times: list[int]) -> tuple[int, int]:
        stack = [hwnd for hwnd in (self._stack or windows_in_order)() if hwnd]
        places = [stack.index(hwnd) for hwnd in fun_times if hwnd in stack]
        between = stack[min(places):max(places) + 1] if places else []
        return sum(1 for hwnd in between if hwnd not in fun_times), len(places)

    def _log_what_sits_among(self, fun_times: list[int], picked_name: str) -> None:
        logger.info("You picked %s, and %d other program's window still sits among Fun Time's %d "
                    "windows", what_the_record_calls(picked_name), *self._others_among(fun_times))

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
        if self.rfb_hwnd and window == self.rfb_hwnd:
            return True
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
        for window_name in MANAGED_WINDOWS:
            hwnd = self.hwnd(window_name)
            if hwnd:
                set_always_on_top(hwnd, False)

    def restore_all_topmost(self, rfb_mode: RfbMode) -> threading.Event:
        return self.in_turn("restore_all_topmost", lambda: self._restore_all_topmost(rfb_mode))

    def _restore_all_topmost(self, rfb_mode: RfbMode) -> None:
        for window_name in FIXED_TOPMOST_WINDOWS:
            hwnd = self.hwnd(window_name)
            if hwnd:
                set_always_on_top(hwnd, True)
        self._restack_rfb_mode(rfb_mode)

    def restack_rfb_mode(self, rfb_mode: RfbMode, *, paused: bool = False) -> threading.Event:
        return self.in_turn("restack_rfb_mode",
                            lambda: self._restack_rfb_mode(rfb_mode, paused=paused))

    def _restack_rfb_mode(self, rfb_mode: RfbMode, *, paused: bool = False) -> None:
        if paused:
            holder = self.hwnd(ORIGENERATOR_WINDOW if rfb_mode is RfbMode.ORIGENERATOR else "rfb")
            if holder:
                raise_above_every_window_not_on_top(holder)
            return
        browser = self.hwnd("rfb")
        if browser:
            set_always_on_top(browser, window_is_topmost("rfb", rfb_mode))
        if not window_is_topmost(ORIGENERATOR_WINDOW, rfb_mode):
            return
        hwnd = self.hwnd(ORIGENERATOR_WINDOW)
        if hwnd:
            set_always_on_top(hwnd, True)

    def converge_origenerator_window(self, rfb_mode: RfbMode) -> None:
        if self.moving() or not self._converging(rfb_mode):
            return
        self.in_turn("converge_origenerator_window", lambda: self._converge(rfb_mode))

    def _converge(self, rfb_mode: RfbMode) -> None:
        for step in self._converging(rfb_mode):
            step()

    def _converging(self, rfb_mode: RfbMode) -> list[Callable[[], None]]:
        if not self.pids.origenerator:
            return []
        hwnd = self.hwnd(ORIGENERATOR_WINDOW)
        if not hwnd:
            return []
        minimized = is_window_minimized(hwnd)
        if rfb_mode is not RfbMode.ORIGENERATOR:
            return [] if minimized else [partial(self._minimize_for_the_mode, hwnd)]
        steps: list[Callable[[], None]] = []
        if minimized:
            steps.append(partial(self._restore, hwnd))
        if minimized or self._an_rfb_mode_window_out_of_its_band(rfb_mode):
            steps.append(partial(self._restack_rfb_mode, rfb_mode))
        return steps

    def _an_rfb_mode_window_out_of_its_band(self, rfb_mode: RfbMode) -> bool:
        return any(is_window_topmost(hwnd) != window_is_topmost(window_name, rfb_mode)
                   for window_name in RFB_MODE_WINDOWS if (hwnd := self.hwnd(window_name)))

    def topmost_report(self) -> str:
        parts = []
        for window_name in MANAGED_WINDOWS:
            hwnd = self.hwnd(window_name)
            state = is_window_topmost(hwnd) if hwnd else "n/a"
            parts.append(f"{window_name}={hwnd}:{state}")
        return "  ".join(parts)
