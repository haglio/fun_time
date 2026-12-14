from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import dataclass
from typing import Any

from funestra.control_registry import Control, Verb, bind, look_up
from funestra.genau import NarrowSaying
from funestra.inclusion_pair import BOTH, GEOMETRY, Included
from shared_ui.geometry import GEOMETRIES, LANDSCAPE, PORTRAIT

from fun_time.vr_videos import SHAPES

SET_GENAU_FAVORITES = "SET_GENAU_FAVORITES"
SET_GENAU_ENHANCED = "SET_GENAU_ENHANCED"
SET_GENAU_GEOMETRIES = "SET_GENAU_GEOMETRIES"


def genau_favorites(on: bool) -> str:
    return f"{SET_GENAU_FAVORITES} {int(on)}"


def genau_enhanced(on: bool) -> str:
    return f"{SET_GENAU_ENHANCED} {int(on)}"


def geometry_words(included: Included) -> list[str]:
    return [word for word, kept in zip(GEOMETRIES, included, strict=True) if kept]


def geometries_from(words: Collection[str] | None) -> Included:
    return BOTH if words is None else (PORTRAIT in words, LANDSCAPE in words)


def shapes_from(words: Collection[str] | None) -> Included:
    if words is None:
        return BOTH
    plays_vr, plays_flat = (word in words for word in SHAPES)
    return plays_flat, plays_vr


def genau_geometries(included: Included) -> str:
    return " ".join((SET_GENAU_GEOMETRIES, *geometry_words(included)))


@dataclass(frozen=True)
class _Asked:
    flicks: Any
    narrow: NarrowSaying


def _switched_by(keep: Callable[[Any], Callable[[bool], None]]) -> Callable[[_Asked, str], bool]:
    def switch(asked: _Asked, value: str) -> bool:
        keep(asked.flicks)(value != "0")
        asked.narrow("")
        return True
    return switch


def _set_geometries(asked: _Asked, value: str) -> bool:
    said = set(value.lower().split())
    if not said <= set(GEOMETRIES):
        return False
    included = geometries_from(said)
    asked.flicks.keep_geometries(included)
    asked.narrow(GEOMETRY.flash(included))
    return True


VERBS = bind((
    Control(name="favorites",
            verbs=(Verb(SET_GENAU_FAVORITES, _switched_by(lambda flicks: flicks.keep_favorites), takes_a_value=True),)),
    Control(name="enhanced",
            verbs=(Verb(SET_GENAU_ENHANCED, _switched_by(lambda flicks: flicks.keep_enhanced), takes_a_value=True),)),
    Control(name="geometries",
            verbs=(Verb(SET_GENAU_GEOMETRIES, _set_geometries, takes_a_value=True),)),
))


def apply_command(command: str, flicks: Any, narrow: NarrowSaying) -> bool:
    return look_up(command, VERBS, _Asked(flicks, narrow))
