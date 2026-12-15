from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Protocol

from funestra.playlist import PlaylistItem

from fun_time.media_metadata import recorded_for

from .discovery import discover_entries
from .library import LibraryEntry, group_versions, version_index_from_groups

PHASE_DISCOVER = "discover"


class TheGallerysAnswers(Protocol):
    def version_group_of(self, video: Path) -> str | None: ...

    def full_video_of(self, video: Path) -> Path | None: ...


class NoGallery:
    def version_group_of(self, _video: Path) -> None:
        return None

    def full_video_of(self, _video: Path) -> None:
        return None


@dataclass(frozen=True)
class LibrarySource:
    entries: list[LibraryEntry]
    metadata_root: Path | None = None
    gallery: TheGallerysAnswers | None = None

    @cached_property
    def records(self) -> dict[Path, dict]:
        return {entry.video: recorded_for(entry.video, self.metadata_root) for entry in self.entries}

    @cached_property
    def version_index(self) -> dict[Path, list[PlaylistItem]]:
        return version_index_from_groups(group_versions(
            self.entries, self.gallery.version_group_of if self.gallery is not None else None))


def build_library_source(
    folders: Sequence[Path],
    *,
    metadata_root: Path | None = None,
    gallery: TheGallerysAnswers | None = None,
    on_progress: Callable[[str], None] | None = None,
) -> LibrarySource:
    if on_progress is not None:
        on_progress(PHASE_DISCOVER)
    return LibrarySource(entries=discover_entries(folders, metadata_root=metadata_root),
                         metadata_root=metadata_root, gallery=gallery)
