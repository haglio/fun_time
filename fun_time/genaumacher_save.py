from __future__ import annotations

import logging

from funestra.genaumacher_save import LOGGED_ALREADY_WITH_NOTHING_TO_FLASH, save_a_stroke

from .bridge_records import BridgeConfig
from .event_log import SOURCE_MAIN, flash_message
from .funestra_status import read_main_funestra_status

logger = logging.getLogger(__name__)


def save_clip_session(config: BridgeConfig) -> str:
    status = read_main_funestra_status(config.main_funestra.status_file)
    return save_a_stroke(status.video, status.position_ms, status.snippet_bounds)


def save_and_say(config: BridgeConfig) -> None:
    message = save_clip_session(config)
    if message != LOGGED_ALREADY_WITH_NOTHING_TO_FLASH:
        flash_message(logger, message, source=SOURCE_MAIN)
