from __future__ import annotations

from pathlib import Path

from main_funestra.nav_map import KinoNavMap
from main_funestra.snippet_controller import SnippetState
from main_funestra.status import LibraryStatus, status_fields

WHAT_THE_MAIN_HUDS_NAV_MAP_IS_DRAWN_FROM = (
    "compilation", "other_versions", "nav_map", "loop", "coming")


class StubSnippet:
    def __init__(self, state: SnippetState = SnippetState.NORMAL, bounds=None) -> None:
        self.state = state
        self.bounds = bounds


class TestStatusFields:
    def test_key_order_is_the_published_file_order(self):
        assert list(status_fields(StubSnippet())) == [
            "snippet_state", "snippet_in_ms", "snippet_out_ms",
            *WHAT_THE_MAIN_HUDS_NAV_MAP_IS_DRAWN_FROM,
        ]

    def test_a_running_snippet_publishes_the_range_a_restart_hands_back(self):
        fields = status_fields(StubSnippet(SnippetState.REPEATING, (2000, 4000)))

        assert fields["snippet_state"] == "repeating"
        assert (fields["snippet_in_ms"], fields["snippet_out_ms"]) == ("2000", "4000")

    def test_no_loop_publishes_an_empty_range(self):
        fields = status_fields(StubSnippet())

        assert fields["snippet_state"] == "normal"
        assert (fields["snippet_in_ms"], fields["snippet_out_ms"]) == ("0", "0")

    def test_a_mark_in_progress_is_said_without_a_range(self):
        fields = status_fields(StubSnippet(SnippetState.RECORDING))

        assert fields["snippet_state"] == "recording"
        assert (fields["snippet_in_ms"], fields["snippet_out_ms"]) == ("0", "0")

    def test_what_kino_knows_of_the_video_is_published_for_the_main_huds_nav_map(self):
        clip, full = Path("C:/made/up/clip.mp4"), Path("C:/made/up/full.mp4")
        only_kino_knows = LibraryStatus(compilation="Vol 3", other_versions=2,
                                        nav_map=KinoNavMap(row=(clip,), column=(full,)),
                                        loop="seed", coming=full)

        fields = status_fields(StubSnippet(), only_kino_knows)

        assert [fields[key] for key in WHAT_THE_MAIN_HUDS_NAV_MAP_IS_DRAWN_FROM] == [
            "Vol 3", "2", KinoNavMap(row=(clip,), column=(full,)).text(), "seed", str(full)]

    def test_told_nothing_by_kino_the_file_leaves_the_map_empty(self):
        untold = status_fields(StubSnippet())

        assert [untold[key] for key in WHAT_THE_MAIN_HUDS_NAV_MAP_IS_DRAWN_FROM] == [
            "", "0", KinoNavMap().text(), "", ""]
