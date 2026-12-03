from __future__ import annotations

import json
import logging
import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from app_support.vr_videos import VR_FILENAME_TOKENS, is_vr_video

from fun_time.media_metadata import load_metadata, metadata_path_for, recorded_for

from .frame_shape import FISHEYE_CIRCLE

logger = logging.getLogger(__name__)

FLAT = "flat"
EQUIRECT_180_SBS = "equirect_180_sbs"
FISHEYE_180_SBS = "fisheye_180_sbs"
FISHEYE_190_SBS = "fisheye_190_sbs"
MKX200_SBS = "mkx200_sbs"
FISHEYE_220_SBS = "fisheye_220_sbs"
FISHEYE_200_STEREOGRAPHIC_SBS = "fisheye_200_stereographic_sbs"
FISHEYE_200_EQUISOLID_SBS = "fisheye_200_equisolid_sbs"
RECTILINEAR_SBS = "rectilinear_sbs"
EQUIRECT_360 = "equirect_360"

PROJECTIONS: tuple[str, ...] = (
    FLAT,
    EQUIRECT_180_SBS,
    FISHEYE_180_SBS,
    FISHEYE_200_STEREOGRAPHIC_SBS,
    FISHEYE_200_EQUISOLID_SBS,
    RECTILINEAR_SBS,
    EQUIRECT_360,
)
NAMED_PROJECTIONS: tuple[str, ...] = (*PROJECTIONS, FISHEYE_190_SBS, MKX200_SBS, FISHEYE_220_SBS)

_HINT_PROJECTIONS: dict[str, str] = {
    "mkx200": MKX200_SBS,
    "fisheye": FISHEYE_190_SBS,
    "rf52": FISHEYE_190_SBS,
    "_360": EQUIRECT_360,
    "_180": EQUIRECT_180_SBS,
    "180_": EQUIRECT_180_SBS,
}
_FILENAME_HINTS: tuple[tuple[str, str], ...] = tuple(
    (token, _HINT_PROJECTIONS[token]) for token in VR_FILENAME_TOKENS
)

_SIDECAR_BLOCK = "vr"
_PROJECTION_FIELD = "projection"
_SHAPE_FIELD = "picture"
_FOV_FIELD = "fov"
_HEIGHT_FIELD = "height"


def _positive_number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) and value > 0 else None


def default_projection(video_path: str, vr_dirs: Sequence[Path | str]) -> str:
    name = Path(video_path).name.lower()
    for token, projection in _FILENAME_HINTS:
        if token in name:
            return projection
    if is_vr_video(video_path, vr_dirs):
        return EQUIRECT_180_SBS
    return FLAT


def _stepped(current: str, step: int) -> str:
    try:
        position = PROJECTIONS.index(current)
    except ValueError:
        return PROJECTIONS[0]
    return PROJECTIONS[(position + step) % len(PROJECTIONS)]


def next_projection(current: str) -> str:
    return _stepped(current, 1)


def previous_projection(current: str) -> str:
    return _stepped(current, -1)


@dataclass(frozen=True)
class KeptForAVideo:
    video_path: str
    vr_dirs: tuple[Path | str, ...]
    record: dict

    def _kept(self, field: str) -> object:
        block = self.record.get(_SIDECAR_BLOCK)
        return block.get(field) if isinstance(block, dict) else None

    @property
    def saved(self) -> str | None:
        value = self._kept(_PROJECTION_FIELD)
        return value if value in NAMED_PROJECTIONS else None

    @property
    def saved_fov(self) -> float | None:
        return _positive_number(self._kept(_FOV_FIELD))

    @property
    def saved_height(self) -> float | None:
        return _positive_number(self._kept(_HEIGHT_FIELD))

    def resolve(self) -> str:
        if self.saved:
            return self.saved
        named = default_projection(self.video_path, self.vr_dirs)
        if named == EQUIRECT_180_SBS and self._kept(_SHAPE_FIELD) == FISHEYE_CIRCLE:
            return FISHEYE_180_SBS
        return named

    def wants_a_look(self) -> bool:
        return (default_projection(self.video_path, self.vr_dirs) == EQUIRECT_180_SBS
                and not self.saved and not self._kept(_SHAPE_FIELD))


@dataclass(frozen=True)
class ProjectionMemory:
    metadata_root: Path | None
    vr_dirs: tuple[Path | str, ...] = ()

    def kept_for(self, video_path: str) -> KeptForAVideo:
        return KeptForAVideo(video_path, self.vr_dirs, recorded_for(
            video_path, self.metadata_root, outlying_dirs=self.vr_dirs))

    def resolve(self, video_path: str) -> str:
        return self.kept_for(video_path).resolve()

    def saved(self, video_path: str) -> str | None:
        return self.kept_for(video_path).saved

    def save(self, video_path: str, projection: str) -> bool:
        return self._keep(video_path, _PROJECTION_FIELD, projection)

    def saved_fov(self, video_path: str) -> float | None:
        return self.kept_for(video_path).saved_fov

    def save_fov(self, video_path: str, degrees: float) -> bool:
        return self._keep(video_path, _FOV_FIELD, degrees)

    def saved_height(self, video_path: str) -> float | None:
        return self.kept_for(video_path).saved_height

    def save_height(self, video_path: str, height: float) -> bool:
        return self._keep(video_path, _HEIGHT_FIELD, height)

    def note_shape(self, video_path: str, shape: str) -> bool:
        return self._keep(video_path, _SHAPE_FIELD, shape)

    def wants_a_look(self, video_path: str) -> bool:
        return self.kept_for(video_path).wants_a_look()

    def _keep(self, video_path: str, field: str, value: str | float) -> bool:
        sidecar = self._sidecar(video_path)
        if sidecar is None:
            logger.info("No sidecar path for %s; its %s is not remembered", video_path, field)
            return False
        payload = load_metadata(sidecar)
        payload.setdefault(_SIDECAR_BLOCK, {})[field] = value
        try:
            sidecar.parent.mkdir(parents=True, exist_ok=True)
            sidecar.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        except OSError:
            logger.warning("Could not write sidecar %s", sidecar, exc_info=True)
            return False
        return True

    def _sidecar(self, video_path: str) -> Path | None:
        return metadata_path_for(video_path, self.metadata_root, outlying_dirs=self.vr_dirs)
