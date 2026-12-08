from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from types import MappingProxyType

from .bridge_records import Op, WindowOp
from .core_placeholder import NO_PLACEHOLDER, CorePlaceholder
from .dispatch_loop_setup import SessionStart
from .session_environment import ORDINARY_SESSION, SessionEnvironment
from .shared_state import BridgeState
from .window_names import visible_windows

logger = logging.getLogger(__name__)


class WindowWork:
    def __init__(self, start: SessionStart, env: SessionEnvironment = ORDINARY_SESSION) -> None:
        self.windows = start.windows
        self.env = env
        self._placeholder = NO_PLACEHOLDER
        self.core_holds_its_place = False

    def run(self, op: WindowOp, state: BridgeState) -> None:
        WINDOW_OPS[op.op](self, op, state)

    def minimize_all(self, state: BridgeState) -> None:
        self.windows.minimize_all(visible_windows(core_shows=state.origenerator_core_ready))

    def converge_origenerator_window(self, state: BridgeState) -> None:
        the_pause_put_every_window_where_it_stands = state.omni_paused
        if the_pause_put_every_window_where_it_stands:
            return
        self.windows.converge_origenerator_window(core_shows=state.origenerator_core_ready)

    def log_topmost_state(self, label: str, state: BridgeState) -> None:
        self.windows.in_turn("log_topmost_state", lambda: logger.info(
            "Topmost [%s] mode=%s: %s", label, state.main_mode, self.windows.topmost_report()))

    def the_placeholder_holds_cores_place(self, placeholder: CorePlaceholder) -> None:
        if self.core_holds_its_place:
            placeholder.take_it_down()
            return
        self._placeholder = placeholder
        self.windows.cover_cores_place(placeholder.hwnd)

    def core_has_its_place(self) -> None:
        self.core_holds_its_place = True
        placeholder, self._placeholder = self._placeholder, NO_PLACEHOLDER
        self.windows.uncover_cores_place()
        self.windows.in_turn("take_the_placeholder_down", placeholder.take_it_down)

    def close(self) -> None:
        self._placeholder.take_it_down()


def _show(work: WindowWork, op: WindowOp, _state: BridgeState) -> None:
    work.windows.show(op.key)


def _hide(work: WindowWork, op: WindowOp, _state: BridgeState) -> None:
    work.windows.hide_after_settle(op.key)


def _park(work: WindowWork, op: WindowOp, _state: BridgeState) -> None:
    work.windows.park(op.key)


def _restore_parked(work: WindowWork, _op: WindowOp, _state: BridgeState) -> None:
    work.windows.restore_parked()


def _activate(work: WindowWork, op: WindowOp, _state: BridgeState) -> None:
    if not work.env.integration:
        work.windows.activate(op.key)


def _restack_core(work: WindowWork, _op: WindowOp, state: BridgeState) -> None:
    work.windows.restack_core(core_shows=state.origenerator_core_ready, paused=state.omni_paused)


def _seat_core(work: WindowWork, _op: WindowOp, state: BridgeState) -> None:
    work.windows.seat_core(core_shows=state.origenerator_core_ready)


def _disable_all_topmost(work: WindowWork, _op: WindowOp, _state: BridgeState) -> None:
    work.windows.remove_all_topmost()


def _restore_all_topmost(work: WindowWork, _op: WindowOp, state: BridgeState) -> None:
    work.windows.restore_all_topmost(core_shows=state.origenerator_core_ready)


WINDOW_OPS: Mapping[str, Callable[[WindowWork, WindowOp, BridgeState], None]] = MappingProxyType({
    Op.SHOW_WINDOW: _show,
    Op.HIDE_WINDOW: _hide,
    Op.ACTIVATE_WINDOW: _activate,
    Op.MINIMIZE_WINDOW: _park,
    Op.RESTORE_PARKED: _restore_parked,
    Op.RESTACK_CORE: _restack_core,
    Op.SEAT_CORE: _seat_core,
    Op.DISABLE_ALL_TOPMOST: _disable_all_topmost,
    Op.RESTORE_ALL_TOPMOST: _restore_all_topmost,
})
