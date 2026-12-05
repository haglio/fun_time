from __future__ import annotations

from collections.abc import Iterable, Sequence
from pathlib import Path

from app_support.vr_videos import is_vr_video


def keep_shapes(
    paths: Iterable[str],
    *,
    vr_dirs: Sequence[Path | str],
    plays_vr: bool,
    plays_flat: bool,
) -> list[str]:
    if plays_vr and plays_flat:
        return list(paths)
    if not (plays_vr or plays_flat):
        return []
    return [path for path in paths if is_vr_video(path, vr_dirs) is plays_vr]


SHAPES = ("vr", "flat")


def shape_words(*, plays_vr: bool, plays_flat: bool) -> list[str]:
    return [word for word, plays in zip(SHAPES, (plays_vr, plays_flat), strict=True) if plays]


def shapes_verb(*, plays_vr: bool, plays_flat: bool) -> str:
    return " ".join(("SHAPES", *shape_words(plays_vr=plays_vr, plays_flat=plays_flat)))
