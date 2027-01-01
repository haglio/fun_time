from __future__ import annotations

import logging
from pathlib import Path

from funestra import whose_turn
from funestra.messages import MessageWriter
from funestra.modes import MessageLevel


class _SaysItOnTheDashboard(logging.Handler):
    def __init__(self, messages: MessageWriter) -> None:
        super().__init__(logging.WARNING)
        self._messages = messages

    def emit(self, record: logging.LogRecord) -> None:
        self._messages.say(record.getMessage(), level=MessageLevel.WARNING)


def say_whose_turn_warnings_on_the_dashboard(notice: Path | None) -> None:
    logger = logging.getLogger(whose_turn.__name__)
    for earlier in [h for h in logger.handlers if isinstance(h, _SaysItOnTheDashboard)]:
        logger.removeHandler(earlier)
    logger.addHandler(_SaysItOnTheDashboard(MessageWriter(notice)))
