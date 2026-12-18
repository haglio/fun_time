from __future__ import annotations

import logging
import subprocess
import sys
import types
from pathlib import Path
from typing import ClassVar
from unittest.mock import MagicMock, patch

import pygame
import pytest
from funestra.drive_testing import DiskLooks
from funestra.file_channel import read_paused_state
from funestra.testing import software_outputs_are

from fun_time import audio_companion_app
from fun_time.audio_companion_app import AudioPlaybackController, SoundsIn, init_mixer


def test_the_audio_companion_never_imports_the_dispatcher():
    probe = ("import sys, fun_time.audio_companion_app; "
             "print('fun_time.command_dispatch' in sys.modules)")
    result = subprocess.run([sys.executable, "-c", probe],
                            capture_output=True, text=True, check=True)

    assert result.stdout.split()[-1] == "False"


class TestTheSoundsInAFolder:
    def test_the_first_sound_file_beside_the_clip_is_the_one_played(self, tmp_path: Path):
        mp3 = tmp_path / "demo.mp3"
        wav = tmp_path / "demo.wav"
        wav.write_bytes(b"wav")
        mp3.write_bytes(b"mp3")

        assert SoundsIn(tmp_path).named("demo") == mp3

    def test_a_clip_with_no_sound_file_beside_it_plays_nothing(self, tmp_path: Path):
        assert SoundsIn(tmp_path).named("missing") is None

    def test_a_sound_filed_in_a_folder_inside_it_is_found(self, tmp_path: Path):
        filed = tmp_path / "2D" / "portrait" / "AI" / "flick one.mp3"
        filed.parent.mkdir(parents=True)
        filed.write_bytes(b"mp3")

        assert SoundsIn(tmp_path).named("flick one") == filed

    def test_an_enhanced_flick_plays_the_sound_filed_under_the_name_of_the_flick_it_was_made_from(
            self, tmp_path: Path):
        filed = tmp_path / "flick one.mp3"
        filed.write_bytes(b"mp3")

        assert SoundsIn(tmp_path).named("flick one_topaz") == filed

    def test_the_folder_is_read_once_for_all_the_sounds_already_in_it(self, tmp_path, monkeypatch):
        for name in ("flick one.mp3", "flick two.mp3"):
            (tmp_path / name).write_bytes(b"mp3")
        sounds = SoundsIn(tmp_path)
        looks = DiskLooks(monkeypatch, under=tmp_path)

        found = [sounds.named("flick one"), sounds.named("flick two"), sounds.named("flick one")]

        assert found == [tmp_path / "flick one.mp3", tmp_path / "flick two.mp3", tmp_path / "flick one.mp3"]
        assert looks.made["scandir"] == 1

    def test_a_sound_that_arrives_after_the_folder_was_read_is_found(self, tmp_path: Path):
        sounds = SoundsIn(tmp_path)
        assert sounds.named("flick one") is None
        (tmp_path / "flick one.mp3").write_bytes(b"mp3")

        assert sounds.named("flick one") == tmp_path / "flick one.mp3"


class TestTheFlagFilesThisProcessReads:
    @pytest.mark.parametrize(("text", "expected"), [
        ("1", True), ("0", False), ("", False), ("true", False),
        (" 1 \n", True), ("\ufeff1", True),
    ])
    def test_only_an_exact_1_is_true(self, tmp_path: Path, text: str, expected: bool):
        path = tmp_path / "flag.txt"
        path.write_text(text, encoding="utf-8")

        assert read_paused_state(path) is expected

    def test_a_file_that_is_not_there_yet_is_not_true(self, tmp_path: Path):
        assert read_paused_state(tmp_path / "never_written.txt") is False

    @staticmethod
    def _reader_the_runtime_was_given(tmp_path, cfg_path):
        (tmp_path / "audio").mkdir(exist_ok=True)
        with patch.object(audio_companion_app.pygame.mixer, "init"), \
             patch.object(audio_companion_app, "AudioCompanionRuntime") as runtime, \
             patch("socket.socket"):
            runtime.return_value.run_forever.side_effect = KeyboardInterrupt
            with pytest.raises(KeyboardInterrupt):
                audio_companion_app.main(
                    ["--config", str(cfg_path), "--audio-folder", str(tmp_path / "audio")])

        given = runtime.call_args.kwargs
        assert given["read_mode_active"] is given["read_paused_state"]
        return given["read_paused_state"]

    @pytest.mark.parametrize(("text", "expected"), [
        ("1", True), ("0", False), ("", False), ("true", False),
        (" 1 \n", True), ("\ufeff1", True),
    ])
    def test_the_reader_this_process_hands_its_runtime_turns_genau_music_on_only_for_1(
            self, tmp_path, cfg_path, unmuted, text: str, expected: bool):
        read_flag = self._reader_the_runtime_was_given(tmp_path, cfg_path)
        path = tmp_path / "flag.txt"
        path.write_text(text, encoding="utf-8")

        assert read_flag(path) is expected

    def test_and_a_flag_file_that_is_not_there_yet_is_not_true_either(
            self, tmp_path, cfg_path, unmuted):
        read_flag = self._reader_the_runtime_was_given(tmp_path, cfg_path)

        assert read_flag(tmp_path / "never_written.txt") is False

    def test_no_local_copy_of_that_reader_is_left(self):
        assert not hasattr(audio_companion_app, "read_mode_active")


class _FakeMusic:
    def __init__(self):
        self.loaded: str | None = None
        self.busy = False
        self.play_starts: list[float] = []
        self.events: list[str] = []
        self.volume: float | None = None

    def load(self, path):
        # Like pygame: loading a new stream stops whatever was playing.
        self.loaded = path
        self.busy = False
        self.events.append("load")

    def play(self, loops=0, start=0.0):
        self.busy = True
        self.play_starts.append(start)
        self.events.append("play")

    def pause(self):
        self.events.append("pause")

    def unpause(self):
        self.events.append("unpause")

    def stop(self):
        self.busy = False
        self.events.append("stop")

    def get_busy(self):
        return self.busy

    def set_volume(self, value):
        self.volume = value
        self.events.append("volume")

    def set_pos(self, value):
        self.events.append("set_pos")


class TestAudioPlaybackController:
    @staticmethod
    def _make_controller(tmp_path: Path, music=None, **overrides):
        return AudioPlaybackController(
            audio_folder=tmp_path,
            logger=logging.getLogger("test.audio"),
            music=music if music is not None else _FakeMusic(),
            sound_length=lambda _path: None,
            **overrides,
        )

    def _running(self, tmp_path: Path, monkeypatch):
        music = _FakeMusic()
        clock = {"now": 100.0}
        monkeypatch.setattr(
            audio_companion_app, "time",
            types.SimpleNamespace(monotonic=lambda: clock["now"]),
        )
        clip = tmp_path / "demo.mp3"
        clip.write_bytes(b"demo")
        controller = self._make_controller(tmp_path, music)
        controller.mode_active = True
        controller.visible = True
        return controller, music, clock, clip

    def test_hiding_pauses_and_remembers_where_the_clip_was(self, tmp_path, monkeypatch):
        controller, music, clock, clip = self._running(tmp_path, monkeypatch)
        controller.switch_clip(clip)
        assert music.play_starts == [0.0]

        clock["now"] += 4.0
        controller.handle_udp_line("VISIBLE 0")

        assert music.events[-1] == "pause"
        assert controller.clip_positions[clip] == pytest.approx(4.0)

    def test_revealing_resumes_the_paused_channel_without_restarting(self, tmp_path, monkeypatch):
        controller, music, clock, clip = self._running(tmp_path, monkeypatch)
        controller.switch_clip(clip)
        clock["now"] += 4.0
        controller.handle_udp_line("VISIBLE 0")

        clock["now"] += 60.0
        controller.handle_udp_line("VISIBLE 1")

        assert music.events[-1] == "unpause"
        assert music.play_starts == [0.0]
        clock["now"] += 1.0
        assert controller.current_position_for_active_clip() == pytest.approx(5.0)

    def test_a_clip_resumes_where_it_left_off_after_a_switch_away_and_back(self, tmp_path, monkeypatch):
        controller, music, clock, first = self._running(tmp_path, monkeypatch)
        second = tmp_path / "other.mp3"
        second.write_bytes(b"other")
        controller.switch_clip(first)
        clock["now"] += 3.0
        controller.switch_clip(second)
        clock["now"] += 2.0

        controller.switch_clip(first)

        assert music.loaded == str(first)
        assert music.play_starts[-1] == pytest.approx(3.0)

    def test_manual_pause_holds_even_while_visible_and_a_resume_lifts_it(self, tmp_path, monkeypatch):
        controller, music, _clock, clip = self._running(tmp_path, monkeypatch)
        controller.switch_clip(clip)

        controller.set_manual_paused(True)
        assert music.events[-1] == "pause"

        controller.set_manual_paused(False)
        assert music.events[-1] == "unpause"

    def test_repeating_the_same_manual_pause_touches_nothing(self, tmp_path, monkeypatch, caplog):
        controller, music, _clock, clip = self._running(tmp_path, monkeypatch)
        controller.switch_clip(clip)
        controller.set_manual_paused(True)
        before = list(music.events)

        with caplog.at_level(logging.INFO, logger="test.audio"):
            controller.set_manual_paused(True)

        assert music.events == before
        assert not caplog.records

    def test_switch_clip_none_stops_and_clears_flags(self, tmp_path, monkeypatch):
        controller, music, _clock, clip = self._running(tmp_path, monkeypatch)
        controller.switch_clip(clip)

        controller.switch_clip(None)

        assert music.events[-1] == "stop"
        assert controller.current_path is None
        assert controller.paused is False
        assert controller.playback_running is False
        assert controller.play_start_position == 0.0

    def test_nothing_plays_while_the_mode_file_says_genau_is_inactive(self, tmp_path, monkeypatch):
        controller, music, _clock, clip = self._running(tmp_path, monkeypatch)
        controller.mode_active = False

        controller.switch_clip(clip)

        assert "play" not in music.events

    def test_a_clip_line_finds_loads_and_plays_the_named_audio(self, tmp_path, monkeypatch):
        controller, music, _clock, _clip = self._running(tmp_path, monkeypatch)
        named = tmp_path / "Named.mp3"
        named.write_bytes(b"named")

        controller.handle_udp_line("FLICK Named")

        assert music.loaded == str(named)
        assert music.busy

    def test_a_clip_line_with_no_audio_falls_silent_and_says_so_as_news_not_a_warning(
            self, tmp_path, monkeypatch, caplog):
        controller, music, _clock, clip = self._running(tmp_path, monkeypatch)
        controller.switch_clip(clip)

        with caplog.at_level(logging.INFO, logger="test.audio"):
            controller.handle_udp_line("FLICK Missing")

        assert music.events[-1] == "stop"
        assert controller.current_path is None
        said = [r for r in caplog.records if "Missing" in r.getMessage()]
        assert [r.levelno for r in said] == [logging.INFO]

    def test_set_volume_scales_the_mixer(self, tmp_path: Path):
        music = MagicMock()
        controller = self._make_controller(tmp_path, music)

        controller.set_volume(30)

        music.set_volume.assert_called_once_with(0.3)

    def test_set_volume_is_noop_when_the_level_is_unchanged(self, tmp_path: Path):
        music = MagicMock()
        controller = self._make_controller(tmp_path, music)

        controller.set_volume(100)

        music.set_volume.assert_not_called()

    def test_a_hidden_or_test_runs_mute_holds_against_every_published_level(self, tmp_path: Path):
        music = MagicMock()
        controller = self._make_controller(tmp_path, music, force_muted=True)

        controller.set_volume(80)

        music.set_volume.assert_not_called()

    def test_a_sounds_length_is_measured_off_the_loop_once_per_sound(self, tmp_path, monkeypatch):
        controller, _music, clock, first = self._running(tmp_path, monkeypatch)
        second = tmp_path / "other.mp3"
        second.write_bytes(b"other")
        measured: list[Path] = []
        set_aside: list = []
        controller.sound_length = lambda path: (measured.append(path), 10.0)[1]
        controller.measure_aside = set_aside.append

        for clip in (first, second, first):
            controller.switch_clip(clip)
            clock["now"] += 12.0
        assert measured == []

        for measure in set_aside:
            measure()
        assert (measured, controller.clip_lengths) == ([first, second], {first: 10.0, second: 10.0})

    def test_a_sound_is_played_before_its_length_is_known(self, tmp_path, monkeypatch):
        controller, music, _clock, clip = self._running(tmp_path, monkeypatch)
        controller.measure_aside = lambda _measure: None

        controller.switch_clip(clip)

        assert music.play_starts == [0.0]

    def test_normalize_position_wraps_when_clip_length_known(self, tmp_path: Path):
        controller = self._make_controller(tmp_path)
        clip = tmp_path / "demo.mp3"
        clip.write_bytes(b"demo")

        controller.clip_lengths[clip] = 10.0
        assert controller.normalize_position(clip, 12.5) == pytest.approx(2.5)


def test_the_controller_runs_on_a_handed_in_sound_with_no_mixer_open(tmp_path: Path):
    music = _FakeMusic()
    controller = AudioPlaybackController(
        audio_folder=tmp_path, logger=logging.getLogger("test.audio"),
        music=music, sound_length=lambda _path: None, visible=True, mode_active=True)

    with patch.object(audio_companion_app.pygame.mixer, "music") as the_global_one:
        controller.switch_clip(tmp_path / "alpha.mp3")

    assert music.events == ["load", "play"]
    assert the_global_one.mock_calls == []


class TestAFailureInTheHiddenCompanionIsLoggedAndTheMusicPlaysOn:
    @staticmethod
    def _controller(tmp_path, music, **overrides):
        return AudioPlaybackController(
            audio_folder=tmp_path,
            logger=logging.getLogger("test.audio"),
            music=music,
            sound_length=lambda _path: None,
            **overrides,
        )

    def test_a_channel_that_cannot_start_part_way_in_starts_the_clip_over(
            self, tmp_path, caplog):
        music = MagicMock()
        music.play.side_effect = [RuntimeError("Unable to seek"), None]
        controller = self._controller(tmp_path, music)
        clip = tmp_path / "demo.mp3"
        clip.write_bytes(b"demo")
        controller.current_path = clip
        controller.clip_positions[clip] = 30.0

        with caplog.at_level(logging.WARNING):
            controller.play_current_clip_from_saved_position()

        assert controller.play_start_position == 0.0
        assert music.play.call_args_list[-1].args == (-1,)
        assert "demo.mp3" in caplog.text

    def test_a_seek_that_fails_after_the_start_says_so_and_carries_on(
            self, tmp_path, caplog):
        music = MagicMock()
        music.play.side_effect = [TypeError("no start="), None]
        music.set_pos.side_effect = RuntimeError("format cannot seek")
        controller = self._controller(tmp_path, music)
        clip = tmp_path / "demo.mp3"
        clip.write_bytes(b"demo")
        controller.current_path = clip
        controller.clip_positions[clip] = 30.0

        with caplog.at_level(logging.WARNING):
            controller.play_current_clip_from_saved_position()

        assert controller.play_start_position == 0.0
        assert controller.playback_running is True
        assert "seek" in caplog.text.lower()

    def test_a_clip_that_cannot_be_measured_does_not_wrap(self, tmp_path):
        controller = self._controller(tmp_path, MagicMock())
        clip = tmp_path / "demo.mp3"

        assert controller.normalize_position(clip, 12.5) == 12.5

    def test_measuring_a_clip_is_where_the_sound_librarys_failures_live(
            self, tmp_path, cfg_path, unmuted):
        (tmp_path / "audio").mkdir(exist_ok=True)
        logger = MagicMock()
        with patch.object(audio_companion_app.pygame.mixer, "init"), \
             patch.object(audio_companion_app.pygame.mixer, "Sound",
                          side_effect=pygame.error("mixer not initialized")), \
             patch.object(audio_companion_app, "configure_logging", return_value=logger), \
             patch.object(audio_companion_app, "install_exception_logging"), \
             patch.object(audio_companion_app, "AudioCompanionRuntime") as runtime, \
             patch("socket.socket"):
            runtime.return_value.run_forever.side_effect = KeyboardInterrupt
            with pytest.raises(KeyboardInterrupt):
                audio_companion_app.main(
                    ["--config", str(cfg_path), "--audio-folder", str(tmp_path / "audio")])
            measure = runtime.call_args.kwargs["controller"].sound_length

            assert measure(tmp_path / "broken.mp3") is None

        assert "broken.mp3" in str(logger.warning.call_args)


class TestTheOutputItPlaysOn:
    STREAMING = "Speakers (Example AirLink)"
    HEADSET = "Headphones (Example Headset)"
    NAMES: ClassVar[list[str]] = ["Speakers (Example Audio)", HEADSET, "Digital Output"]

    def test_the_mixer_opens_on_the_output_the_session_named(self):
        with patch("fun_time.audio_companion_app.get_audio_device_names", return_value=self.NAMES), \
             patch.object(audio_companion_app.pygame.mixer, "init") as init, \
             patch.object(audio_companion_app.pygame.mixer, "quit"):
            picked = init_mixer("example headset")

        assert picked == self.HEADSET
        init.assert_any_call(devicename=self.HEADSET)

    def test_a_software_output_of_the_same_name_does_not_take_the_sound(self):
        with software_outputs_are(frozenset({self.STREAMING})), \
             patch("fun_time.audio_companion_app.get_audio_device_names",
                   return_value=[self.STREAMING, self.HEADSET]), \
             patch.object(audio_companion_app.pygame.mixer, "init") as init, \
             patch.object(audio_companion_app.pygame.mixer, "quit"):
            picked = init_mixer("example")

        assert picked == self.HEADSET
        init.assert_any_call(devicename=self.HEADSET)

    def test_a_name_no_output_carries_opens_the_default_rather_than_refusing_to_start(self):
        with patch("fun_time.audio_companion_app.get_audio_device_names", return_value=self.NAMES), \
             patch.object(audio_companion_app.pygame.mixer, "init") as init, \
             patch.object(audio_companion_app.pygame.mixer, "quit"):
            picked = init_mixer("Nowhere")

        assert picked is None
        init.assert_called_with(devicename=None)

    def test_the_outputs_are_listed_only_once_the_audio_subsystem_is_up(self):
        audio_up = False

        def opened(devicename=None):
            nonlocal audio_up
            audio_up = True

        def closed():
            nonlocal audio_up
            audio_up = False

        def listed(_capture):
            if not audio_up:
                raise RuntimeError("Audio system not initialised")
            return self.NAMES

        with patch.object(audio_companion_app.pygame.mixer, "init", side_effect=opened), \
             patch.object(audio_companion_app.pygame.mixer, "quit", side_effect=closed), \
             patch("fun_time.audio_companion_app.get_audio_device_names", side_effect=listed):
            picked = init_mixer("example headset")

        assert picked == self.HEADSET

    def test_with_nothing_wanted_the_devices_are_not_even_listed(self):
        with patch("fun_time.audio_companion_app.get_audio_device_names") as listed, \
             patch.object(audio_companion_app.pygame.mixer, "init") as init:
            picked = init_mixer(None)

        assert picked is None
        listed.assert_not_called()
        init.assert_called_once_with(devicename=None)
