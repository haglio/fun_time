from __future__ import annotations

from app_support.vr_projection import Projection

from .wraps import Wrap

READOUT_EVERY_S = 0.1

_LABELS = {
    Projection.FLAT: "Flat",
    Projection.EQUIRECT_180_SBS: "Equirectangular",
    Projection.FISHEYE_180_SBS: "Fisheye",
    Projection.FISHEYE_200_STEREOGRAPHIC_SBS: "Stereographic",
    Projection.FISHEYE_200_EQUISOLID_SBS: "Equisolid",
    Projection.RECTILINEAR_SBS: "Rectilinear",
    Projection.EQUIRECT_360: "360°",
    Projection.FISHEYE_190_SBS: "Fisheye 190",
    Projection.MKX200_SBS: "MKX200",
    Projection.FISHEYE_220_SBS: "Fisheye 220",
}


def label(projection: str) -> str:
    return _LABELS.get(projection, projection)


def readout(projection: str, wrap: Wrap | None) -> str:
    if wrap is None or not wrap.fov_deg:
        return label(projection)
    return f"{label(projection)} · {wrap.fov_deg:.0f}° · height {wrap.height:.2f}"


class WrapReadout:
    def __init__(self) -> None:
        self._shown: str | None = None
        self._flashed_at: float | None = None

    def frame(self, text: str | None, *, now: float) -> str | None:
        if text is None:
            self._shown = None
            return None
        if text == self._shown or (
                self._flashed_at is not None and now - self._flashed_at < READOUT_EVERY_S):
            return None
        self._shown, self._flashed_at = text, now
        return text
