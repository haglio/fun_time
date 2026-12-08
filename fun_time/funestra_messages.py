from __future__ import annotations

import logging
from pathlib import Path

from funestra.messages import MessageReader, read_message
from funestra.modes import MessageLevel

from .bridge_records import BridgeConfig
from .command_value import FUNESTRA_SOURCES
from .event_log import (
    FAVORITE,
    MESSAGE,
    flash_message,
)
from .funestra_news import FunestraNews

logger = logging.getLogger(__name__)

_LEVELS = {MessageLevel.WARNING: logging.WARNING, MessageLevel.HIGHLIGHT: FAVORITE,
           MessageLevel.ERROR: logging.ERROR}


def notice_channels(config: BridgeConfig) -> dict[Path, str]:
    return {path: FUNESTRA_SOURCES[funestra]
            for funestra, channel in config.funestras.items() for path in channel.notice_files}


class FunestraMessages:
    def __init__(self, config: BridgeConfig) -> None:
        self._notices = [(path, MessageReader(path), source)
                         for path, source in notice_channels(config).items()]
        self._read_while_replaced: set[Path] = set()

    def flash_new(self, news: FunestraNews | None) -> None:
        if news is None:
            return
        for path, reader, source in self._notices:
            if not (news.notice_rang(path) or path in self._read_while_replaced):
                continue
            if not read_message(path).seq and path.exists():
                self._read_while_replaced.add(path)
                continue
            self._read_while_replaced.discard(path)
            said = reader.take_new()
            if said is not None:
                flash_message(logger, said.message, source=source,
                              level=_LEVELS.get(said.level, MESSAGE), mark=said.mark,
                              stays=said.stays)
