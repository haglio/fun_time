from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path

from app_support.video_names import stable_title


@dataclass(frozen=True)
class KinoNavMap:
    row: tuple[Path, ...] = ()
    at: int = 0
    column: tuple[Path, ...] = ()
    compilation: str = ""
    full: Path | None = None
    column_at: int | None = None

    def text(self) -> str:
        return json.dumps({"row": [str(video) for video in self.row], "at": self.at,
                           "column": [str(video) for video in self.column],
                           "compilation": self.compilation,
                           "full": str(self.full) if self.full is not None else "",
                           "column_at": self.column_at})


def _same_clip(one: Path, other: Path) -> bool:
    return stable_title(one.stem) == stable_title(other.stem)


def kino_nav_map(nav, video: Path, *, full: Path | None) -> KinoNavMap:
    row = tuple(nav.compilation_playlist(video))
    at = next((index for index, clip in enumerate(row) if _same_clip(clip, video)), None)
    if at is None:
        row, at = (video,), 0
    compilation = nav.compilation_of(video) if len(row) > 1 else ""
    if full is None:
        return KinoNavMap(row=row, at=at, column=tuple(nav.clips_of(video)), compilation=compilation)
    others = tuple(clip for clip in nav.clips_of(full) if not _same_clip(clip, video))
    return KinoNavMap(row=row, at=at, column=(full, *others), compilation=compilation, full=full)


def marked_on(shown: KinoNavMap, video: Path) -> KinoNavMap:
    if video in shown.column:
        return replace(shown, column_at=shown.column.index(video))
    if video in shown.row:
        return replace(shown, at=shown.row.index(video), column_at=None)
    return shown
