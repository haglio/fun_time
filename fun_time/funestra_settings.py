from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path

from app_support.state_files import GENAU_DRIVE, GENAU_STATUS
from funestra.modes import MainMode, read_mode
from funestra.osr2_visualizer import DriveHud, read_drive
from funestra.status import FunestraStatus

from .fun_time_funestras import FunTimeFunestra
from .funestra_status import (
    GenauStatus,
    MainFunestraStatus,
    published_genau_status,
    published_main_funestra_status,
)
from .satellite_control import published_satellite_status
from .shared_state import BridgeState

HEADSET_LAYOUT_FILENAME = "vr_layout.json"


def headset_layout_at(path: Path) -> str | None:
    try:
        reported = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return json.dumps(reported, separators=(",", ":")) if isinstance(reported, dict) else None


@dataclass(frozen=True)
class FunestraReports:
    main: MainFunestraStatus | None = None
    satellites: Mapping[FunTimeFunestra, FunestraStatus | None] = field(default_factory=dict)
    genau_drive: DriveHud | None = None
    genau: GenauStatus | None = None
    headset_layout: str | None = None


def reports_published_in(state_dir: Path, *, main_status_file: Path,
                         satellite_status_files: Mapping[FunTimeFunestra, Path]) -> FunestraReports:
    return FunestraReports(
        main=published_main_funestra_status(Path(main_status_file)),
        satellites={funestra: published_satellite_status(Path(status_file))
                    for funestra, status_file in satellite_status_files.items()},
        genau_drive=read_drive(Path(state_dir) / GENAU_DRIVE),
        genau=published_genau_status(Path(state_dir) / GENAU_STATUS),
        headset_layout=headset_layout_at(Path(state_dir) / HEADSET_LAYOUT_FILENAME))


def _shown_by(shown_by: str, state: BridgeState) -> BridgeState:
    if shown_by == state.main_shown_by:
        return state
    told_before = bool(state.main_shown_by)
    mode = read_mode(MainMode, shown_by, state.main_mode) if told_before else state.main_mode
    return replace(state, main_shown_by=shown_by, main_mode=mode)


def with_what_the_funestras_report(state: BridgeState, reports: FunestraReports) -> BridgeState:
    if reports.main is not None:
        main = reports.main
        state = _shown_by(main.shown_by, state)
        state = replace(state, main_speed=main.speed, main_locked=main.locked,
                        main_snippet_video=main.video if main.snippet_bounds else "",
                        main_snippet_bounds_ms=" ".join(map(str, main.snippet_bounds or ())))
    for funestra, status in reports.satellites.items():
        if status is None:
            continue
        if status.volume is not None and status.muted is not None:
            state = state.with_satellite(funestra, volume=status.volume, muted=status.muted)
    state = state.with_robot_hand(state.robot_hand.having_heard(reports.genau_drive, reports.genau))
    if reports.genau_drive is not None:
        state = replace(state, genau_flick_seconds=reports.genau_drive.advance_interval)
    if reports.genau is not None:
        state = replace(state, genau_locked=reports.genau.locked)
    if reports.headset_layout is not None:
        state = replace(state, headset_layout=reports.headset_layout)
    return state
