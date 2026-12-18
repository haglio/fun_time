from __future__ import annotations

from PySide6.QtCore import QRect
from shared_ui.message_window import MessageWindow

from fun_time.dashboard_layout import Rect
from fun_time.event_log import EventRecord
from fun_time.shown_message import ShownMessage


class MessageOverlay(MessageWindow):
    def flash(self, record: EventRecord, target: Rect, *, window: int | None = None) -> None:
        shown = ShownMessage.of(record)
        self.stay_above(window)
        say = self.stay_over if record.stays else self.flash_over
        say(QRect(target.x, target.y, target.width, target.height), shown.text, kind=shown.kind,
            mark=shown.mark)
