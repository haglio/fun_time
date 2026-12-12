from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from funestra.folder_listings import FolderListings

from fun_time.modes import scripted_item, videos_in

from .library import LibraryEntry


def discover_entries(folders: Sequence[Path], *, metadata_root: Path | None) -> list[LibraryEntry]:
    sizes, scripts = FolderListings(), FolderListings()
    return [
        LibraryEntry(
            video=video,
            funscript=scripted_item(str(video), metadata_root, listings=scripts).funscript,
            size=sizes.size(video),
        )
        for video in sorted(Path(found) for found in videos_in(folders))
    ]
