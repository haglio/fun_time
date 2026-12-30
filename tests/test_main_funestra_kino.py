from __future__ import annotations

import json
from pathlib import Path

from funestra.channel_manifest import channel_flag
from funestra.funestra import User
from funestra.modes import MessageLevel
from funestra.playback import Playback
from funestra.playback_setup import PlaybackSetup
from funestra.playlist import PlaylistItem, write_playlist
from funestra.testing import FakeEngine

from fun_time.funestra_status import kinos_nav_map_from
from fun_time.media_metadata import recorded_for
from main_funestra.cli import build_parser, kino_on
from main_funestra.clip_nav import ClipNav
from main_funestra.controls import ORIGENERATORS_COLUMN
from main_funestra.kino import Kino, KinoLibrary
from main_funestra.library import LibraryEntry
from main_funestra.mode_memory import ModeMemory, RememberedMode
from main_funestra.snippet_controller import SnippetState


class FakeSource:
    def __init__(self, entries: list[LibraryEntry], version_index=None, metadata_root=None) -> None:
        self.entries = entries
        self.version_index = version_index or {}
        self.metadata_root = metadata_root
        self.gallery = None

    @property
    def records(self) -> dict[Path, dict]:
        return {entry.video: recorded_for(entry.video, self.metadata_root) for entry in self.entries}


class FakeMessages:
    def __init__(self) -> None:
        self.said: list[tuple[str, str]] = []

    def say(self, message: str, *, level) -> None:
        self.said.append((message, level))


def _video(lib: Path, meta: Path, rel: str, comp: str, index: int) -> Path:
    video = lib / rel
    video.parent.mkdir(parents=True, exist_ok=True)
    video.write_bytes(b"x")
    sidecar = (meta / video.relative_to(lib)).with_suffix(".json")
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    sidecar.write_text(json.dumps({
        "clip": {"compilation": comp, "index": index, "source": f"scene {index}", "performer": "Jane Doe"},
    }), encoding="utf-8")
    return video


class World:
    def __init__(self, tmp_path: Path, *, remembered: RememberedMode | None = None,
                 scripted: bool = True, fun_times_list: tuple[str, ...] = ("first", "second")) -> None:
        lib, meta = tmp_path / "videos", tmp_path / "metadata"
        self.first = _video(lib, meta, "w/Jane Doe - Scene One.mp4", "Vol6", 1)
        self.second = _video(lib, meta, "w/Ann Bly - Scene Two.mp4", "Vol6", 2)
        self.scripts = {}
        if scripted:
            for video in (self.first, self.second):
                script = video.with_suffix(".funscript")
                script.write_text('{"actions": [{"at": 0, "pos": 100}, {"at": 1000, "pos": 0}, '
                                  '{"at": 2000, "pos": 100}, {"at": 3000, "pos": 0}, {"at": 4000, "pos": 100}]}',
                                  encoding="utf-8")
                self.scripts[video] = script
        entries = [LibraryEntry(video, self.scripts.get(video), 1) for video in (self.first, self.second)]
        self.source = FakeSource(entries, metadata_root=meta)
        self.engine = FakeEngine(duration_ms=60_000.0)
        self.playback = Playback([getattr(self, name) for name in fun_times_list], engine=self.engine,
                                 setup=PlaybackSetup(locked=True,
                                                     funscripts=dict(self.scripts)))
        self.memory = ModeMemory(tmp_path / "main_player_mode.txt")
        self.messages = FakeMessages()
        self.resolved: list[list[PlaylistItem]] = [[PlaylistItem(self.second), PlaylistItem(self.first)]]
        library = KinoLibrary(
            source=self.source, clip_nav=ClipNav.of(self.source.records),
            resolve_playlist=lambda: self.resolved[-1])
        self.kino = Kino(
            self.playback, library=library, messages=self.messages, memory=self.memory,
            remembered=remembered or RememberedMode())


def test_kino_is_a_thing_a_funestra_runs(tmp_path):
    assert isinstance(World(tmp_path).kino, User)


class TestItsVerbs:
    def test_a_snippet_gesture_marks_the_playback_where_the_playhead_is(self, tmp_path):
        world = World(tmp_path)
        world.engine.position_ms = 2_500.0

        assert world.kino.apply_command("RECORD_TAP") is True

        assert world.playback.mark == 2_500
        assert world.kino.status_fields()["snippet_state"] == str(SnippetState.RECORDING)

    def test_a_second_tap_hands_the_playback_the_range_snapped_to_the_script(self, tmp_path):
        world = World(tmp_path)
        world.engine.position_ms = 2_500.0
        world.kino.apply_command("RECORD_TAP")
        world.engine.position_ms = 3_500.0

        world.kino.apply_command("RECORD_TAP")

        assert world.playback.ab_loop == (2_000, 4_000)
        assert world.engine.ab_loop == (2_000, 4_000)
        fields = world.kino.status_fields()
        assert (fields["snippet_state"], fields["snippet_in_ms"], fields["snippet_out_ms"]) == (
            str(SnippetState.REPEATING), "2000", "4000")

    def test_a_funestras_own_verb_is_refused_so_the_funestra_answers_it(self, tmp_path):
        world = World(tmp_path)

        assert world.kino.apply_command("NEXT") is False
        assert world.playback.index == 0

    def test_the_other_version_is_the_librarys_to_name(self, tmp_path):
        world = World(tmp_path)
        upscale = world.first.with_name("Jane Doe - Scene One_topaz.mp4")
        upscale.write_bytes(b"x")
        family = [PlaylistItem(world.first), PlaylistItem(upscale)]
        world.source.version_index = {world.first: family, upscale: family}
        world = World(tmp_path)
        world.source.version_index = {world.first: family, upscale: family}
        library = KinoLibrary(
            source=world.source, clip_nav=ClipNav.of({world.first: {}}), resolve_playlist=list)
        kino = Kino(world.playback, library=library, messages=world.messages,
                    memory=world.memory, remembered=RememberedMode())

        assert kino.apply_command("CYCLE_VERSION") is True

        assert world.playback.showing == upscale
        assert kino.status_fields()["other_versions"] == "1"

    def test_reload_playlist_reads_the_list_through_the_library(self, tmp_path):
        world = World(tmp_path)

        assert world.kino.apply_command("RELOAD_PLAYLIST") is True

        assert world.playback.playlist == [world.second, world.first]
        assert world.playback.current_video == world.first

    def test_the_column_origenerator_wrote_is_looped_until_it_shows_another(self, tmp_path):
        world = World(tmp_path)
        flick, elsewhere = tmp_path / "flick one.mp4", tmp_path / "image two.png"
        column, another = tmp_path / "column.txt", tmp_path / "another column.txt"
        write_playlist(column, [PlaylistItem(world.first), PlaylistItem(flick, in_genau=True)])
        write_playlist(another, [PlaylistItem(elsewhere)])

        world.kino.apply_command(f"{ORIGENERATORS_COLUMN} {column}")
        world.kino.apply_command("PLAY_FAMILY")
        looping = (world.playback.playlist, world.kino.status_fields()["loop"])
        world.kino.apply_command(f"{ORIGENERATORS_COLUMN} {another}")

        assert looping == ([world.first, flick], "action")
        assert (world.playback.playlist, world.kino.status_fields()["loop"]) == (
            [world.second, world.first], "")

    def test_leaving_a_compilation_takes_up_the_list_fun_time_wrote(self, tmp_path):
        world = World(tmp_path)
        world.kino.apply_command("PLAY_COMPILATION")
        elsewhere = tmp_path / "videos" / "x" / "Jane Doe - Scene Three.mp4"
        world.resolved.append([PlaylistItem(world.first), PlaylistItem(elsewhere)])

        assert world.kino.apply_command("END_COMPILATION") is True

        assert world.playback.playlist == [world.first, elsewhere]
        assert world.kino.status_fields()["compilation"] == ""


class TestItsPassEachFrame:
    def test_each_frame_tells_the_memory_the_mode_however_it_was_moved(self, tmp_path):
        world = World(tmp_path)
        world.kino.apply_command("PLAY_COMPILATION")

        world.kino.tick()

        assert ModeMemory(tmp_path / "main_player_mode.txt").read().compilation == "Vol6"

    def test_a_mark_that_reaches_the_end_of_the_item_closes_into_a_running_snippet(self, tmp_path):
        world = World(tmp_path, scripted=False)
        world.engine.position_ms = 59_000.0
        world.kino.apply_command("RECORD_DOWN")
        world.engine.position_ms = 59_950.0

        world.kino.tick()

        assert world.playback.ab_loop == (59_000, 59_950)
        assert world.engine.seeks[-1] == 59_000

    def test_a_paused_playback_is_left_marking(self, tmp_path):
        world = World(tmp_path, scripted=False)
        world.engine.position_ms = 59_000.0
        world.kino.apply_command("RECORD_DOWN")
        world.playback.set_paused(True)
        world.engine.position_ms = 59_950.0

        world.kino.tick()

        assert world.playback.ab_loop is None
        assert world.playback.mark == 59_000

    def test_an_item_opened_on_the_playback_starts_with_no_snippet(self, tmp_path):
        world = World(tmp_path)
        world.kino.apply_command("SET_SNIPPET 2000 4000")

        world.playback.step(1)
        world.kino.tick()

        assert world.kino.status_fields()["snippet_state"] == str(SnippetState.NORMAL)
        assert world.playback.ab_loop is None

    def test_the_same_item_opened_again_starts_with_no_snippet_too(self, tmp_path):
        world = World(tmp_path)
        world.kino.apply_command("SET_SNIPPET 2000 4000")

        world.playback.play_file(world.first)

        assert world.kino.status_fields()["snippet_state"] == str(SnippetState.NORMAL)


class TestWhatItSays:
    def test_the_main_hud_leads_with_the_videos_name_and_the_place_in_the_list(self, tmp_path):
        world = World(tmp_path)

        hud = world.kino.top_block()

        assert hud.video == "Jane Doe - Scene One"
        assert (hud.position, hud.total) == (1, 2)

    def test_the_main_hud_counts_the_list_without_copying_it(self, tmp_path, monkeypatch):
        world = World(tmp_path)
        copies = []
        monkeypatch.setattr(type(world.playback), "playlist",
                            property(lambda playback: copies.append(1) or []))

        hud = world.kino.top_block()

        assert (hud.total, copies) == (2, [])

    def test_the_status_carries_the_videos_place_in_the_library(self, tmp_path):
        world = World(tmp_path)

        fields = world.kino.status_fields()

        assert kinos_nav_map_from(fields["nav_map"]).row == (world.first, world.second)
        assert fields["compilation"] == ""

    def test_a_remembered_compilation_is_re_entered_around_its_video(self, tmp_path):
        world = World(tmp_path, remembered=RememberedMode(
            compilation="Vol6", video=str(World(tmp_path).second)))

        assert world.kino.status_fields()["compilation"] == "Vol6"
        assert world.playback.current_video == world.second

    def test_it_comes_back_around_its_video_even_when_fun_times_list_lacks_that_video(self, tmp_path):
        world = World(tmp_path, fun_times_list=("first",), remembered=RememberedMode(
            compilation="Vol6", video=str(World(tmp_path).second)))

        assert world.kino.status_fields()["compilation"] == "Vol6"
        assert world.playback.current_video == world.second


class TestWhatItsNavMapShows:
    def test_the_status_names_the_video_coming_next(self, tmp_path):
        world = World(tmp_path)

        assert world.kino.status_fields()["coming"] == str(world.second)

    def test_the_status_carries_the_videos_compilation_as_the_maps_row(self, tmp_path):
        world = World(tmp_path)

        shown = kinos_nav_map_from(world.kino.status_fields()["nav_map"])

        assert (shown.row, shown.at) == ((world.first, world.second), 0)

    def test_the_status_says_which_of_the_maps_loops_holds_the_list(self, tmp_path):
        world = World(tmp_path)
        before = world.kino.status_fields()["loop"]

        world.kino.apply_command("PLAY_COMPILATION")

        assert (before, world.kino.status_fields()["loop"]) == ("", "seed")

    def test_the_status_counts_the_other_versions_of_the_video(self, tmp_path):
        world = World(tmp_path)
        upscale = world.first.with_name("Jane Doe - Scene One_topaz.mp4")
        upscale.write_bytes(b"x")
        family = [PlaylistItem(world.first), PlaylistItem(upscale)]
        world.source.version_index = {world.first: family, upscale: family}
        library = KinoLibrary(source=world.source, clip_nav=ClipNav.of({world.first: {}}),
                              resolve_playlist=list)
        kino = Kino(world.playback, library=library, messages=world.messages,
                    memory=world.memory, remembered=RememberedMode())

        assert kino.status_fields()["other_versions"] == "1"


class TestKinoOnTheLibrary:
    def _args(self, tmp_path):
        return build_parser({}).parse_args([
            channel_flag("playlist"), str(tmp_path / "main_player_playlist.tsv"),
            "--state-dir", str(tmp_path), channel_flag("notice"), str(tmp_path / "notice.json")])

    def test_its_video_navigation_is_the_librarys_own_videos(self, tmp_path):
        world = World(tmp_path)

        made = kino_on(self._args(tmp_path), source=world.source, memory=world.memory)

        assert made.keywords["library"].clip_nav.compilation_playlist(world.first) == [world.first, world.second]

    def test_its_videos_wear_the_names_the_hosted_origenerator_publishes(self, tmp_path):
        world = World(tmp_path)
        published = tmp_path / "gallery_names.json"
        published.write_text(json.dumps({world.first.stem.lower(): "3FA9C0D2 004"}),
                             encoding="utf-8")
        args = build_parser({}).parse_args([
            channel_flag("playlist"), str(tmp_path / "main_player_playlist.tsv"), "--state-dir", str(tmp_path),
            "--gallery-names-file", str(published)])

        kino = kino_on(args, source=world.source, memory=world.memory)(world.playback)

        assert kino.top_block().video == "3FA9C0D2 004"

    def test_it_reads_and_tells_through_the_files_the_main_funestra_was_given(self, tmp_path):
        world = World(tmp_path)
        (tmp_path / "main_player_playlist.tsv").write_text(f"{world.second}\n", encoding="utf-8")

        made = kino_on(self._args(tmp_path), source=world.source, memory=world.memory)
        made.keywords["messages"].say("a notice", level=MessageLevel.NORMAL)

        assert made.keywords["library"].source is world.source
        assert made.keywords["memory"] is world.memory
        assert made.keywords["remembered"] == world.memory.read()
        assert made.keywords["library"].resolve_playlist() == [PlaylistItem(world.second)]
        assert "message=a notice" in (tmp_path / "notice.json").read_text(encoding="utf-8")
