from __future__ import annotations

import json
import logging
import math
import sqlite3
import subprocess
import time
from collections.abc import Callable
from pathlib import Path, PurePath

from app_support import (
    gallery_rows,
    haglio_settings,
    kino_folder,
    siblings,
)
from app_support.bell import ListeningBell
from app_support.gallery_records import (
    CUT_FROM,
    FLIPPED,
    GENAU_SECTION,
    RECORD_COLUMNS,
    GalleryReading,
    full_video_item_of,
    library_file_of,
    version_group_of,
)
from app_support.subprocess_utils import hidden_subprocess_kwargs

logger = logging.getLogger(__name__)

CONTRACT_FILE = "origenerator_gallery_contract.json"
_COLUMNS = ("prompt_id", "output_files")
ASKED_FOR_S = 20.0
_OPTIONAL = (*(column for column in RECORD_COLUMNS if column not in _COLUMNS), CUT_FROM)


def the_librarys_origenerator() -> Path:
    return siblings.project_dir("origenerator", haglio_settings.project_roots())


def _published_by(checkout: Path | None) -> dict:
    if checkout is None:
        return {}
    try:
        published = json.loads((Path(checkout) / CONTRACT_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return published if isinstance(published, dict) else {}


def gallery_database_in(checkout: Path | None) -> Path | None:
    kept_at = _published_by(checkout).get("database_path")
    return Path(checkout) / kept_at if checkout is not None and isinstance(kept_at, str) else None


def favorite_in_the_gallery(video: str | Path, checkout: Path | None, *,
                            popen: Callable[..., object] = subprocess.Popen) -> None:
    _ask_the_gallery(checkout, "favorite", video, True, popen=popen)


def unfavorite_in_the_gallery(video: str | Path, checkout: Path | None, *,
                              popen: Callable[..., object] = subprocess.Popen) -> None:
    _ask_the_gallery(checkout, "favorite", video, False, popen=popen)


def _ask_the_gallery(checkout: Path | None, verb: str, video: str | Path, on: bool, *,
                     popen: Callable[..., object]) -> None:
    command = _published_by(checkout).get("records_command")
    if checkout is None or not isinstance(command, list) or not command:
        logger.warning("No Origenerator publishes a way to record %s of %s in its gallery",
                       verb, video)
        return
    interpreter, *module = command
    try:
        popen([str(Path(checkout) / interpreter), *module, verb, "--video", str(video),
               "--on" if on else "--off"],
              cwd=str(checkout), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
              stderr=subprocess.DEVNULL, **hidden_subprocess_kwargs())
    except OSError as error:
        logger.warning("Origenerator at %s could not be asked to record %s of %s (%s)",
                       checkout, verb, video, error)


def the_librarys_gallery() -> Gallery:
    return the_gallery_in(the_librarys_origenerator())


def the_gallery_in(checkout: Path | None) -> Gallery:
    return Gallery.read(gallery_database_in(checkout), checkout=checkout)


class Gallery:
    def __init__(self, rows: list[dict], *, checkout: Path | None = None) -> None:
        self._reading = GalleryReading(rows)
        self._by_id = {row["prompt_id"]: row for row in rows}
        self.checkout = checkout

    @classmethod
    def read(cls, db_path: Path | None, *, checkout: Path | None = None) -> Gallery:
        if db_path is None:
            return cls([], checkout=checkout)
        try:
            return cls(gallery_rows.rows(_COLUMNS, db_path=db_path, optional=_OPTIONAL),
                       checkout=checkout)
        except (FileNotFoundError, sqlite3.Error) as error:
            logger.warning("Could not read Origenerator's gallery at %s (%s), so no video "
                           "is known to it", db_path, error)
            return cls([], checkout=checkout)

    def _row(self, video: str | Path) -> dict:
        return self._reading.row_of(video) or {}

    def is_favorite(self, video: str | Path) -> bool:
        return bool(self._row(video).get(gallery_rows.FAVORITE))

    def version_group_of(self, video: str | Path) -> str | None:
        return version_group_of(self._row(video))

    def full_video_of(self, video: str | Path) -> Path | None:
        full = self._by_id.get(full_video_item_of(self._row(video)))
        kept_at = library_file_of(full or {})
        return Path(kept_at) if kept_at else None

    def record_of(self, video: str | Path) -> dict:
        row = self._reading.row_of(video)
        return {} if row is None else self._reading.record_of(row, where=PurePath(video))


_SET_WHEN_A_ROW_IS_MADE = frozenset({"positive_prompt", "negative_prompt", "params_json"})


def what_fun_time_reads(db_path: Path | None) -> tuple | None:
    if db_path is None:
        return None
    try:
        conn = gallery_rows.connect_read_only(db_path)
    except (OSError, sqlite3.Error):
        return None
    try:
        stored_as = gallery_rows.columns_read(conn, _COLUMNS, optional=_OPTIONAL)
        read = [stored for column, stored in stored_as.items()
                if column not in _SET_WHEN_A_ROW_IS_MADE]
        sums = [f"total(octet_length({column})), "
                f"total(CASE WHEN typeof({column}) IN ('integer', 'real') THEN {column} END)"
                for column in read]
        return conn.execute(
            f"SELECT count(*), max(rowid), {', '.join(sums)} FROM generations").fetchone()
    except sqlite3.Error:
        return None
    finally:
        conn.close()


class _AskedOfOrigenerator:
    def __init__(self, *, stands_for_s: float = math.inf,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._stands_for_s, self._clock = stands_for_s, clock
        self._asked: dict[Path, tuple[bool, float]] = {}

    def keep(self, video: str | Path, on: bool) -> None:
        self._asked[Path(video)] = on, self._clock()

    def still_standing(self, video: str | Path) -> bool | None:
        on, asked_at = self._asked.get(Path(video), (None, -math.inf))
        return on if self._clock() - asked_at < self._stands_for_s else None


class GalleryKeptOffTheLoop:
    def __init__(self, db_path: Path | None, *,
                 read: Callable[[Path | None], Gallery] = Gallery.read,
                 what_it_reads: Callable[[Path | None], object] = what_fun_time_reads,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._db_path = db_path
        self._read = read
        self._what_it_reads = what_it_reads
        self._kept: Gallery | None = None
        self._read_what: object = None
        self._favorites_asked_for = _AskedOfOrigenerator(stands_for_s=ASKED_FOR_S, clock=clock)

    def listen(self, tell: Callable[[], None]) -> ListeningBell:
        return ListeningBell(str(self._db_path), on_ring=tell)

    def latest(self) -> Gallery:
        kept = self._kept
        if kept is None:
            self.look()
            kept = self._kept
        return kept

    def asked_for(self, video: str | Path, favorite: bool) -> None:
        self._favorites_asked_for.keep(video, favorite)

    def is_favorite(self, video: str | Path) -> bool:
        asked_for = self._favorites_asked_for.still_standing(video)
        return self.latest().is_favorite(video) if asked_for is None else asked_for

    def look(self) -> None:
        what = self._what_it_reads(self._db_path)
        if self._kept is not None and what is not None and what == self._read_what:
            return
        self._kept = self._read(self._db_path)
        self._read_what = what


class GalleryFlips:
    def __init__(self, gallery: Gallery, *, popen: Callable[..., object] = subprocess.Popen) -> None:
        self._gallery, self._popen = gallery, popen
        self._flips_asked_for = _AskedOfOrigenerator()

    @staticmethod
    def keeps(flick: Path) -> bool:
        return kino_folder.is_ai_video(flick)

    def is_flipped(self, flick: Path) -> bool:
        if (asked_for := self._flips_asked_for.still_standing(flick)) is not None:
            return asked_for
        return self._gallery.record_of(flick).get(GENAU_SECTION, {}).get(FLIPPED) is True

    def keep(self, flick: Path, flipped: bool) -> None:
        self._flips_asked_for.keep(flick, flipped)
        _ask_the_gallery(self._gallery.checkout, "flipped", flick, flipped, popen=self._popen)
