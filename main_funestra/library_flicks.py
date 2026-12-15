from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from app_support import library_layout, library_plays, library_trash
from app_support.folder_news import FolderNews
from funestra.flick_folder import move_to_trash, scan_flicks, trash_folder_for
from funestra.genau import NarrowSaying, Opening
from funestra.inclusion_pair import BOTH, Included
from shared_ui.geometry import PORTRAIT

from fun_time import vr_videos
from fun_time.arrivals import Arrivals, LooksWhenTold
from fun_time.gallery import Gallery, GalleryFlips
from fun_time.main_list import has_an_enhanced_version
from fun_time.media_metadata import RecordsRead, recorded_geometry
from fun_time.modes import videos_in
from fun_time.origenerator_trash import tell_origenerator_it_went

from .gallery_names import NO_GALLERY_NAMES, GalleryNames
from .genau_verbs import apply_command as answer_genaus_verb


@dataclass(frozen=True)
class _TrashBesideTheFolders:
    folders: tuple[Path, ...]

    def take(self, flick: Path) -> Path | None:
        return move_to_trash(flick, trash_folder_for(flick, self._folder_played_from(flick).parent))

    def _folder_played_from(self, flick: Path) -> Path:
        holding = [folder for folder in self.folders if flick.is_relative_to(folder)]
        return (holding or self.folders)[0]


class _TrashOfAReorganizedLibrary:
    @staticmethod
    def take(flick: Path) -> Path | None:
        return library_trash.to_the_trash(flick) if flick.exists() else None


@dataclass(frozen=True)
class _TrashWhereverTheFlickIsFiled:
    beside_the_folders: _TrashBesideTheFolders
    tell: Callable[[Path, Path], None]

    def take(self, flick: Path) -> Path | None:
        return self._trash_of(flick).take(flick)

    def went(self, flick: Path, landed: Path) -> None:
        self.tell(flick, landed)

    def _trash_of(self, flick: Path) -> _TrashBesideTheFolders | type[_TrashOfAReorganizedLibrary]:
        if library_layout.place_filed_at(flick) is not None:
            return _TrashOfAReorganizedLibrary
        return self.beside_the_folders


class LibraryFlicks:
    def __init__(
        self,
        folders: Iterable[Path],
        *,
        vr_folders: Iterable[Path] = (),
        favorites: bool = False,
        enhanced: bool = False,
        geometries: Included = BOTH,
        shapes: Included = BOTH,
        metadata_root: Path | None = None,
        gallery: Gallery | None = None,
        gallery_names: GalleryNames = NO_GALLERY_NAMES,
        origenerator_commands: Path | None = None,
        looks_when_told: Callable[..., LooksWhenTold] = LooksWhenTold,
    ) -> None:
        self._vr_folders = tuple(Path(folder) for folder in vr_folders)
        self._folders = (*self._vr_folders, *(Path(folder) for folder in folders))
        self._shapes = shapes
        self._favorites = favorites
        self._enhanced = enhanced
        self._geometries = geometries
        self._gallery = Gallery([]) if gallery is None else gallery
        self._gallery_names = gallery_names
        self._looks_when_told = looks_when_told
        self._looks: LooksWhenTold | None = None
        self._arrivals = self._nothing_seen_yet()
        self.metadata_root = metadata_root
        self.flips = GalleryFlips(self._gallery)
        self.trash = _TrashWhereverTheFlickIsFiled(
            _TrashBesideTheFolders(self._folders), tell_origenerator_it_went(origenerator_commands))

    def opening(self, *, recent: bool, shuffled: bool) -> Opening:
        browsed = self._browsed(recent, shuffled)
        records = self._records()
        turned = self._turned_as_asked(browsed, records)
        kept = self._collections_of(turned, records)
        return Opening(kept or turned or browsed, none_kept=not kept)

    def listed(self, *, recent: bool, shuffled: bool) -> list[Path]:
        return self._kept_of(self._browsed(recent, shuffled))

    def name_of(self, flick: Path) -> str:
        return self._gallery_names.of(flick) or flick.stem

    def up_next(self, *, recent: bool, showing: bool) -> list[Path]:
        if recent and self._looks is None:
            self._look_as_the_folders_change()
        elif not recent and self._looks is not None:
            self._stop_looking()
        lineup = _UpNext(recent, showing, self._arriving_kept)
        self._arrivals.hand_to(lineup)
        return lineup.picked

    def _nothing_seen_yet(self) -> Arrivals:
        return Arrivals(lambda: videos_in(self._folders))

    def _look_as_the_folders_change(self) -> None:
        self._looks = self._looks_when_told(
            self._arrivals.look, lambda tell: FolderNews(self._folders, on_change=tell))
        self._looks.start("genau-arrivals")

    def _stop_looking(self) -> None:
        self._looks.stop()
        self._looks = None
        self._arrivals = self._nothing_seen_yet()

    def apply_command(self, command: str, narrow: NarrowSaying) -> bool:
        return answer_genaus_verb(command, self, narrow)

    def keep_favorites(self, on: bool) -> None:
        self._favorites = on

    def keep_enhanced(self, on: bool) -> None:
        self._enhanced = on

    def keep_geometries(self, geometries: Included) -> None:
        self._geometries = geometries

    def keep_shapes(self, plays_vr: bool, plays_flat: bool) -> None:
        self._shapes = (plays_flat, plays_vr)

    def _arriving_kept(self, flicks: list[Path]) -> list[Path]:
        return self._kept_of(self._shaped(flicks))

    def _kept_of(self, flicks: list[Path]) -> list[Path]:
        records = self._records()
        return self._collections_of(self._turned_as_asked(flicks, records), records)

    def _records(self) -> RecordsRead:
        return RecordsRead(self.metadata_root, lambda: self._gallery)

    def _turned_as_asked(self, flicks: list[Path], records: RecordsRead) -> list[Path]:
        if self._geometries == BOTH:
            return flicks
        portrait, landscape = self._geometries
        return [flick for flick in flicks
                if (portrait if recorded_geometry(records.of(flick)) == PORTRAIT
                    else landscape)]

    def _browsed(self, recent: bool, shuffled: bool) -> list[Path]:
        scanned = scan_flicks(self._folders, shuffle_on_load=shuffled, recent=recent)
        if recent:
            scanned = self._gallery_names.newest_first(scanned)
        return self._shaped(library_plays.played(scanned))

    def _shaped(self, flicks: list[Path]) -> list[Path]:
        plays_flat, plays_vr = self._shapes
        return vr_videos.keep_shapes(flicks, vr_dirs=self._vr_folders,
                                     plays_vr=plays_vr, plays_flat=plays_flat)

    def _collections_of(self, flicks: list[Path], records: RecordsRead) -> list[Path]:
        return self._enhanced_of(self._favorites_of(flicks, records))

    def _favorites_of(self, flicks: list[Path], records: RecordsRead) -> list[Path]:
        if not self._favorites or self.metadata_root is None:
            return flicks
        return [flick for flick in flicks if records.favorite(flick)]

    def _enhanced_of(self, flicks: list[Path]) -> list[Path]:
        if not self._enhanced:
            return flicks
        enhanced = has_an_enhanced_version([str(flick) for flick in flicks])
        return [flick for flick in flicks if enhanced(str(flick))]


@dataclass
class _UpNext:
    recent: bool
    showing: bool
    kept_of: Callable[[list[Path]], list[Path]]
    name: str = "Genau"
    picked: list[Path] = field(default_factory=list)

    def in_latest(self) -> bool:
        return self.recent

    def plays_its_own_list(self) -> bool:
        return self.showing

    def lets_through(self, paths: list[str]) -> list[str]:
        return [str(flick) for flick in self.kept_of([Path(path) for path in paths])]

    def put_up_next(self, path: str) -> None:
        self.picked.append(Path(path))
