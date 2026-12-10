from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from app_support.file_channel import read_key_values
from funestra.genau_status import GenauStatus, genau_status_from
from funestra.modes import read_mode
from funestra.status import FunestraStatus, parse_status

from main_funestra.nav_map import KinoNavMap
from main_funestra.snippet_controller import SnippetState

from .status_values import read_status_values


@dataclass(frozen=True)
class ScriptedStatus(FunestraStatus):
    has_funscript: bool = False
    funscript_resting: bool = False
    funscripts_on: bool = True
    handoff_touch_ms: int | None = None

    @property
    def funscript_driving(self) -> bool:
        return self.has_funscript and self.funscripts_on and not self.funscript_resting


def scripted_fields(values: dict[str, str]) -> dict:
    return {
        "has_funscript": _status_bool(values, "has_funscript"),
        "funscript_resting": _status_bool(values, "funscript_resting"),
        "funscripts_on": _status_bool(values, "funscripts_on", on_at_rest=True),
        "handoff_touch_ms": _status_touch(values),
    }


MAIN_FUNESTRA_OPENS_LOCKED = True


@dataclass(frozen=True)
class MainFunestraStatus(ScriptedStatus):
    locked: bool = MAIN_FUNESTRA_OPENS_LOCKED
    snippet_state: SnippetState = SnippetState.NORMAL
    snippet_in_ms: int = 0
    snippet_out_ms: int = 0
    compilation: str = ""
    other_versions: int = 0
    portrait: bool | None = None
    nav_map: KinoNavMap = field(default_factory=KinoNavMap)
    loop: str = ""
    coming: str = ""

    @property
    def snippet_bounds(self) -> tuple[int, int] | None:
        if self.snippet_state is not SnippetState.REPEATING or self._its_range_would_hold_mpv_on_one_frame:
            return None
        return (self.snippet_in_ms, self.snippet_out_ms)

    @property
    def _its_range_would_hold_mpv_on_one_frame(self) -> bool:
        return self.snippet_out_ms <= self.snippet_in_ms


__all__ = ["read_key_values"]

_A_MAIN_FUNESTRA_WITH_NOTHING_TO_SAY = FunestraStatus(locked=MAIN_FUNESTRA_OPENS_LOCKED)


def read_main_funestra_status(path: Path, *, fallback: MainFunestraStatus | None = None) -> MainFunestraStatus:
    try:
        return _main_funestra_status_from(read_status_values(path))
    except (OSError, ValueError):
        return fallback or MainFunestraStatus()


def _main_funestra_status_from(values: dict) -> MainFunestraStatus:
    return MainFunestraStatus(
        **asdict(parse_status(values, default=_A_MAIN_FUNESTRA_WITH_NOTHING_TO_SAY)),
        snippet_state=read_mode(SnippetState, values.get("snippet_state", "").strip(), SnippetState.NORMAL),
        **scripted_fields(values),
        snippet_in_ms=int(values.get("snippet_in_ms", "0").strip() or 0),
        snippet_out_ms=int(values.get("snippet_out_ms", "0").strip() or 0),
        compilation=values.get("compilation", "").strip(),
        other_versions=_status_count(values, "other_versions"),
        portrait=_status_flag_or_none(values, "portrait"),
        nav_map=kinos_nav_map_from(values.get("nav_map", "")),
        loop=values.get("loop", "").strip(),
        coming=values.get("coming", "").strip(),
    )


def published_main_funestra_status(path: Path) -> MainFunestraStatus | None:
    try:
        values = read_status_values(path)
        return _main_funestra_status_from(values) if "speed" in values else None
    except (OSError, ValueError):
        return None


def _status_flag_or_none(values: dict, key: str) -> bool | None:
    return {"1": True, "0": False}.get(values.get(key, "").strip())


def kinos_nav_map_from(text: str) -> KinoNavMap:
    try:
        raw = json.loads(text)
    except ValueError:
        return KinoNavMap()
    if not isinstance(raw, dict):
        return KinoNavMap()
    return KinoNavMap(row=tuple(Path(video) for video in raw.get("row") or ()),
                      at=int(raw.get("at") or 0),
                      column=tuple(Path(video) for video in raw.get("column") or ()),
                      compilation=str(raw.get("compilation") or ""),
                      full=Path(raw["full"]) if raw.get("full") else None)


def _status_count(values: dict, key: str) -> int:
    raw = values.get(key, "").strip()
    return int(raw) if raw.isdigit() else 0


def _status_touch(values: dict) -> int | None:
    raw = values.get("handoff_touch_ms", "").strip()
    return int(raw) if raw.isdigit() else None


def _status_bool(values: dict[str, str], key: str, *, on_at_rest: bool = False) -> bool:
    return values.get(key, "1" if on_at_rest else "0").strip() not in ("0", "false", "")


def read_genau_status(path: Path) -> GenauStatus:
    try:
        return genau_status_from(read_status_values(path))
    except (OSError, ValueError):
        return GenauStatus()


def published_genau_status(path: Path) -> GenauStatus | None:
    try:
        values = read_status_values(path)
        return genau_status_from(values) if "locked" in values else None
    except (OSError, ValueError):
        return None


CORE_READY = "core_ready"
START_FAILED = "start_failed"


@dataclass(frozen=True)
class OrigeneratorSays:
    has_published: bool = False
    core_waits: bool = False
    start_failed: str = ""


def origenerator_says(path: Path) -> OrigeneratorSays:
    try:
        values = read_status_values(path)
    except (OSError, ValueError):
        return OrigeneratorSays()
    return OrigeneratorSays(has_published=True,
                            core_waits=values.get(CORE_READY, "").strip() == "0",
                            start_failed=values.get(START_FAILED, "").strip())
