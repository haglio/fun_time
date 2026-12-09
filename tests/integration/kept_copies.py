from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import run_clock

STALL_S = 60.0
CHUNK_BYTES = 8 << 20
PARTIAL_SUFFIX = ".partial"
KEPT_AT_MOST = 10


class DriveStoppedAnswering(OSError):
    pass


def copy_in_chunks(src: Path, dest: Path, moved: Callable[[int], None]) -> None:
    with open(src, "rb") as reading, open(dest, "wb") as writing:
        while chunk := reading.read(CHUNK_BYTES):
            writing.write(chunk)
            moved(len(chunk))
    shutil.copystat(src, dest)


@dataclass
class KeptCopies:
    folder: Path
    copy: Callable[[Path, Path, Callable[[int], None]], None] = copy_in_chunks
    stall_s: float = STALL_S
    now: Callable[[], float] = run_clock.now
    kept_at_most: int = KEPT_AT_MOST
    took_one_this_run: bool = False

    def holds(self, relative: Path) -> bool:
        return self._kept(relative) is not None

    def copy_of(self, original: Path, relative: Path) -> Path:
        if (kept := self._kept(relative)) is not None:
            return kept
        newest = self._oldest_first()[-1:]
        kept = self.folder / str(int(newest[0].name) + 1 if newest else 1) / relative
        kept.parent.mkdir(parents=True, exist_ok=True)
        partial = kept.with_name(kept.name + PARTIAL_SUFFIX)
        self._copy_while_it_moves(original, partial)
        os.replace(partial, kept)
        self.took_one_this_run = True
        return kept

    def everything_kept(self) -> list[Path]:
        return sorted({file.relative_to(copy) for copy in self._oldest_first()
                       for file in copy.rglob("*") if file.is_file() and file.suffix != PARTIAL_SUFFIX})

    def forget_all_but_the_newest(self) -> None:
        oldest_first = self._oldest_first()
        for copy in oldest_first[:max(0, len(oldest_first) - self.kept_at_most)]:
            shutil.rmtree(copy, ignore_errors=True)

    def _oldest_first(self) -> list[Path]:
        if not self.folder.is_dir():
            return []
        return sorted((copy for copy in self.folder.iterdir() if copy.name.isdigit()), key=lambda copy: int(copy.name))

    def _kept(self, relative: Path) -> Path | None:
        return next((copy / relative for copy in self._oldest_first() if (copy / relative).exists()), None)

    def _copy_while_it_moves(self, src: Path, dest: Path) -> None:
        moved_so_far = [0]

        def moved(count: int) -> None:
            moved_so_far[0] += count

        if not run_clock.finished_within(lambda: self.copy(src, dest, moved), self.stall_s, now=self.now,
                                         progress=lambda: moved_so_far[0]):
            raise DriveStoppedAnswering(
                f"copying {src.name} moved nothing for {self.stall_s:g}s after {moved_so_far[0]} bytes")
