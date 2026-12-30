from __future__ import annotations

import pytest
from funestra.funestra_verbs import RELOAD_PLAYLIST

from main_funestra.controls import VERBS, KinoControls, apply_command
from main_funestra.snippet_verbs import (
    RECORD_DOWN,
    RECORD_TAP,
    RECORD_UP,
    SET_SNIPPET,
    SNIPPET_CANCEL,
)


class Spy:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def __getattr__(self, name: str):
        def record(*args):
            self.calls.append((name, *args))
        return record


class SpyPlayback:
    position_ms = 2_500.5


def _controls(**over) -> tuple[KinoControls, dict[str, Spy]]:
    spies = {name: Spy() for name in ("snippet", "versions", "modes", "jumps")}
    reloaded: list[int] = []
    controls = KinoControls(**{
        "playback": SpyPlayback(), "reload_playlist": lambda: reloaded.append(1), **spies, **over})
    spies["reloaded"] = reloaded
    return controls, spies


class TestTheSnippetGestures:
    def test_each_gesture_is_marked_where_the_playhead_is(self):
        controls, spies = _controls()

        for verb in (RECORD_DOWN, RECORD_UP, RECORD_TAP):
            assert apply_command(verb, controls) is True

        assert spies["snippet"].calls == [
            ("record_down", 2500), ("record_up", 2500), ("record_tap", 2500)]

    @pytest.mark.parametrize(("paused", "marked"), [(False, 2000), (True, 2500)])
    def test_each_gesture_is_marked_where_the_playhead_was_when_r_was_pressed(self, paused, marked):
        class PlayingAtTwiceTheSpeed(SpyPlayback):
            is_paused = paused
            speed = 2.0

        controls, spies = _controls(playback=PlayingAtTwiceTheSpeed(), clock=lambda: 100.25)

        for verb in (RECORD_DOWN, RECORD_UP, RECORD_TAP):
            apply_command(f"{verb} 100.0", controls)

        assert spies["snippet"].calls == [
            ("record_down", marked), ("record_up", marked), ("record_tap", marked)]

    def test_a_press_time_no_clock_here_can_place_marks_the_playhead_as_it_is(self):
        class Playing(SpyPlayback):
            is_paused = False
            speed = 1.0

        controls, spies = _controls(playback=Playing(), clock=lambda: 100.0)

        apply_command(f"{RECORD_DOWN} 9000.0", controls)
        apply_command(f"{RECORD_UP} 100.5", controls)

        assert spies["snippet"].calls == [("record_down", 2500), ("record_up", 2500)]

    def test_cancelling_reaches_the_snippet(self):
        controls, spies = _controls()

        assert apply_command(SNIPPET_CANCEL, controls) is True

        assert spies["snippet"].calls == [("cancel",)]

    def test_set_snippet_puts_a_range_back_without_replaying_the_gesture(self):
        controls, spies = _controls()

        assert apply_command(f"{SET_SNIPPET} 2000 4000", controls) is True

        assert spies["snippet"].calls == [("restore", 2000, 4000)]

    @pytest.mark.parametrize("value", ["", "2000", "2000 later"])
    def test_a_range_it_cannot_read_leaves_the_snippet_alone(self, value):
        controls, spies = _controls()

        assert apply_command(f"{SET_SNIPPET} {value}".strip(), controls) is False

        assert spies["snippet"].calls == []


class TestTheVersions:
    def test_the_two_verbs_walk_the_family_either_way(self):
        controls, spies = _controls()

        assert apply_command("CYCLE_VERSION", controls) is True
        assert apply_command("CYCLE_VERSION_BACK", controls) is True

        assert spies["versions"].calls == [("cycle", 1), ("cycle", -1)]


class TestTheLibrary:
    def test_the_length_is_fun_times_to_name_and_walk(self):
        controls, _spies = _controls()

        assert apply_command("SET_LENGTH_MODE clips", controls) is False
        assert apply_command("TOGGLE_LENGTH_MODE", controls) is False

    def test_end_compilation_goes_back_to_the_main_list(self):
        controls, spies = _controls()

        assert apply_command("END_COMPILATION", controls) is True

        assert spies["modes"].calls == [("end_compilation",)]

    def test_the_four_ways_into_another_slice_of_the_library(self):
        controls, spies = _controls()

        for verb in ("PLAY_COMPILATION", "PLAY_FAMILY", "PLAY_FULL_VID", "PLAY_CLIP_JUMP"):
            assert apply_command(verb, controls) is True

        assert spies["jumps"].calls == [("play_compilation",), ("play_family",), ("play_full_vid",),
                                        ("play_clip_jump",)]

    def test_the_funscript_moves_are_the_funestras_own_so_kino_leaves_them_to_it(self):
        controls, _spies = _controls()

        assert apply_command("JUMP_TO_FUNSCRIPT", controls) is False
        assert apply_command("NEXT_FUNSCRIPTED", controls) is False

    def test_reload_playlist_reads_the_list_through_the_library(self):
        controls, spies = _controls()

        assert apply_command(RELOAD_PLAYLIST, controls) is True

        assert spies["reloaded"] == [1]


ACCEPTED_COMMANDS = [
    "RECORD_DOWN", "RECORD_UP", "RECORD_TAP", "SNIPPET_CANCEL", "SET_SNIPPET 1000 2000",
    "CYCLE_VERSION", "CYCLE_VERSION_BACK",
    "RELOAD_PLAYLIST", "END_COMPILATION",
    "PLAY_COMPILATION", "PLAY_FAMILY", "PLAY_FULL_VID", "PLAY_CLIP_JUMP",
    "ORIGENERATORS_COLUMN C:/made/up/column.txt",
]


class TestTheVerbsFunTimeCanSend:
    @pytest.mark.parametrize("command", ACCEPTED_COMMANDS)
    def test_it_is_answered(self, command):
        controls, _spies = _controls()

        assert apply_command(command, controls) is True

    @pytest.mark.parametrize("command", ["SNIPPET_CANCEL 1", "CYCLE_VERSION 2", "END_COMPILATION now"])
    def test_a_value_on_a_verb_that_takes_none_is_refused(self, command):
        controls, _spies = _controls()

        assert apply_command(command, controls) is False

    @pytest.mark.parametrize("command", ["SET_SNIPPET"])
    def test_a_verb_that_wants_a_value_is_refused_without_one(self, command):
        controls, _spies = _controls()

        assert apply_command(command, controls) is False

    def test_the_registry_declares_exactly_these_verbs_and_no_others(self):
        assert set(VERBS) == {line.split()[0] for line in ACCEPTED_COMMANDS}

    def test_a_funestras_own_verb_is_refused_so_the_funestra_answers_it(self):
        controls, _spies = _controls()

        assert apply_command("NEXT", controls) is False
        assert apply_command("FROBNICATE", controls) is False
