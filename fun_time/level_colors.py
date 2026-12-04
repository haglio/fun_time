from __future__ import annotations

from shared_ui.message_shape import MESSAGE_INK
from shared_ui.palette import TEXT_MUTED, Rgb

from fun_time.event_log import MESSAGE, message_kind


def level_rgb(level: int) -> Rgb:
    if level < MESSAGE:
        return TEXT_MUTED
    return MESSAGE_INK[message_kind(level)]
