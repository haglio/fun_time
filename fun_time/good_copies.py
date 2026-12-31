from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from app_support.file_channel import retried_while_held
from funestra.play_points import play_points_filename
from funestra.watch_stats import watch_stats_path

from main_funestra.state_names import PLAY_POINTS

from .fun_time_funestras import FunTimeFunestra
from .polled_files import replace_despite_readers
from .shared_state import are_whole_settings, shared_state_path

logger = logging.getLogger(__name__)


def the_time_here() -> datetime:
    return datetime.now(UTC).astimezone()


def is_a_whole_table(text: str) -> bool:
    try:
        return isinstance(json.loads(text), dict)
    except ValueError:
        return False


@dataclass(frozen=True)
class KeptFile:
    path: Path
    is_whole: Callable[[str], bool]

    @property
    def last_good(self) -> Path:
        return self.path.with_name(f"{self.path.stem}.last_good{self.path.suffix}")

    def set_aside_as(self, now: datetime) -> Path:
        return self.path.with_name(
            f"{self.path.stem}.damaged_{now:%Y-%m-%d_%H%M%S}{self.path.suffix}")

    def whole_at(self, path: Path) -> bytes | None:
        content = retried_while_held(path.read_bytes)
        try:
            return content if self.is_whole(content.decode("utf-8").replace("\r\n", "\n")) else None
        except UnicodeDecodeError:
            return None


def what_a_crash_must_not_cost(state_dir: Path) -> tuple[KeptFile, ...]:
    return (
        KeptFile(shared_state_path(state_dir), are_whole_settings),
        KeptFile(watch_stats_path(state_dir), is_a_whole_table),
        *(KeptFile(state_dir / name, is_a_whole_table) for name in (
            PLAY_POINTS, *(play_points_filename(satellite.label)
                           for satellite in FunTimeFunestra.SATELLITES))),
    )


def start_on_whole_files(files: tuple[KeptFile, ...], *,
                         now: Callable[[], datetime] = the_time_here) -> None:
    for kept in files:
        try:
            _start_on_a_whole(kept, now)
        except FileNotFoundError:
            continue
        except OSError:
            logger.warning("Could not check %s for damage", kept.path, exc_info=True)


def _start_on_a_whole(kept: KeptFile, now: Callable[[], datetime]) -> None:
    whole = kept.whole_at(kept.path)
    if whole is not None:
        replace_despite_readers(kept.last_good, whole, outlasts_a_crash=True)
        return
    aside = kept.set_aside_as(now())
    retried_while_held(lambda: os.replace(kept.path, aside))
    logger.warning("%s was damaged, so it was set aside as %s", kept.path, aside.name)
    _bring_back_the_last_good(kept)


def _bring_back_the_last_good(kept: KeptFile) -> None:
    whole = kept.whole_at(kept.last_good) if kept.last_good.exists() else None
    if whole is None:
        logger.warning("No good copy of %s was kept, so it starts empty", kept.path.name)
        return
    replace_despite_readers(kept.path, whole, outlasts_a_crash=True)
    logger.warning("%s starts from the copy kept when Fun Time last started", kept.path.name)
