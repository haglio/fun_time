from __future__ import annotations

import json
import logging
import os
import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import pytest
from app_support.file_channel import append_command
from app_support.flick_folder import trash_folder_in
from app_support.recorded_geometry import RECORDED_GEOMETRY
from funestra.drive_testing import DiskLooks
from funestra.flick_folder import no_other_flicks
from funestra.genau import Genau, GenauOutputs
from funestra.genau_engine import EngineSeams, GenauChannels
from funestra.genau_settings import GenauSettings
from funestra.inclusion_pair import BOTH
from funestra.main_hud import ModeHud
from funestra.modes import MessageLevel
from funestra.testing import (
    FakeNotifier,
    FakeSink,
    HeldDecodes,
    every_thread_now_but_the_ones_that_run_for_good,
)

from fun_time.arrivals import LooksWhenTold
from fun_time.gallery import Gallery
from fun_time.media_metadata import metadata_path_for
from main_funestra.gallery_names import NO_GALLERY_NAMES, GalleryNames
from main_funestra.genau_verbs import genau_enhanced, genau_favorites, genau_geometries
from main_funestra.library_flicks import LibraryFlicks
from tests.looks_fakes import HandToldLooks
from tests.made_up_gallery import a_row

_OPEN: list = []


@pytest.fixture(autouse=True)
def _every_world_closes():
    yield
    while _OPEN:
        _OPEN.pop().genau.close()


class FakeMessages:
    def __init__(self) -> None:
        self.said: list[tuple[str, MessageLevel]] = []

    def say(self, message: str, *, level: MessageLevel) -> None:
        self.said.append((message, level))


class Clock:
    def __init__(self, now: float = 100.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def _frames(count: int = 8, width: int = 16, height: int = 8) -> list[np.ndarray]:
    return [np.full((height, width, 3), i, dtype=np.uint8) for i in range(count)]


@dataclass(frozen=True)
class WorldSetup:
    flicks: tuple = ("alpha one.mp4", "beta two.mp4", "gamma three.mp4")
    favorites_only: bool = False
    latest: bool = False
    metadata_root: Path | None = None
    turned: tuple = ()
    geometries: tuple = BOTH
    start_thread: Callable = every_thread_now_but_the_ones_that_run_for_good
    gallery_names: GalleryNames = NO_GALLERY_NAMES
    origenerator_commands: Path | None = None
    kind: str = "non_AI"
    favorites: tuple = ()
    oriented_in_the_gallery: tuple = ()
    flipped: tuple = ()


class World:
    def __init__(self, tmp_path: Path, setup: WorldSetup | None = None) -> None:
        setup = setup or WorldSetup()
        flicks, turned = setup.flicks, setup.turned
        self.metadata_root = tmp_path / "metadata" if setup.metadata_root is None else setup.metadata_root
        self.flicks_folder = tmp_path / "flicks"
        self.flat_dir = self.flicks_folder / "2D" / setup.kind
        self.flat_dir.mkdir(parents=True)
        for arrived, name in enumerate(flicks, start=1):
            flick = self.flat_dir / name
            flick.write_bytes(b"flick")
            os.utime(flick, (1_000_000_000 + arrived, 1_000_000_000 + arrived))
        for name, geometry in turned:
            sidecar = metadata_path_for(self.flat_dir / name, self.metadata_root)
            sidecar.parent.mkdir(parents=True, exist_ok=True)
            sidecar.write_text(json.dumps({"video": {RECORDED_GEOMETRY: geometry}}),
                               encoding="utf-8")
        state = tmp_path / "state"
        state.mkdir()
        self.channels = GenauChannels(
            command=state / "genau_cmd.txt", paused=state / "genau_paused.txt",
            status=state / "genau_status.txt", drive=state / "genau_drive.txt")
        self.messages = FakeMessages()
        self.clock = Clock()
        self.looks = HandToldLooks()
        self.genau = Genau(
            LibraryFlicks(
                (self.flicks_folder / "2D",),
                favorites=setup.favorites_only,
                geometries=setup.geometries,
                metadata_root=self.metadata_root,
                gallery=Gallery([a_row(f"gen {name}", name, favorite=int(name in setup.favorites),
                                       shape=dict(setup.oriented_in_the_gallery).get(name),
                                       genau_flipped=int(name in setup.flipped))
                                 for name in {*setup.favorites, *dict(setup.oriented_in_the_gallery), *setup.flipped}]),
                gallery_names=setup.gallery_names,
                origenerator_commands=setup.origenerator_commands,
                looks_when_told=self.looks,
            ),
            settings=GenauSettings(shuffle_on_load=False),
            channels=self.channels,
            outputs=GenauOutputs(notifier=FakeNotifier(), tcode_sink=FakeSink(),
                                 messages=self.messages),
            latest=setup.latest,
            seams=EngineSeams(
                decode=lambda _path: _frames(),
                frame_rate=lambda _flick: 30.0,
                start_thread=setup.start_thread,
                clock=self.clock,
                log=logging.getLogger("test.library_flicks"),
            ),
        )
        _OPEN.append(self)

    def send(self, line: str) -> None:
        append_command(self.channels.command, line)
        self.genau.tick()
        self.genau.tick()

    def tick(self, seconds: float = 0.05) -> None:
        self.clock.now += seconds
        self.genau.tick()

    def status(self) -> dict[str, str]:
        lines = self.channels.status.read_text(encoding="utf-8").splitlines()
        return dict(line.split("=", 1) for line in lines if "=" in line)


class TestTheFlickOnScreen:
    def test_it_opens_on_the_first_flick_of_the_folder(self, tmp_path):
        assert World(tmp_path).genau.top_block() == ModeHud(video="alpha one")

    def test_a_flick_origenerator_made_wears_its_name_in_origenerators_gallery(self, tmp_path):
        published = tmp_path / "gallery_names.json"
        published.write_text(json.dumps({"alpha one": "3FA9C0D2 004"}), encoding="utf-8")

        world = World(tmp_path, WorldSetup(gallery_names=GalleryNames(published)))

        assert world.genau.top_block() == ModeHud(video="3FA9C0D2 004")

    def test_trash_moves_the_flick_to_the_pile_beside_the_folder(self, tmp_path):
        world = World(tmp_path)

        world.send("TRASH")

        assert (trash_folder_in(tmp_path) / "2D" / "non_AI" / "alpha one.mp4").is_file()
        assert world.genau.top_block() == ModeHud(video="beta two")

    def test_trash_tells_a_hosted_origenerator_where_the_flick_went(self, tmp_path):
        commands = tmp_path / "origenerator_cmd.txt"
        world = World(tmp_path, WorldSetup(origenerator_commands=commands))

        world.send("TRASH")

        landed = trash_folder_in(tmp_path) / "2D" / "non_AI" / "alpha one.mp4"
        assert commands.read_text(encoding="utf-8").splitlines() == [
            f"TRASH_FILE|{world.flat_dir / 'alpha one.mp4'}|{landed}"]


FILED = "flicks/2D/portrait/AI/origenerator/A_Workflow"


class TestTakingAFlickToTheTrash:
    def test_a_flick_of_todays_layout_lands_in_the_pile_beside_its_folder(self, tmp_path):
        flick = tmp_path / "flicks" / "2D" / "AI" / "flick one.mp4"
        flick.parent.mkdir(parents=True)
        flick.write_bytes(b"flick")

        landed = LibraryFlicks((tmp_path / "flicks" / "2D",)).trash.take(flick)

        assert landed == trash_folder_in(tmp_path) / "2D" / "AI" / "flick one.mp4"
        assert (landed.is_file(), flick.exists()) == (True, False)

    def test_a_flick_filed_in_a_reorganized_library_goes_to_its_trash_with_its_sound(self, tmp_path):
        flick = tmp_path / "items/enhanced" / FILED / "flick one.mp4"
        sound = tmp_path / "audio/non_trash" / FILED / "flick one.mp3"
        for kept in (flick, sound):
            kept.parent.mkdir(parents=True)
            kept.write_bytes(b"kept")

        landed = LibraryFlicks((tmp_path / "items/enhanced/flicks/2D",)).trash.take(flick)

        assert landed == tmp_path / "items/trash" / FILED / "flick one.mp4"
        assert (landed.is_file(), flick.exists()) == (True, False)
        assert (tmp_path / "audio/trash" / FILED / "flick one.mp3").is_file()

    def test_a_flick_of_a_reorganized_library_that_is_already_gone_lands_nowhere(self, tmp_path):
        gone = tmp_path / "items/enhanced" / FILED / "flick one.mp4"

        landed = LibraryFlicks((tmp_path / "items/enhanced/flicks/2D",)).trash.take(gone)

        assert landed is None
        assert not (tmp_path / "metadata").exists()


class TestWhatArrivesInItsFolder:
    def test_under_latest_it_comes_up_after_the_flick_on_screen(self, tmp_path):
        world = World(tmp_path, WorldSetup(latest=True))
        world.genau.set_showing(True)

        (world.flat_dir / "delta four.mp4").write_bytes(b"flick")
        world.looks.tell()
        world.tick()
        world.send("NEXT")

        assert world.genau.top_block().video == "delta four"

    def test_under_shuffle_it_waits_its_turn(self, tmp_path):
        world = World(tmp_path)
        world.genau.set_showing(True)

        (world.flat_dir / "delta four.mp4").write_bytes(b"flick")
        world.looks.tell()
        world.tick()
        world.send("NEXT")

        assert world.genau.top_block().video == "beta two"

    def test_under_latest_nothing_it_does_as_it_draws_looks_at_its_folder(self, tmp_path, monkeypatch):
        world = World(tmp_path, WorldSetup(latest=True))
        world.genau.set_showing(True)
        looks = DiskLooks(monkeypatch, under=world.flicks_folder)

        for _tick in range(5):
            world.tick()

        assert looks.made["scandir"] == 0

    def test_its_folder_is_looked_at_only_while_latest_is_on(self, tmp_path):
        world = World(tmp_path, WorldSetup(latest=True))
        under_latest = world.looks.looking

        world.send("SHUFFLE")

        assert (under_latest, world.looks.looking) == (True, False)

    def test_one_that_came_while_latest_was_off_is_no_arrival(self, tmp_path):
        flicks = LibraryFlicks((tmp_path,), looks_when_told=HandToldLooks())
        flicks.up_next(recent=True, showing=True)
        flicks.up_next(recent=False, showing=True)
        (tmp_path / "delta four.mp4").write_bytes(b"flick")

        assert flicks.up_next(recent=True, showing=True) == []

    def test_a_flick_landing_in_its_folder_is_heard(self, tmp_path):
        (tmp_path / "alpha one.mp4").write_bytes(b"flick")
        looked = threading.Semaphore(0)
        started = []

        def looks_when_told(look, listen):
            started.append(LooksWhenTold(lambda: (look(), looked.release()), listen, apart_s=0))
            return started[0]

        flicks = LibraryFlicks((tmp_path,), looks_when_told=looks_when_told)
        flicks.up_next(recent=True, showing=True)
        looked.acquire()
        try:
            (tmp_path / "delta four.mp4").write_bytes(b"flick")
            looked.acquire()
        finally:
            started[0].stop()

        assert flicks.up_next(recent=True, showing=True) == [tmp_path / "delta four.mp4"]

    def test_without_latest_its_folder_is_not_looked_at_again(self, tmp_path, monkeypatch):
        world = World(tmp_path)
        world.genau.set_showing(True)
        looks = DiskLooks(monkeypatch, under=world.flicks_folder)

        for _tick in range(5):
            world.tick()

        assert looks.made["scandir"] == 0

    def test_while_kino_has_the_window_it_waits_until_genau_has_it_again(self, tmp_path):
        world = World(tmp_path, WorldSetup(latest=True))

        (world.flat_dir / "delta four.mp4").write_bytes(b"flick")
        world.looks.tell()
        world.tick()
        world.send("NEXT")
        moved_on_to_out_of_sight = world.genau.top_block().video
        world.genau.set_showing(True)
        world.tick()
        world.send("NEXT")

        assert (moved_on_to_out_of_sight, world.genau.top_block().video) == (
            "beta two", "delta four")

    def test_with_favorites_only_a_favorite_comes_up_next(self, tmp_path):
        world = World(tmp_path, WorldSetup(latest=True, favorites=("alpha one.mp4", "beta two.mp4"), favorites_only=True))
        world.genau.set_showing(True)

        (world.flat_dir / "delta four.mp4").write_bytes(b"flick")
        world.looks.tell()
        world.tick()
        world.send("NEXT")

        assert world.genau.top_block().video == "alpha one"

    def test_with_landscape_left_out_only_a_portrait_flick_comes_up_next(self, tmp_path):
        world = World(tmp_path, WorldSetup(latest=True, metadata_root=tmp_path / "metadata", turned=(("alpha one.mp4", "portrait"), ("beta two.mp4", "portrait")), geometries=(True, False)))
        world.genau.set_showing(True)

        (world.flat_dir / "delta four.mp4").write_bytes(b"flick")
        world.looks.tell()
        world.tick()
        world.send("NEXT")

        assert world.genau.top_block().video == "alpha one"


class TestAnAiFlicksGeometry:
    def test_with_landscape_left_out_only_the_flicks_the_gallery_calls_portrait_come_up(
            self, tmp_path):
        world = World(tmp_path, WorldSetup(
            kind="AI", geometries=(True, False), turned=(("alpha one.mp4", "portrait"),),
            oriented_in_the_gallery=(("beta two.mp4", "portrait"), ("gamma three.mp4", "landscape"))))

        world.send("NEXT")
        world.send("NEXT")

        assert world.genau.top_block().video == "beta two"


class TestEnhanceds:
    def test_it_keeps_only_the_upscaled_flicks(self, tmp_path):
        world = World(tmp_path, WorldSetup(flicks=("alpha one.mp4", "beta two_topaz.mp4", "gamma three.mp4")))

        assert world.genau.apply_command(genau_enhanced(True)) is True
        world.send("NEXT")

        assert world.genau.top_block().video == "beta two_topaz"

    def test_off_it_brings_every_flick_back_and_keeps_the_one_on_screen(self, tmp_path):
        world = World(tmp_path, WorldSetup(flicks=("alpha one.mp4", "beta two_topaz.mp4", "gamma three.mp4")))
        world.genau.apply_command(genau_enhanced(True))
        world.send("NEXT")

        world.genau.apply_command(genau_enhanced(False))
        assert world.genau.top_block().video == "beta two_topaz"
        world.send("NEXT")

        assert world.genau.top_block().video == "gamma three"


class TestAnAiFlicksFlip:
    def test_it_is_shown_as_the_gallery_keeps_it(self, tmp_path):
        world = World(tmp_path, WorldSetup(kind="AI", flipped=("alpha one.mp4",)))

        world.tick()

        assert world.status()["flipped"] == "1"

    def test_flipping_it_writes_it_no_record(self, tmp_path):
        world = World(tmp_path, WorldSetup(kind="AI"))

        world.send("FLIP_ENDS")

        assert world.status()["flipped"] == "1"
        assert not world.metadata_root.exists()


class TestFavorites:
    def test_an_ai_flicks_favorite_is_kept_in_the_gallery_too(self, tmp_path):
        world = World(tmp_path, WorldSetup(kind="AI", favorites=("beta two.mp4",)))

        world.genau.apply_command(genau_favorites(True))
        world.send("NEXT")

        assert world.genau.top_block().video == "beta two"

    def test_it_keeps_only_the_favorites(self, tmp_path):
        world = World(tmp_path, WorldSetup(favorites=("gamma three.mp4",)))

        assert world.genau.apply_command(genau_favorites(True)) is True
        world.send("NEXT")

        assert world.genau.top_block().video == "gamma three"

    def test_off_it_brings_every_flick_back_and_keeps_the_one_on_screen(self, tmp_path):
        world = World(tmp_path, WorldSetup(favorites=("gamma three.mp4",)))
        world.genau.apply_command(genau_favorites(True))

        world.genau.apply_command(genau_favorites(False))
        assert world.genau.top_block().video == "gamma three"
        world.send("NEXT")

        assert world.genau.top_block().video == "alpha one"

    def test_with_no_favorites_it_holds_the_flick_on_screen_and_says_no_other_is_included(
            self, tmp_path):
        world = World(tmp_path)
        world.send("LOCK_OFF")

        world.genau.apply_command(genau_favorites(True))
        world.tick()

        assert world.genau.top_block().video == "alpha one"
        assert world.status()["locked"] == "1"
        assert world.messages.said == [(no_other_flicks(), MessageLevel.WARNING)]

    def test_it_opens_on_the_favorites_when_the_room_kept_them_on(self, tmp_path):
        world = World(tmp_path, WorldSetup(favorites=("beta two.mp4",), favorites_only=True))

        assert world.genau.top_block() == ModeHud(video="beta two")

    def test_opening_on_the_favorites_with_none_holds_the_first_flick_and_says_so(self, tmp_path):
        world = World(tmp_path, WorldSetup(favorites_only=True))
        world.tick()

        assert world.genau.top_block().video == "alpha one"
        assert world.status()["locked"] == "1"
        assert world.messages.said == [(no_other_flicks(), MessageLevel.WARNING)]

    def test_opening_on_the_favorites_with_none_holds_the_first_flick_turned_as_asked(
            self, tmp_path):
        world = World(tmp_path, WorldSetup(
            favorites_only=True, geometries=(True, False),
            turned=(("alpha one.mp4", "landscape"), ("beta two.mp4", "portrait"))))

        assert world.genau.top_block().video == "beta two"


class TestTurnedAsAsked:
    _TURNED = (("alpha one.mp4", "portrait"), ("beta two.mp4", "landscape"))

    def _world(self, tmp_path, setup: WorldSetup | None = None) -> World:
        return World(tmp_path, replace(setup or WorldSetup(), metadata_root=tmp_path / "metadata", turned=self._TURNED))

    def _shown(self, world: World, steps: int = 3) -> list[str]:
        shown = []
        for _step in range(steps):
            shown.append(world.genau.top_block().video)
            world.send("NEXT")
        return shown

    def test_portrait_only_steps_through_the_portrait_flicks_alone(self, tmp_path):
        world = self._world(tmp_path)

        assert world.genau.apply_command(genau_geometries((True, False))) is True

        assert set(self._shown(world)) == {"alpha one"}

    def test_landscape_only_keeps_the_unmeasured_flicks_too(self, tmp_path):
        world = self._world(tmp_path)

        world.genau.apply_command(genau_geometries((False, True)))

        assert set(self._shown(world, steps=4)) == {"beta two", "gamma three"}

    def test_it_says_which_geometry_it_kept(self, tmp_path):
        world = self._world(tmp_path)

        world.genau.apply_command(genau_geometries((True, False)))

        assert world.messages.said[-1] == ("Portrait only", MessageLevel.NORMAL)

    def test_it_opens_turned_the_way_the_room_left_it(self, tmp_path):
        world = self._world(tmp_path, WorldSetup(geometries=(True, False)))

        assert set(self._shown(world)) == {"alpha one"}

    def test_turning_it_with_favorites_on_reads_each_flicks_record_once(self, tmp_path, monkeypatch):
        the_decode_threads_which_read_a_flip_beside_the_frames = HeldDecodes()
        world = self._world(tmp_path, WorldSetup(
            favorites=("alpha one.mp4", "beta two.mp4"), favorites_only=True,
            start_thread=the_decode_threads_which_read_a_flip_beside_the_frames))
        looks = DiskLooks(monkeypatch, under=tmp_path / "metadata")
        the_decode_threads_which_read_a_flip_beside_the_frames.holding = True

        world.genau.apply_command(genau_geometries((False, True)))

        assert looks.made["open"] == len(WorldSetup().flicks)

    def test_the_favorites_it_keeps_are_the_ones_turned_as_asked(self, tmp_path):
        world = self._world(tmp_path, WorldSetup(favorites=("alpha one.mp4", "beta two.mp4"), favorites_only=True))

        world.genau.apply_command(genau_geometries((False, True)))

        assert set(self._shown(world)) == {"beta two"}


class TestKeepingAShape:
    def test_vr_flicks_play_beside_the_2d_ones_until_one_shape_is_kept(self, tmp_path):
        flat = tmp_path / "flicks" / "2D" / "non_AI"
        vr = tmp_path / "flicks" / "VR"
        for folder, name in ((flat, "alpha one.mp4"), (vr, "beta two_180.mp4")):
            folder.mkdir(parents=True)
            (folder / name).write_bytes(b"flick")
        flicks = LibraryFlicks((tmp_path / "flicks" / "2D",), vr_folders=(vr,))

        def listed() -> set[str]:
            return {flick.name for flick in flicks.listed(recent=False, shuffled=False)}

        assert listed() == {"alpha one.mp4", "beta two_180.mp4"}
        flicks.keep_shapes(False, True)
        assert listed() == {"alpha one.mp4"}
        flicks.keep_shapes(True, False)
        assert listed() == {"beta two_180.mp4"}

    def test_a_shape_kept_when_genau_last_closed_is_kept_from_the_start(self, tmp_path):
        flat = tmp_path / "flicks" / "2D"
        vr = tmp_path / "flicks" / "VR"
        for folder, name in ((flat, "alpha one.mp4"), (vr, "beta two_180.mp4")):
            folder.mkdir(parents=True)
            (folder / name).write_bytes(b"flick")

        flicks = LibraryFlicks((flat,), vr_folders=(vr,), shapes=(False, True))

        assert [flick.name for flick in flicks.listed(recent=False, shuffled=False)] == [
            "beta two_180.mp4"]


class TestWhatTheLibraryPlays:
    @staticmethod
    def _library(tmp_path: Path) -> tuple[Path, dict[str, Path]]:
        items = tmp_path / "items"
        made_by_a_model = "made_up_kind/2D/portrait/AI/origenerator/A_Workflow"
        made_elsewhere = "made_up_kind/2D/portrait/non_AI/external_site/A_Maker"
        filed = {
            "enhanced copy": items / "enhanced" / made_by_a_model / "enhanced one_topaz.mp4",
            "its original": items / "originals" / made_by_a_model / "enhanced one.mp4",
            "never enhanced": items / "originals" / made_by_a_model / "never enhanced.mp4",
            "as made": items / "originals" / made_elsewhere / "as made.mp4",
        }
        for video in filed.values():
            video.parent.mkdir(parents=True, exist_ok=True)
            video.write_bytes(b"made up")
        return items, filed

    def test_it_opens_on_every_flick_an_ai_one_never_enhanced_included_never_one_beside_its_enhanced_copy(
            self, tmp_path):
        items, filed = self._library(tmp_path)
        library = LibraryFlicks((items / "enhanced/made_up_kind/2D", items / "originals/made_up_kind/2D"))

        opening = library.opening(recent=False, shuffled=False)

        assert sorted(opening.flicks) == sorted(
            [filed["enhanced copy"], filed["never enhanced"], filed["as made"]])

    def test_enhanceds_keeps_the_enhanced_copy_and_leaves_out_every_flick_never_enhanced(self, tmp_path):
        items, filed = self._library(tmp_path)
        library = LibraryFlicks((items / "enhanced/made_up_kind/2D", items / "originals/made_up_kind/2D"),
                                enhanced=True)

        assert library.listed(recent=False, shuffled=False) == [filed["enhanced copy"]]


class TestLatest:
    def test_it_lists_strokes_in_the_order_origenerators_all_lists_them_newest_first(self, tmp_path):
        folder = tmp_path / "flicks" / "2D"
        folder.mkdir(parents=True)
        for touched_at, name in enumerate(("made last", "made first", "not in the gallery")):
            (folder / f"{name}.mp4").write_bytes(b"flick")
            os.utime(folder / f"{name}.mp4", (1000 + touched_at, 1000 + touched_at))
        published = tmp_path / "gallery_names.json"
        published.write_text(json.dumps({"made last": "B0000000 000", "made first": "A0000000 000"}),
                             encoding="utf-8")

        listed = LibraryFlicks((folder,), gallery_names=GalleryNames(published)).listed(
            recent=True, shuffled=False)

        assert [flick.stem for flick in listed] == ["made last", "made first", "not in the gallery"]
