from __future__ import annotations

import json
import logging
import math
from collections.abc import Mapping
from dataclasses import dataclass, field, fields, replace
from pathlib import Path

from app_support.file_channel import publish_whole

from fun_time.funestra_settings import HEADSET_LAYOUT_FILENAME
from fun_time.shared_state import read_shared_state, shared_state_path

from .scene import Placement, turn_deg, widened

logger = logging.getLogger(__name__)

_FIELDS = tuple(part.name for part in fields(Placement))
_TILT_FIELD = "tilt_deg"

MAIN = "main"
PORTRAIT = "portrait"
LANDSCAPE = "landscape"
MAIN_HUD = "panel"
DASH = "dash"
REFERENCE = "reference"
MESSAGE_SCREEN = "banner"
GALLERY = "gallery"
LAYOUT_FILENAME = HEADSET_LAYOUT_FILENAME

FUNESTRAS = (MAIN, LANDSCAPE, PORTRAIT)
USUAL_ASPECT = {MAIN: 16 / 9, LANDSCAPE: 16 / 9, PORTRAIT: 9 / 16}


_SHORT_OF_THE_VIEWERS_BACK_DEG = 150.0
_SHORT_OF_THE_ZENITH_DEG = 75.0
_SMALLEST_STILL_GRABBED_DEG = 10.0
_WIDEST_WITH_CORNERS_STILL_IN_REACH_DEG = 120.0

AZIMUTH_LIMIT_DEG = _SHORT_OF_THE_VIEWERS_BACK_DEG
ELEVATION_LIMIT_DEG = _SHORT_OF_THE_ZENITH_DEG
MIN_WIDTH_DEG = _SMALLEST_STILL_GRABBED_DEG
MAX_WIDTH_DEG = _WIDEST_WITH_CORNERS_STILL_IN_REACH_DEG
TILT_LIMIT_DEG = 90.0


@dataclass(frozen=True)
class Layout:
    placements: dict[str, Placement] = field(default_factory=dict)
    tilt_deg: float = 0.0


def clamp_width(width_deg: float) -> float:
    return max(MIN_WIDTH_DEG, min(MAX_WIDTH_DEG, width_deg))


def clamp_elevation(elevation_deg: float) -> float:
    return max(-ELEVATION_LIMIT_DEG, min(ELEVATION_LIMIT_DEG, elevation_deg))


def clamp_tilt(tilt_deg: float) -> float:
    return max(-TILT_LIMIT_DEG, min(TILT_LIMIT_DEG, tilt_deg))


def clamp_placement(placement: Placement) -> Placement:
    return Placement(
        azimuth_deg=max(-AZIMUTH_LIMIT_DEG, min(AZIMUTH_LIMIT_DEG, placement.azimuth_deg)),
        elevation_deg=clamp_elevation(placement.elevation_deg),
        width_deg=clamp_width(placement.width_deg),
    )


def widening(name: str, aspect: float) -> float:
    return math.sqrt(aspect / USUAL_ASPECT[name])


def shown_at(name: str, placement: Placement, aspect: float) -> Placement:
    return widened(placement, widening(name, aspect))


def grown(placement: Placement, factor: float) -> Placement:
    return replace(placement, width_deg=clamp_width(placement.width_deg * factor))


def _held_to_the_edge(factor: float, center_deg: float, offset_deg: float,
                      limit_deg: float) -> float:
    if not offset_deg:
        return factor
    edge = limit_deg if offset_deg > 0 else -limit_deg
    return min(factor, (edge - center_deg) / offset_deg)


def _held_within_the_scene(factor: float, placements: Mapping[str, Placement],
                           about: Placement) -> float:
    if factor < 1.0:
        return max([factor, *(MIN_WIDTH_DEG / placement.width_deg
                              for placement in placements.values())])
    for placement in placements.values():
        factor = _held_to_the_edge(
            factor, about.azimuth_deg, turn_deg(about.azimuth_deg, placement.azimuth_deg),
            AZIMUTH_LIMIT_DEG)
        factor = _held_to_the_edge(
            factor, about.elevation_deg, placement.elevation_deg - about.elevation_deg,
            ELEVATION_LIMIT_DEG)
        factor = min(factor, MAX_WIDTH_DEG / placement.width_deg)
    return factor


def nearer(placements: Mapping[str, Placement], factor: float, *,
           about: Placement) -> dict[str, Placement]:
    factor = _held_within_the_scene(factor, placements, about)
    return {
        name: Placement(
            azimuth_deg=about.azimuth_deg + factor * turn_deg(
                about.azimuth_deg, placement.azimuth_deg),
            elevation_deg=about.elevation_deg + factor * (
                placement.elevation_deg - about.elevation_deg),
            width_deg=placement.width_deg * factor,
        )
        for name, placement in placements.items()
    }


def rearranged(placements: Mapping[str, Placement], *, grow: float,
               nearer_by: float) -> dict[str, Placement]:
    moved = dict(placements)
    if grow != 1.0:
        moved[MAIN] = grown(moved[MAIN], grow)
    if nearer_by != 1.0:
        moved = nearer(moved, nearer_by, about=moved[MAIN])
    return {name: placement for name, placement in moved.items()
            if placement != placements[name]}


_LAST_SESSIONS_MAIN = "primary"


def _remembered_tilt(written: object) -> float:
    try:
        return clamp_tilt(float(written))
    except (TypeError, ValueError):
        logger.warning("Ignoring a remembered tilt of %r", written)
        return 0.0


def _hand_edited_spot_clamped_within_the_scene(spot: dict) -> Placement:
    return clamp_placement(Placement(**{part: float(spot[part]) for part in _FIELDS}))


def layout_from_json(text: str) -> Layout:
    try:
        raw = json.loads(text)
    except ValueError:
        return Layout()
    if not isinstance(raw, dict):
        return Layout()
    spots = dict(raw)
    if _LAST_SESSIONS_MAIN in spots:
        spots.setdefault(MAIN, spots.pop(_LAST_SESSIONS_MAIN))
        spots.pop(_LAST_SESSIONS_MAIN, None)
    tilt_deg = _remembered_tilt(spots.pop(_TILT_FIELD, 0.0))
    remembered: dict[str, Placement] = {}
    for name, spot in spots.items():
        if not isinstance(spot, dict):
            continue
        try:
            remembered[name] = _hand_edited_spot_clamped_within_the_scene(spot)
        except (KeyError, TypeError, ValueError):
            logger.warning("Ignoring the remembered %s placement", name)
    return Layout(placements=remembered, tilt_deg=tilt_deg)


def remembered_layout(state_dir: Path) -> Layout:
    state = read_shared_state(shared_state_path(state_dir))
    return layout_from_json(state.headset_layout) if state is not None else Layout()


def write_layout(path: Path, layout: Layout) -> bool:
    payload: dict[str, object] = {
        name: {part: getattr(placement, part) for part in _FIELDS}
        for name, placement in layout.placements.items()
    }
    payload[_TILT_FIELD] = layout.tilt_deg
    try:
        publish_whole(Path(path), json.dumps(payload, indent=2) + "\n")
    except OSError:
        logger.warning("Could not remember the layout in %s", path, exc_info=True)
        return False
    return True
