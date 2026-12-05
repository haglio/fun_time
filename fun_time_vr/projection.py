from __future__ import annotations

import json
import logging
import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from app_support import library_layout, vr_projection
from app_support.vr_projection import Projection
from app_support.vr_videos import in_a_vr_folder, is_vr_video

from fun_time.media_metadata import load_metadata, metadata_path_for, recorded_for

from .frame_shape import FISHEYE_CIRCLE

logger = logging.getLogger(__name__)

PROJECTIONS: tuple[Projection, ...] = (
    Projection.FLAT,
    Projection.EQUIRECT_180_SBS,
    Projection.FISHEYE_180_SBS,
    Projection.FISHEYE_200_STEREOGRAPHIC_SBS,
    Projection.FISHEYE_200_EQUISOLID_SBS,
    Projection.RECTILINEAR_SBS,
    Projection.EQUIRECT_360,
)

VR_PROJECTIONS: tuple[Projection, ...] = tuple(
    projection for projection in PROJECTIONS if projection in vr_projection.OF_VR_VIDEOS)

_SHAPE_FIELD = "frame_shape"
_FOV_FIELD = "fov"
_HEIGHT_FIELD = "height"


def _positive_number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) and value > 0 else None


def default_projection(video_path: str, vr_dirs: Sequence[Path | str]) -> str:
    if is_vr_video(video_path, vr_dirs):
        return vr_projection.of_a_vr_video(Path(video_path).name)
    return Projection.FLAT


def _is_filed_as_a_vr_video(video_path: str | Path, vr_dirs: Sequence[Path | str]) -> bool:
    filed = library_layout.place_filed_at(Path(video_path))
    if filed is not None:
        return filed.presentation == library_layout.VR
    return in_a_vr_folder(video_path, vr_dirs)


def choices_for(video_path: str | Path, vr_dirs: Sequence[Path | str]) -> tuple[Projection, ...]:
    return VR_PROJECTIONS if _is_filed_as_a_vr_video(video_path, vr_dirs) else PROJECTIONS


def _stepped(current: str, choices: tuple[Projection, ...], step: int) -> str:
    try:
        position = choices.index(current)
    except ValueError:
        return choices[0]
    return choices[(position + step) % len(choices)]


def next_projection(current: str, choices: tuple[Projection, ...]) -> str:
    return _stepped(current, choices, 1)


def previous_projection(current: str, choices: tuple[Projection, ...]) -> str:
    return _stepped(current, choices, -1)


@dataclass(frozen=True)
class KeptForAVideo:
    video_path: str
    vr_dirs: tuple[Path | str, ...]
    record: dict

    def _kept(self, field: str) -> object:
        block = self.record.get(vr_projection.RECORDED_UNDER)
        return block.get(field) if isinstance(block, dict) else None

    @property
    def saved(self) -> str | None:
        chosen = vr_projection.chosen_in(self.record)
        if chosen:
            return chosen
        return Projection.FLAT if self._kept(vr_projection.CHOSEN) == Projection.FLAT else None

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
        if named == Projection.EQUIRECT_180_SBS and self._kept(_SHAPE_FIELD) == FISHEYE_CIRCLE:
            return Projection.FISHEYE_180_SBS
        return named

    def wants_a_look(self) -> bool:
        return (default_projection(self.video_path, self.vr_dirs) == Projection.EQUIRECT_180_SBS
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
        return self._keep(video_path, vr_projection.CHOSEN, projection)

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
        payload.setdefault(vr_projection.RECORDED_UNDER, {})[field] = value
        try:
            sidecar.parent.mkdir(parents=True, exist_ok=True)
            sidecar.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        except OSError:
            logger.warning("Could not write sidecar %s", sidecar, exc_info=True)
            return False
        return True

    def _sidecar(self, video_path: str) -> Path | None:
        return metadata_path_for(video_path, self.metadata_root, outlying_dirs=self.vr_dirs)
