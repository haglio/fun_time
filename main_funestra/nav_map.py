from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from app_support.video_names import stable_title


@dataclass(frozen=True)
class KinoNavMap:
    row: tuple[Path, ...] = ()
    at: int = 0
    column: tuple[Path, ...] = ()

    def text(self) -> str:
        return json.dumps({"row": [str(video) for video in self.row], "at": self.at,
                           "column": [str(video) for video in self.column]})

    @classmethod
    def from_text(cls, text: str) -> KinoNavMap:
        try:
            raw = json.loads(text)
        except ValueError:
            return cls()
        if not isinstance(raw, dict):
            return cls()
        return cls(row=tuple(Path(video) for video in raw.get("row") or ()),
                   at=int(raw.get("at") or 0),
                   column=tuple(Path(video) for video in raw.get("column") or ()))


def _same_clip(one: Path, other: Path) -> bool:
    return stable_title(one.stem) == stable_title(other.stem)


def kino_nav_map(nav, video: Path, *, full: Path | None) -> KinoNavMap:
    row = tuple(nav.compilation_playlist(video))
    at = next((index for index, clip in enumerate(row) if _same_clip(clip, video)), None)
    if at is None:
        row, at = (video,), 0
    if full is None:
        return KinoNavMap(row=row, at=at, column=tuple(nav.clips_of(video)))
    others = tuple(clip for clip in nav.clips_of(full) if not _same_clip(clip, video))
    return KinoNavMap(row=row, at=at, column=(full, *others))
