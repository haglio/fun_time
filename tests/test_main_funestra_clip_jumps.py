from __future__ import annotations

import json
from pathlib import Path

from funestra.modes import MessageLevel
from funestra.playlist import PlaylistItem

from fun_time.media_metadata import recorded_for
from main_funestra.clip_jumps import ClipJumps
from main_funestra.clip_nav import ClipNav
from tests.clip_records import ClipRecord
from tests.main_funestra_fakes import PlaylistMovesWithRestartsCounted


def _built(videos, metadata_root) -> ClipNav:
    return ClipNav.of({video: recorded_for(video, metadata_root) for video in videos})


def _clip(lib: Path, meta: Path, rel: str, record: ClipRecord) -> Path:
    video = lib / rel
    video.parent.mkdir(parents=True, exist_ok=True)
    video.write_bytes(b"x")
    sidecar = (meta / video.relative_to(lib)).with_suffix(".json")
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    sidecar.write_text(json.dumps({"clip": record.recorded()}), encoding="utf-8")
    return video


class FakePlayback(PlaylistMovesWithRestartsCounted):
    def __init__(self, current: Path, playlist=None) -> None:
        super().__init__(current, [item.path for item in (playlist or [PlaylistItem(current)])])
        self.played: list[tuple[Path, Path | None]] = []

    def play_file(self, video, funscript=None) -> None:
        self.played.append((video, funscript))
        self.current_video = video


class FakeMessages:
    def __init__(self) -> None:
        self.said: list[tuple[str, str]] = []

    def say(self, message: str, *, level: str) -> bool:
        self.said.append((message, level))
        return True


def _world(tmp_path: Path):
    lib, meta = tmp_path / "videos" / "videos", tmp_path / "videos" / "metadata"
    first = _clip(lib, meta, "w/Jane Doe - Scene Two.mp4", ClipRecord("Vol6", 1, "Scene Two", "Jane Doe"))
    second = _clip(lib, meta, "w/Ann Bly - Alpha Scene 2.mp4", ClipRecord("Vol6", 9, "Alpha Scene 2", "Ann Bly"))
    scene = lib / "other" / "Alpha Scene 2 - Ann Bly 1080p.mp4"
    scene.parent.mkdir(parents=True, exist_ok=True)
    scene.write_bytes(b"x")
    nav = _built([first, second, scene], meta)
    return nav, first, second, scene


def _jumps(nav, current: Path, funscripts=None, playlist=None):
    playback = FakePlayback(current, playlist)
    messages = FakeMessages()
    return ClipJumps(nav, playback, funscripts or {}, messages), playback, messages


class CountingNav:
    def __init__(self, real) -> None:
        self._real = real
        self.walks: list[tuple[str, Path]] = []

    def _walk_the_library(self, name: str, video: Path):
        self.walks.append((name, video))
        return getattr(self._real, name)(video)

    def compilation_of(self, video):
        return self._walk_the_library("compilation_of", video)

    def full_vid_of(self, video):
        return self._walk_the_library("full_vid_of", video)

    def clip_of(self, video):
        return self._walk_the_library("clip_of", video)

    def compilation_playlist(self, video):
        return self._walk_the_library("compilation_playlist", video)

    def clips_of(self, video):
        return self._walk_the_library("clips_of", video)


class TestResume:
    def test_the_remembered_volume_is_rebuilt_around_the_remembered_clip(self, tmp_path):
        nav, first, second, scene = _world(tmp_path)
        jumps, session, _messages = _jumps(nav, scene, playlist=[PlaylistItem(scene)])

        jumps.resume("Vol6", second)

        assert jumps.compilation == "Vol6"
        assert session.played == [(second, None)]
        assert [video for video, _fs in session.replaced[-1]] == [first, second]

    def test_a_pair_from_before_the_library_was_rebuilt_is_dropped_not_resumed(self, tmp_path):
        nav, _first, second, scene = _world(tmp_path)
        jumps, session, _messages = _jumps(nav, scene)

        jumps.resume("Vol10", second)

        assert jumps.compilation == ""
        assert session.replaced == []
        assert session.played == []

    def test_nothing_remembered_resumes_to_nothing(self, tmp_path):
        nav, _first, second, scene = _world(tmp_path)
        jumps, session, _messages = _jumps(nav, scene)

        jumps.resume("", second)
        jumps.resume("Vol6", None)

        assert jumps.compilation == ""
        assert session.replaced == []

    def test_a_remembered_non_clip_resumes_to_nothing(self, tmp_path):
        nav, _first, _second, scene = _world(tmp_path)
        jumps, session, _messages = _jumps(nav, scene)

        jumps.resume("Vol6", scene)

        assert jumps.compilation == ""
        assert session.replaced == []


class TestEndCompilation:
    def test_the_video_on_screen_keeps_playing(self, tmp_path):
        nav, _first, second, scene = _world(tmp_path)
        jumps, session, _messages = _jumps(nav, second)
        jumps.play_compilation()
        browse = [PlaylistItem(second), PlaylistItem(scene)]

        jumps.end_compilation(browse)

        assert jumps.compilation == ""
        assert session.replaced[-1] == browse
        assert session.restarts == 0

    def test_a_clip_the_main_list_dropped_for_its_bigger_version_is_kept_anyway(self, tmp_path):
        nav, _first, second, scene = _world(tmp_path)
        lib, meta = tmp_path / "videos" / "videos", tmp_path / "videos" / "metadata"
        bigger_version = _clip(lib, meta, "w/Ann Bly - Alpha Scene 2_apo8_iris2.mp4",
                               ClipRecord("Vol6", 9, "Alpha Scene 2", "Ann Bly"))
        bigger_version.write_bytes(b"x" * 400)
        jumps, session, _messages = _jumps(nav, second)
        jumps.play_compilation()
        one_version_per_family = [PlaylistItem(bigger_version), PlaylistItem(scene)]

        jumps.end_compilation(one_version_per_family)

        assert session.replaced[-1] == [(second, None), (bigger_version, None), (scene, None)]
        assert session.restarts == 0

    def test_outside_a_compilation_it_does_nothing(self, tmp_path):
        nav, _first, _second, scene = _world(tmp_path)
        jumps, session, _messages = _jumps(nav, scene)

        jumps.end_compilation([PlaylistItem(scene)])

        assert session.replaced == []


class TestPlayCompilation:
    def test_swaps_the_playlist_for_the_volume_in_order(self, tmp_path):
        nav, first, second, _scene = _world(tmp_path)
        jumps, session, messages = _jumps(nav, second)

        jumps.play_compilation()

        assert [video for video, _fs in session.replaced[0]] == [first, second]
        assert messages.said == [("compilation: 2 clips", MessageLevel.NORMAL)]

    def test_remembers_which_compilation_is_holding_the_playlist(self, tmp_path):
        nav, _first, second, _scene = _world(tmp_path)
        jumps, _session, _messages = _jumps(nav, second)

        assert jumps.compilation == ""
        jumps.play_compilation()
        assert jumps.compilation == "Vol6"

    def test_a_non_clip_says_so_and_leaves_the_playlist_alone(self, tmp_path):
        nav, _first, _second, scene = _world(tmp_path)
        jumps, session, messages = _jumps(nav, scene)

        jumps.play_compilation()

        assert session.replaced == []
        assert messages.said == [("not a compilation clip", MessageLevel.WARNING)]
        assert jumps.compilation == ""

    def test_leaving_forgets_it(self, tmp_path):
        nav, _first, second, _scene = _world(tmp_path)
        jumps, _session, _messages = _jumps(nav, second)
        jumps.play_compilation()

        jumps.leave_compilation()

        assert jumps.compilation == ""


class TestSingleVideoJumps:
    def test_full_vid_plays_the_scene_the_clip_came_from(self, tmp_path):
        nav, _first, second, scene = _world(tmp_path)
        script = tmp_path / "scene.funscript"
        jumps, session, messages = _jumps(nav, second, {scene: script})

        jumps.play_full_vid()

        assert session.played == [(scene, script)]
        assert messages.said == [("full video", MessageLevel.NORMAL)]

    def test_clip_jump_plays_the_clip_carved_from_the_scene(self, tmp_path):
        nav, _first, second, scene = _world(tmp_path)
        jumps, session, messages = _jumps(nav, scene)

        jumps.play_clip_jump()

        assert session.played == [(second, None)]
        assert messages.said == [("clip jump", MessageLevel.NORMAL)]

    def test_a_miss_is_said_as_a_warning_never_the_error_red(self, tmp_path):
        nav, first, _second, _scene = _world(tmp_path)
        jumps, session, messages = _jumps(nav, first)

        jumps.play_full_vid()

        assert session.played == []
        assert messages.said == [("full video not available", MessageLevel.WARNING)]

    def test_a_jump_to_one_video_keeps_the_volumes_list_and_name(self, tmp_path):
        nav, _first, second, _scene = _world(tmp_path)
        jumps, session, _messages = _jumps(nav, second)
        jumps.play_compilation()
        the_volumes_list = session.replaced[-1]

        jumps.play_full_vid()
        jumps.play_clip_jump()

        assert session.replaced[-1] is the_volumes_list
        assert jumps.compilation == "Vol6"


class TestTheNavMap:
    def test_the_map_of_the_video_on_screen_is_walked_once_however_often_it_is_asked(self, tmp_path):
        nav, first, second, scene = _world(tmp_path)
        counting = CountingNav(nav)
        jumps, _session, _messages = _jumps(counting, second)

        for _ in range(5):
            shown = jumps.nav_map

        assert (shown.row, shown.at, shown.column) == ((first, second), 1, (scene,))
        assert [video for name, video in counting.walks if name == "compilation_playlist"] == [second]


class TestTheLoops:
    def test_the_compilation_is_the_rows_loop(self, tmp_path):
        nav, _first, second, _scene = _world(tmp_path)
        jumps, _session, _messages = _jumps(nav, second)

        jumps.play_compilation()

        assert jumps.loop == "seed"

    def test_the_full_video_and_its_clips_are_the_columns_loop(self, tmp_path):
        nav, _first, second, scene = _world(tmp_path)
        jumps, session, _messages = _jumps(nav, second)

        jumps.play_family()

        assert [video for video, _fs in session.replaced[-1]] == [scene, second]
        assert (jumps.loop, jumps.compilation) == ("action", "")

    def test_a_video_with_no_clips_and_no_full_video_has_no_column_to_loop(self, tmp_path):
        nav, first, _second, _scene = _world(tmp_path)
        jumps, session, messages = _jumps(nav, first)

        jumps.play_family()

        assert (session.replaced, jumps.loop) == ([], "")
        assert messages.said == [("no full video or clips from it", MessageLevel.WARNING)]

    def test_ending_the_loop_ends_the_columns_loop_too(self, tmp_path):
        nav, _first, second, scene = _world(tmp_path)
        jumps, session, _messages = _jumps(nav, second)
        jumps.play_family()

        jumps.end_compilation([PlaylistItem(scene)])

        assert jumps.loop == ""
        assert [video for video, _fs in session.replaced[-1]] == [second, scene]

    def test_the_rows_loop_takes_over_from_the_columns(self, tmp_path):
        nav, _first, second, _scene = _world(tmp_path)
        jumps, _session, _messages = _jumps(nav, second)
        jumps.play_family()

        jumps.play_compilation()

        assert jumps.loop == "seed"

    def test_a_remembered_column_loop_is_rebuilt_around_the_remembered_video(self, tmp_path):
        nav, _first, second, scene = _world(tmp_path)
        jumps, session, _messages = _jumps(nav, scene, playlist=[PlaylistItem(scene)])

        jumps.resume_family(str(scene), second)

        assert jumps.loop == "action"
        assert session.played == [(second, None)]
        assert [video for video, _fs in session.replaced[-1]] == [scene, second]


class TestTheNavMapThroughTheColumnsLoop:
    def test_on_the_full_video_the_map_is_built_around_the_full_video_and_its_clips(self, tmp_path):
        nav, _first, second, scene = _world(tmp_path)
        jumps, session, _messages = _jumps(nav, second)
        jumps.play_family()

        session.current_video = scene
        shown = jumps.nav_map

        assert (shown.row, shown.at, shown.column, shown.full) == ((scene,), 0, (second,), None)

    def test_back_on_the_clip_the_map_is_built_around_the_clip_again(self, tmp_path):
        nav, first, second, scene = _world(tmp_path)
        jumps, session, _messages = _jumps(nav, second)
        jumps.play_family()
        session.current_video = scene
        assert jumps.nav_map.row == (scene,)

        session.current_video = second
        shown = jumps.nav_map

        assert (shown.row, shown.at, shown.column, shown.full) == ((first, second), 1, (scene,), scene)


AN_IMAGE, ITS_VIDEO = Path("C:/made/up/image one.png"), Path("C:/made/up/video one.mp4")
ITS_FLICK, ANOTHER_IMAGE = Path("C:/made/up/flick one.mp4"), Path("C:/made/up/image two.png")

ORIGENERATORS_COLUMN = [
    PlaylistItem(AN_IMAGE), PlaylistItem(ITS_VIDEO, Path("C:/made/up/video one.funscript")),
    PlaylistItem(ITS_FLICK, in_genau=True)]


class TestTheColumnOrigeneratorShows:
    def _looping(self, tmp_path, current=ITS_VIDEO):
        jumps, playback, messages = _jumps(_world(tmp_path)[0], current)
        jumps.take_origenerators_column(ORIGENERATORS_COLUMN, [])
        jumps.play_family()
        return jumps, playback, messages

    def test_the_loop_pressed_on_an_item_of_it_plays_all_of_it_its_flicks_in_genau(self, tmp_path):
        jumps, playback, _messages = self._looping(tmp_path)

        assert (playback.replaced, jumps.loop) == ([ORIGENERATORS_COLUMN], "action")

    def test_a_video_of_the_library_keeps_its_own_column(self, tmp_path):
        nav, _first, second, scene = _world(tmp_path)
        jumps, playback, _messages = _jumps(nav, second)
        jumps.take_origenerators_column(ORIGENERATORS_COLUMN, [])

        jumps.play_family()

        assert playback.playlist == [scene, second]

    def test_ending_the_loop_on_its_flick_leaves_the_flick_genaus(self, tmp_path):
        jumps, playback, _messages = self._looping(tmp_path, current=ITS_FLICK)

        jumps.end_compilation([PlaylistItem(ANOTHER_IMAGE)])

        assert playback.replaced[-1] == [PlaylistItem(ITS_FLICK, in_genau=True), PlaylistItem(ANOTHER_IMAGE)]

    def test_another_items_column_ends_the_loop(self, tmp_path):
        jumps, playback, _messages = self._looping(tmp_path)

        jumps.take_origenerators_column([PlaylistItem(ANOTHER_IMAGE)], [PlaylistItem(ANOTHER_IMAGE)])

        assert jumps.loop == ""
        assert playback.playlist == [ITS_VIDEO, ANOTHER_IMAGE]

    def test_the_same_column_shown_again_goes_on_looping_with_what_it_has_now(self, tmp_path):
        jumps, playback, _messages = self._looping(tmp_path)
        grown = [*ORIGENERATORS_COLUMN, PlaylistItem(Path("C:/made/up/video two.mp4"))]

        jumps.take_origenerators_column(grown, [PlaylistItem(ANOTHER_IMAGE)])

        assert (playback.replaced[-1], jumps.loop) == (grown, "action")

    def test_the_same_column_handed_over_from_another_of_its_items_goes_on_looping(self, tmp_path):
        jumps, playback, _messages = self._looping(tmp_path)
        from_the_flick = [*ORIGENERATORS_COLUMN[2:], *ORIGENERATORS_COLUMN[:2]]

        jumps.take_origenerators_column(from_the_flick, [PlaylistItem(ANOTHER_IMAGE)])

        assert (playback.replaced[-1], jumps.loop) == (from_the_flick, "action")

    def test_a_column_shown_leaves_a_loop_of_the_librarys_own_videos_alone(self, tmp_path):
        nav, _first, second, scene = _world(tmp_path)
        jumps, playback, _messages = _jumps(nav, second)
        jumps.play_family()

        jumps.take_origenerators_column(ORIGENERATORS_COLUMN, [PlaylistItem(ANOTHER_IMAGE)])

        assert (playback.playlist, jumps.loop) == ([scene, second], "action")
