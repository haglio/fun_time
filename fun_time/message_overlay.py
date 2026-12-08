from __future__ import annotations

from PySide6.QtCore import QRect, QTimer
from shared_ui.message_window import MessageWindow

from fun_time.dashboard_layout import Rect
from fun_time.event_log import EventRecord
from fun_time.shown_message import ShownMessage


class MessageOverlay(MessageWindow):
    def __init__(self, **stacking) -> None:
        super().__init__(**stacking)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._once_read)
        self._staying: tuple[EventRecord, Rect, int | None] | None = None

    def flash(self, record: EventRecord, target: Rect, *, window: int | None = None) -> None:
        if record.stays:
            self._stay_up(record, target, window)
            return
        self._show(record, target, window)
        self._hide_timer.start(ShownMessage.of(record).time_to_read_ms)

    def _stay_up(self, record: EventRecord, target: Rect, window: int | None) -> None:
        if not record.message:
            self._staying = None
            if not self._hide_timer.isActive():
                self.hide()
            return
        self._hide_timer.stop()
        self._staying = (record, target, window)
        self._show(record, target, window)

    def _once_read(self) -> None:
        if self._staying is None:
            self.hide()
        else:
            self._show(*self._staying)

    def _show(self, record: EventRecord, target: Rect, window: int | None) -> None:
        shown = ShownMessage.of(record)
        self.stay_above(window)
        self.say_over(QRect(target.x, target.y, target.width, target.height), shown.text,
                      kind=shown.kind, mark=shown.mark)

    def shutdown(self) -> None:
        self._hide_timer.stop()
        super().shutdown()
