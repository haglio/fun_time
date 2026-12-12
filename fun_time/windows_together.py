from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from app_support.window_family import KEEP_OUT_OF_ALT_TAB_EVERY_S

if TYPE_CHECKING:
    from .command_answering import CommandAnswering


class ForegroundPicks(Protocol):
    def start(self) -> None: ...

    def take_all(self) -> list[int]: ...

    def stop(self) -> None: ...


class WindowsTogether:
    def __init__(self, picks: ForegroundPicks | None) -> None:
        self._picks = picks
        self._next_keep = 0.0
        self._risen = 0

    def start(self) -> None:
        if self._picks is not None:
            self._picks.start()

    def stop(self) -> None:
        if self._picks is not None:
            self._picks.stop()

    def tick(self, now: float, answering: CommandAnswering) -> None:
        if self._picks is None:
            return
        windows = answering.window_work.windows
        core_shows = answering.state.origenerator_core_ready
        if now >= self._next_keep:
            self._next_keep = now + KEEP_OUT_OF_ALT_TAB_EVERY_S
            windows.keep_out_of_alt_tab()
        picked = self._picks.take_all()
        for foreground in picked:
            windows.bring_forward_with(foreground, core_shows=core_shows)
        if picked or windows.moving():
            return
        risen = windows.risen_without_the_rest(core_shows=core_shows)
        if risen and risen != self._risen:
            windows.bring_forward_with(risen, core_shows=core_shows)
        self._risen = risen
