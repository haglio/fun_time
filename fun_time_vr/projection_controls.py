from __future__ import annotations

from collections.abc import Callable
from functools import cache
from typing import Protocol

from app_support.vr_projection import Projection
from funestra.host_controls import BarHud, HostControlsHud

from .wrap_readout import label
from .wraps import angle_limits, immersive_wrap

ANGLE_LABEL = "Angle"


@cache
def _names(choices: tuple[Projection, ...]) -> tuple[str, ...]:
    return tuple(label(projection) for projection in choices)


def _angle_bar(projection: str, fov_deg: float | None) -> BarHud | None:
    limits = angle_limits(projection)
    if limits is None:
        return None
    return BarHud(ANGLE_LABEL, immersive_wrap(projection, fov_deg=fov_deg).fov_deg, *limits,
                  unit="°")


class ProjectionVerbs(Protocol):
    projection: str
    fov: float | None
    choices: tuple[Projection, ...]

    def watch_in(self, projection: str) -> None: ...

    def set_fov(self, degrees: float) -> None: ...


class ProjectionControls:
    def __init__(self, *, verbs: Callable[[], ProjectionVerbs | None],
                 showing: Callable[[], bool]) -> None:
        self._verbs = verbs
        self._showing = showing

    def hud(self) -> HostControlsHud | None:
        verbs = self._verbs()
        if verbs is None or not self._showing():
            return None
        return HostControlsHud(label(verbs.projection), _names(verbs.choices),
                               bar=_angle_bar(verbs.projection, verbs.fov),
                               enabled=bool(verbs.choices))

    def pick(self, index: int) -> None:
        verbs = self._verbs()
        if verbs.choices:
            verbs.watch_in(verbs.choices[index])

    def set_bar(self, value: float) -> None:
        self._verbs().set_fov(value)
