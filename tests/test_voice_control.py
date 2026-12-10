from __future__ import annotations

import logging
import time
from dataclasses import replace
from pathlib import Path

import pytest
from shared_ui.message_shape import HEARD_MARK
from voice_core.commands import Recognition
from voice_core.listening import Heard
from voice_core.speech import HearsSpeech

from fun_time import unlogged_messages, voice_control
from fun_time.command_value import set_command
from fun_time.config import VoiceControlConfig
from fun_time.content import genau_flick_noun
from fun_time.event_log import parse_event_line
from fun_time.filter_vocab import filter_voice_commands
from fun_time.hosted_contract import NOT_TOLD_WHEN, HostedVocabulary, WhenSaid
from fun_time.voice_commands import VOICE_COMMANDS, build_voice_commands, parse_command_line
from fun_time.voice_control import (
    WHILE_NOT_WEARING_HEADSET,
    HostedVoice,
    VoiceController,
    command_rules,
)

A_PEAK_FAR_ABOVE_ANY_SILENCE_FLOOR = 2000


def _as_voice_core_heard(recognition: Recognition) -> Heard:
    return Heard(recognition, spoken_at=1.0, peak=A_PEAK_FAR_ABOVE_ANY_SILENCE_FLOOR, audio=b"", candidates={})


def _formed(recognition: Recognition) -> Heard:
    return replace(_as_voice_core_heard(recognition), words_formed=True)


HELD_FROM = 0.0


def _controller(tmp_path: Path) -> VoiceController:
    return VoiceController(
        cmd_file=tmp_path / "cmd.txt",
        settings=VoiceControlConfig(enabled=True, model_path="unused"),
        clock=lambda: HELD_FROM,
    )


MISSES = [
    Recognition(refused_phrase="skip"),
    Recognition(unconfirmed_phrase="go now"),
    Recognition(unrecognized_text="alpha beta"),
    Recognition(silent_reading="half"),
    Recognition(),
]


class TestCommandRules:
    def test_every_spoken_phrase_is_one_the_listener_is_told_to_hear(self):
        told = filter_voice_commands({"alpha": ("alpha", "al fa")})
        commands = build_voice_commands(filter_commands=told)
        rules = command_rules(commands, confidence_threshold=0.7, confirm_commands=True)

        assert rules.phrases == frozenset(commands)
        assert set(told) <= rules.phrases

    def test_no_second_best_reading_quits_resets_or_moves_the_device(self):
        rules = command_rules(VOICE_COMMANDS, confidence_threshold=0.7, confirm_commands=True)

        ruled_out = {phrase for phrase in rules.phrases if rules.never_repaired(phrase)}

        assert {"quit", "park it", "park", "o s r two control off", "relief omni pause", "stop",
                "main reset", "portrait reset"} <= ruled_out
        assert not {"landscape lock", "pause", "next", "amp up"} & ruled_out

    def test_the_configured_bar_is_the_one_a_scored_reading_has_to_reach(self):
        assert command_rules(VOICE_COMMANDS, confidence_threshold=0.6, confirm_commands=True
                             ).confidence_threshold == 0.6

    def test_with_commands_confirmed_only_relief_is_too_urgent_for_a_second_opinion(self):
        rules = command_rules(VOICE_COMMANDS, confidence_threshold=0.7, confirm_commands=True)

        assert {phrase for phrase in rules.phrases if rules.stands_alone(phrase)} == {
            phrase for phrase, command in VOICE_COMMANDS.items() if command == "relief_omnipause"}

    def test_with_commands_unconfirmed_every_phrase_acts_on_the_first_listeners_word(self):
        rules = command_rules(VOICE_COMMANDS, confidence_threshold=0.7, confirm_commands=False)

        assert all(rules.stands_alone(phrase) for phrase in rules.phrases)

    def test_the_verifying_listener_is_shown_a_sound_alike_phrase_as_it_is_written(self):
        rules = command_rules(VOICE_COMMANDS, confidence_threshold=0.7, confirm_commands=True)

        assert rules.written("go now mode") == "genau mode"
        assert rules.written("o s r two control on") == "OSR2 control on"
        assert rules.written("landscape next") is None

    def test_the_phrases_that_say_genau_are_said_in_german_and_no_others(self):
        rules = command_rules(VOICE_COMMANDS, confidence_threshold=0.7, confirm_commands=True)

        assert {rules.said_in(phrase) for phrase in
                ("go now", "go now mode", "portrait go now")} == {"de"}
        flick = genau_flick_noun().one
        assert {rules.said_in(phrase) for phrase in
                ("kino mode", f"{flick} seconds five", "trash", "next")} == {None}

    def test_the_verifying_listener_is_handed_genau_whichever_spelling_the_first_heard(self):
        rules = command_rules(VOICE_COMMANDS, confidence_threshold=0.7, confirm_commands=True)
        genau_phrases = [phrase for phrase, command in VOICE_COMMANDS.items()
                         if command == "genau_activate"]

        assert {rules.written(phrase) or phrase for phrase in genau_phrases} == {"genau", "genau mode"}


def test_the_listener_is_handed_a_reader_for_the_phrases_said_in_german(tmp_path):
    vc = VoiceController(
        cmd_file=tmp_path / "cmd.txt",
        settings=VoiceControlConfig(enabled=True, model_path="unused"),
    )

    assert set(vc.engines.verifying_listener_in) == {"de"}


def test_the_listener_is_handed_a_speech_detector_so_a_loud_app_cannot_hold_words_open(tmp_path):
    vc = VoiceController(
        cmd_file=tmp_path / "cmd.txt",
        settings=VoiceControlConfig(enabled=True, model_path="unused"),
    )

    assert isinstance(vc.engines.hears_speech, HearsSpeech)


class TestHandleHeard:
    def test_a_recognized_command_is_handed_on_with_what_was_said_and_flashes_nothing_here(
        self, tmp_path, monkeypatch,
    ):
        vc = _controller(tmp_path)
        seen = []
        monkeypatch.setattr(voice_control, "flash_message", lambda *a, **k: seen.append(a))

        vc.handle_heard(_as_voice_core_heard(Recognition(phrase="landscape next")))

        assert (tmp_path / "cmd.txt").read_text(encoding="utf-8") == "landscape_next @1.000\tlandscape next\n"
        assert seen == []

    def test_a_written_command_rings_the_loops_bell(self, tmp_path):
        rung: list[Path] = []
        vc = VoiceController(
            cmd_file=tmp_path / "cmd.txt",
            settings=VoiceControlConfig(enabled=True, model_path="unused"),
            clock=lambda: HELD_FROM, ring=rung.append)

        vc.handle_heard(_as_voice_core_heard(Recognition(phrase="landscape next")))

        assert rung == [tmp_path / "cmd.txt"]

    def test_a_sound_alike_phrase_is_handed_on_under_its_friendly_name(self, tmp_path):
        vc = _controller(tmp_path)

        vc.handle_heard(_as_voice_core_heard(Recognition(phrase="go now")))

        [line] = (tmp_path / "cmd.txt").read_text(encoding="utf-8").splitlines()
        assert parse_command_line(line).said == "genau"

    def test_a_command_heard_while_omnipaused_says_it_was_ignored(self, tmp_path, monkeypatch):
        vc = _controller(tmp_path)
        vc.suspend()
        seen = []
        monkeypatch.setattr(voice_control, "flash_message",
                            lambda _log, msg, *, source, level=25: seen.append((msg, source, level)))

        vc.handle_heard(_as_voice_core_heard(Recognition(phrase="landscape next")))

        assert not (tmp_path / "cmd.txt").exists()
        assert seen == [("ignored during OmniPause: landscape next", "landscape", logging.WARNING)]

    def test_a_command_said_before_omnipause_is_carried_out_though_heard_during_it(self, tmp_path):
        vc = _controller(tmp_path)
        vc.suspend()

        vc.handle_heard(replace(_as_voice_core_heard(Recognition(phrase="landscape next")),
                                spoken_at=HELD_FROM - 1))

        [line] = (tmp_path / "cmd.txt").read_text(encoding="utf-8").splitlines()
        assert parse_command_line(line).command == "landscape_next"

    def test_a_command_said_during_omnipause_is_ignored_though_heard_after_it(self, tmp_path):
        now = [10.0]
        vc = VoiceController(
            cmd_file=tmp_path / "cmd.txt",
            settings=VoiceControlConfig(enabled=True, model_path="unused"),
            clock=lambda: now[0],
        )
        vc.suspend()
        now[0] = 20.0
        vc.unsuspend()

        vc.handle_heard(replace(_as_voice_core_heard(Recognition(phrase="landscape next")), spoken_at=15.0))

        assert not (tmp_path / "cmd.txt").exists()

    def test_a_command_heard_with_the_headset_off_says_that_was_why(self, tmp_path, monkeypatch):
        vc = _controller(tmp_path)
        vc.suspend(WHILE_NOT_WEARING_HEADSET)
        seen = []
        monkeypatch.setattr(voice_control, "flash_message",
                            lambda _log, msg, *, source, level=25: seen.append((msg, source, level)))

        vc.handle_heard(_as_voice_core_heard(Recognition(phrase="pause")))

        assert not (tmp_path / "cmd.txt").exists()
        assert [msg for msg, _source, _level in seen] == ["ignored while not wearing headset: pause"]

    def test_with_the_headset_off_quit_is_the_one_command_heard(self, tmp_path):
        vc = _controller(tmp_path)
        vc.suspend(WHILE_NOT_WEARING_HEADSET)

        for phrase in ("trash", "play", "stop", "quit"):
            vc.handle_heard(_as_voice_core_heard(Recognition(phrase=phrase)))

        written = (tmp_path / "cmd.txt").read_text(encoding="utf-8").splitlines()
        assert [parse_command_line(line).command for line in written] == ["quit"]

    def test_words_it_did_not_know_while_omnipaused_are_answered_as_when_playing(
            self, tmp_path, monkeypatch):
        vc = _controller(tmp_path)
        vc.suspend()
        posted = []
        monkeypatch.setattr(unlogged_messages, "post_to_inbox",
                            lambda _port, line: posted.append(parse_event_line(line)) or True)

        vc.handle_heard(_formed(Recognition(unrecognized_text="put the kettle on")))

        assert [record.message for record in posted] == ["unrecognized voice command: put the kettle on"]

    def test_a_muted_app_stays_silent_while_omnipaused_too(self, tmp_path, monkeypatch):
        vc = _controller(tmp_path)
        vc.suspend()
        vc.mute()
        seen = []
        monkeypatch.setattr(voice_control, "flash_message", lambda *a, **k: seen.append(a))

        vc.handle_heard(_as_voice_core_heard(Recognition(phrase="landscape next")))

        assert seen == []

    def test_a_muted_command_neither_dispatches_nor_confirms(self, tmp_path, monkeypatch):
        vc = _controller(tmp_path)
        vc.mute()
        seen = []
        monkeypatch.setattr(voice_control, "flash_message", lambda *a, **k: seen.append(a))

        vc.handle_heard(_as_voice_core_heard(Recognition(phrase="landscape next")))

        assert not (tmp_path / "cmd.txt").exists()
        assert seen == []

    @pytest.mark.parametrize("case", [
        (Recognition(refused_phrase="skip"),
         "not sure enough of a command (1 word) (press Enter to accept)",
         "not sure enough of: skip (press Enter to accept)", "system"),
        (Recognition(unconfirmed_phrase="go now"),
         "not sure enough of a command (1 word) (press Enter to accept)",
         "not sure enough of: genau (press Enter to accept)", "system"),
        (Recognition(unrecognized_text="landscape alpha beta gamma"),
         "unrecognized voice command (4 words)",
         "unrecognized voice command: landscape alpha beta gamma", "landscape"),
        (Recognition(silent_reading="landscape half"),
         "too quiet to act on (2 words)", "too quiet to act on: landscape half", "landscape"),
    ])
    def test_what_it_heard_and_did_not_act_on_is_flashed_in_its_words_and_logged_by_count(
        self, tmp_path, monkeypatch, caplog, case,
    ):
        recognition, logged, shown, source = case
        vc = _controller(tmp_path)
        flashed = []
        monkeypatch.setattr(voice_control, "flash_unlogged",
                            lambda state_dir, message, *, source, level, spoken_at:
                            flashed.append((state_dir, message, source, level, spoken_at)))

        with caplog.at_level(logging.DEBUG):
            vc.handle_heard(_formed(recognition))

        assert flashed == [(tmp_path, shown, source, logging.WARNING, 1.0)]
        assert [(record.getMessage(), record.levelno, record.source, record.flashes,
                 record.spoken_at)
                for record in caplog.records] == [(logged, logging.WARNING, source, False, 1.0)]

    def test_what_it_heard_and_did_not_act_on_flashes_with_the_microphone(
            self, tmp_path, monkeypatch):
        vc = _controller(tmp_path)
        posted = []
        monkeypatch.setattr(unlogged_messages, "post_to_inbox",
                            lambda _port, line: posted.append(parse_event_line(line)) or True)

        vc.handle_heard(_formed(Recognition(unrecognized_text="put the kettle on")))

        assert [record.mark for record in posted] == [HEARD_MARK]

    @pytest.mark.parametrize(("heard", "source"), [
        ("portrait full length please", "portrait"),
        ("landscape full length please", "landscape"),
        ("main full length please", "main"),
        ("full length please landscape", "landscape"),
    ])
    def test_an_unrecognized_phrase_reports_where_the_speaker_is_looking(
        self, tmp_path, monkeypatch, heard, source,
    ):
        vc = _controller(tmp_path)
        seen = []
        monkeypatch.setattr(voice_control, "list_message",
                            lambda _log, _msg, *, source, **_: seen.append(source))
        monkeypatch.setattr(voice_control, "flash_unlogged",
                            lambda _dir, _msg, *, source, **_: seen.append(source))

        vc.handle_heard(_formed(Recognition(unrecognized_text=heard)))

        assert seen == [source, source]

    def test_the_first_funestra_word_spoken_claims_the_report(self):
        assert voice_control._where_the_speaker_is_looking("landscape then portrait") == "landscape"
        assert voice_control._where_the_speaker_is_looking("portrait then landscape") == "portrait"

    def test_a_funestra_word_inside_a_longer_word_does_not_claim_the_report(self):
        assert voice_control._where_the_speaker_is_looking("mainly landscaped") == "system"

    def test_both_names_two_funestras_and_claims_no_report(self):
        assert voice_control._where_the_speaker_is_looking("both full length please") == "system"

    def test_unrecognized_speech_stays_silent_while_muted(self, tmp_path, monkeypatch):
        vc = _controller(tmp_path)
        vc.mute()
        seen = []
        monkeypatch.setattr(voice_control, "flash_message", lambda *a, **k: seen.append(a))
        monkeypatch.setattr(voice_control, "flash_unlogged", lambda *a, **k: seen.append(a))

        vc.handle_heard(_formed(Recognition(unrecognized_text="full length please")))

        assert seen == []

    @pytest.mark.parametrize("recognition", MISSES)
    def test_an_utterance_it_said_it_was_figuring_out_ends_in_exactly_one_line(
        self, tmp_path, monkeypatch, caplog, recognition,
    ):
        vc = _controller(tmp_path)
        monkeypatch.setattr(voice_control, "flash_unlogged", lambda *a, **k: True)

        with caplog.at_level(logging.DEBUG):
            vc.handle_heard(_formed(recognition))

        assert len(caplog.records) == 1

    @pytest.mark.parametrize("recognition", MISSES)
    def test_an_utterance_it_never_said_it_was_figuring_out_says_nothing(
        self, tmp_path, monkeypatch, caplog, recognition,
    ):
        vc = _controller(tmp_path)
        flashed = []
        monkeypatch.setattr(voice_control, "flash_unlogged", lambda *a, **k: flashed.append(a))

        with caplog.at_level(logging.DEBUG):
            vc.handle_heard(_as_voice_core_heard(recognition))

        assert (caplog.records, flashed) == ([], [])
        assert not (tmp_path / "cmd.txt").exists()

    @pytest.mark.parametrize("recognition", [
        Recognition(), Recognition(unrecognized_text="", heard=""),
    ])
    def test_an_utterance_with_nothing_to_read_says_it_could_not_catch_it(
        self, tmp_path, monkeypatch, recognition,
    ):
        vc = _controller(tmp_path)
        seen = []
        monkeypatch.setattr(voice_control, "flash_message",
                            lambda _log, msg, *, source, level=25: seen.append((msg, source, level)))

        vc.handle_heard(_formed(recognition))

        assert seen == [("couldn't catch what you said", "system", logging.WARNING)]


class TestAcceptingWhatItWasNotSureOf:
    @pytest.fixture
    def vc(self, tmp_path, monkeypatch) -> VoiceController:
        monkeypatch.setattr(voice_control, "flash_unlogged", lambda *a, **k: True)
        return _controller(tmp_path)

    @pytest.mark.parametrize("recognition", [
        Recognition(refused_phrase="landscape next"),
        Recognition(unconfirmed_phrase="landscape next"),
    ])
    def test_accepting_hands_the_command_on_as_it_was_said_and_when(
        self, vc, tmp_path, recognition,
    ):
        vc.handle_heard(_formed(recognition))

        assert vc.accept_what_it_was_not_sure_of() is True
        assert (tmp_path / "cmd.txt").read_text(encoding="utf-8") == (
            "landscape_next @1.000\tlandscape next\n")

    def test_with_nothing_it_was_not_sure_of_there_is_nothing_to_accept(self, vc, tmp_path):
        assert vc.accept_what_it_was_not_sure_of() is False
        assert not (tmp_path / "cmd.txt").exists()

    def test_a_command_is_accepted_once(self, vc, tmp_path):
        vc.handle_heard(_formed(Recognition(unconfirmed_phrase="landscape next")))
        vc.accept_what_it_was_not_sure_of()

        assert vc.accept_what_it_was_not_sure_of() is False
        assert len((tmp_path / "cmd.txt").read_text(encoding="utf-8").splitlines()) == 1

    def test_what_is_accepted_is_the_last_command_it_was_not_sure_of(self, vc, tmp_path):
        vc.handle_heard(_formed(Recognition(unconfirmed_phrase="landscape next")))
        vc.handle_heard(_formed(Recognition(refused_phrase="portrait next")))

        vc.accept_what_it_was_not_sure_of()

        assert [parse_command_line(line).command for line in
                (tmp_path / "cmd.txt").read_text(encoding="utf-8").splitlines()] == [
            "portrait_next"]

    def test_turning_voice_off_leaves_nothing_to_accept(self, vc, tmp_path):
        vc.handle_heard(_formed(Recognition(unconfirmed_phrase="landscape next")))
        vc.mute()
        vc.unmute()

        assert vc.accept_what_it_was_not_sure_of() is False
        assert not (tmp_path / "cmd.txt").exists()

    @pytest.mark.parametrize(("quieted", "undone"), [("mute", "unmute"), ("suspend", "unsuspend")])
    def test_what_it_was_not_sure_of_while_nobody_was_told_is_not_there_to_accept(
        self, vc, tmp_path, quieted, undone,
    ):
        getattr(vc, quieted)()
        vc.handle_heard(_formed(Recognition(unconfirmed_phrase="landscape next")))
        getattr(vc, undone)()

        assert vc.accept_what_it_was_not_sure_of() is False
        assert not (tmp_path / "cmd.txt").exists()


class TestTheListenerItRuns:
    def test_misses_are_kept_beside_the_state_only_while_the_app_is_listened_to(self, tmp_path):
        vc = VoiceController(
            cmd_file=tmp_path / "cmd.txt",
            settings=VoiceControlConfig(enabled=True, model_path="unused"),
        )

        assert vc.listener_settings.miss_dir == tmp_path / "voice_misses"
        assert vc.listener_events.keeps_misses() is True
        vc.mute()
        assert vc.listener_events.keeps_misses() is False
        vc.unmute()
        vc.suspend()
        assert vc.listener_events.keeps_misses() is False

    def test_the_recognizer_reads_nothing_while_voice_is_muted_and_omnipause_leaves_it_reading(
            self, tmp_path):
        vc = _controller(tmp_path)

        heard_as = [vc.listener_events.muted()]
        vc.mute()
        heard_as.append(vc.listener_events.muted())
        vc.unmute()
        vc.suspend()
        heard_as.append(vc.listener_events.muted())

        assert heard_as == [False, True, False]

    def test_it_listens_on_the_configured_model_microphone_and_rate(self, tmp_path):
        vc = VoiceController(
            cmd_file=tmp_path / "cmd.txt",
            settings=VoiceControlConfig(enabled=True, model_path="a-model", device_name="Desk Cam", sample_rate=8000),
        )

        settings = vc.listener_settings

        assert (settings.model_name, settings.device_name, settings.sample_rate) == (
            "a-model", "Desk Cam", 8000)
        assert settings.caption_misses is True

    def test_what_the_listener_hears_is_handled_here(self, tmp_path):
        vc = VoiceController(
            cmd_file=tmp_path / "cmd.txt",
            settings=VoiceControlConfig(enabled=True, model_path="unused"),
        )

        assert vc.listener_events.heard == vc.handle_heard

    def test_audio_coming_back_after_a_stall_is_plain_news(self, tmp_path, monkeypatch):
        vc = VoiceController(
            cmd_file=tmp_path / "cmd.txt",
            settings=VoiceControlConfig(enabled=True, model_path="unused"),
        )
        seen = []
        monkeypatch.setattr(voice_control, "flash_message",
                            lambda _log, msg, *, source, level=25: seen.append((msg, source, level)))

        vc.listener_events.recovered()

        assert seen == [("Voice control: audio from the microphone resumed", "system", 25)]

    def test_the_first_words_are_acknowledged_before_the_seconds_understanding_takes(
            self, tmp_path, monkeypatch):
        vc = VoiceController(
            cmd_file=tmp_path / "cmd.txt",
            settings=VoiceControlConfig(enabled=True, model_path="unused"),
        )
        seen = []
        monkeypatch.setattr(voice_control, "flash_message",
                            lambda _log, msg, *, source, level=25: seen.append(msg))

        vc.listener_events.partial("enter")

        assert seen == [voice_control.WORKING_ON_IT]

    def test_each_revision_of_a_growing_reading_adds_no_line(self, tmp_path, monkeypatch):
        vc = VoiceController(
            cmd_file=tmp_path / "cmd.txt",
            settings=VoiceControlConfig(enabled=True, model_path="unused"),
        )
        seen = []
        monkeypatch.setattr(voice_control, "flash_message",
                            lambda _log, msg, *, source, level=25: seen.append(msg))

        for forming in ("enter", "enter v", "enter vr"):
            vc.listener_events.partial(forming)

        assert seen == [voice_control.WORKING_ON_IT]

    def test_the_next_utterance_is_said_to_be_worked_on_again(self, tmp_path, monkeypatch):
        vc = VoiceController(
            cmd_file=tmp_path / "cmd.txt",
            settings=VoiceControlConfig(enabled=True, model_path="unused"),
        )
        seen = []
        monkeypatch.setattr(voice_control, "flash_message",
                            lambda _log, msg, *, source, level=25: seen.append(msg))

        for forming in ("enter", "enter vr", "", "exit"):
            vc.listener_events.partial(forming)

        assert seen == [voice_control.WORKING_ON_IT] * 2

    @pytest.mark.parametrize("quieted", ["mute", "suspend"])
    def test_words_that_will_be_thrown_away_are_not_said_to_be_worked_on(self, tmp_path, monkeypatch, quieted):
        vc = VoiceController(
            cmd_file=tmp_path / "cmd.txt",
            settings=VoiceControlConfig(enabled=True, model_path="unused"),
        )
        getattr(vc, quieted)()
        seen = []
        monkeypatch.setattr(voice_control, "flash_message",
                            lambda _log, msg, *, source, level=25: seen.append(msg))

        vc.listener_events.partial("enter")

        assert seen == []

    def test_it_is_done_starting_once_the_listener_is_listening(self, tmp_path):
        vc = VoiceController(
            cmd_file=tmp_path / "cmd.txt",
            settings=VoiceControlConfig(enabled=True, model_path="unused"),
        )
        before = vc.done_starting.is_set()

        vc.listener_events.listening()

        assert (before, vc.done_starting.is_set()) == (False, True)

    def test_it_is_done_starting_once_a_listener_that_could_not_start_has_given_up(
            self, tmp_path, monkeypatch):
        vc = VoiceController(
            cmd_file=tmp_path / "cmd.txt",
            settings=VoiceControlConfig(enabled=True, model_path="unused"),
        )
        monkeypatch.setattr(vc._listener, "run", lambda: (_ for _ in ()).throw(OSError("no mic")))

        vc.run()

        assert vc.done_starting.is_set()

    def test_a_listener_that_dies_is_logged_and_does_not_take_the_thread_down(
            self, tmp_path, monkeypatch, caplog):
        vc = VoiceController(
            cmd_file=tmp_path / "cmd.txt",
            settings=VoiceControlConfig(enabled=True, model_path="unused"),
        )
        monkeypatch.setattr(vc._listener, "run", lambda: (_ for _ in ()).throw(OSError("no mic")))

        with caplog.at_level(logging.ERROR, logger="fun_time.voice_control"):
            vc.run()

        assert "Voice control thread crashed" in caplog.text

    def test_stopping_stops_the_listener(self, tmp_path, monkeypatch):
        vc = VoiceController(
            cmd_file=tmp_path / "cmd.txt",
            settings=VoiceControlConfig(enabled=True, model_path="unused"),
        )
        stopped = []
        monkeypatch.setattr(vc._listener, "stop", lambda: stopped.append(True))

        vc.stop()

        assert stopped == [True]

    def test_the_verifying_listener_is_handed_over_whichever_way_commands_are_settled(self, tmp_path):
        reader = object()
        confirmed = VoiceController(
            cmd_file=tmp_path / "cmd.txt",
            settings=VoiceControlConfig(enabled=True, model_path="unused", confirm_commands=True),
            verifying_listener=reader,
        )
        unconfirmed = VoiceController(
            cmd_file=tmp_path / "cmd.txt",
            settings=VoiceControlConfig(enabled=True, model_path="unused", confirm_commands=False),
            verifying_listener=reader,
        )

        assert confirmed.engines.verifying_listener is reader
        assert unconfirmed.engines.verifying_listener is reader


class TestWriteCommand:
    def test_writing_stamps_the_utterance_start(self, tmp_path: Path):
        cmd_file = tmp_path / "cmd.txt"
        vc = VoiceController(
            cmd_file=cmd_file,
            settings=VoiceControlConfig(enabled=True, model_path="unused"),
        )
        vc._write_spoken("landscape next", spoken_at=1234.5)
        assert cmd_file.read_text(encoding="utf-8") == "landscape_next @1234.500\tlandscape next\n"

    def test_writing_appends_multiple(self, tmp_path: Path):
        cmd_file = tmp_path / "cmd.txt"
        vc = VoiceController(
            cmd_file=cmd_file,
            settings=VoiceControlConfig(enabled=True, model_path="unused"),
        )
        vc._write_spoken("landscape next", spoken_at=1.0)
        vc._write_spoken("pause", spoken_at=2.0)
        lines = cmd_file.read_text(encoding="utf-8").strip().splitlines()
        assert lines == ["landscape_next @1.000\tlandscape next", "pause @2.000\tpause"]

    def test_a_stamp_and_a_hold_are_judged_on_one_in_process_clock(self, tmp_path: Path):
        cmd_file = tmp_path / "cmd.txt"
        vc = VoiceController(
            cmd_file=cmd_file,
            settings=VoiceControlConfig(enabled=True, model_path="unused"),
        )
        vc.suspend()

        assert vc._write_spoken("landscape next", spoken_at=time.monotonic()) is False
        assert not cmd_file.exists()

    def test_mute_prevents_writing(self, tmp_path: Path):
        cmd_file = tmp_path / "cmd.txt"
        vc = VoiceController(
            cmd_file=cmd_file,
            settings=VoiceControlConfig(enabled=True, model_path="unused"),
        )
        vc.mute()
        vc._write_spoken("landscape next", spoken_at=1.0)
        assert not cmd_file.exists()

    def test_unmute_restores_writing(self, tmp_path: Path):
        cmd_file = tmp_path / "cmd.txt"
        vc = VoiceController(
            cmd_file=cmd_file,
            settings=VoiceControlConfig(enabled=True, model_path="unused"),
        )
        vc.mute()
        vc.unmute()
        vc._write_spoken("landscape next", spoken_at=1.0)
        assert cmd_file.read_text(encoding="utf-8") == "landscape_next @1.000\tlandscape next\n"

    def test_is_muted_property(self, tmp_path: Path):
        cmd_file = tmp_path / "cmd.txt"
        vc = VoiceController(
            cmd_file=cmd_file,
            settings=VoiceControlConfig(enabled=True, model_path="unused"),
        )
        assert not vc.is_muted
        vc.mute()
        assert vc.is_muted
        vc.unmute()
        assert not vc.is_muted

    def test_suspend_drops_every_command_but_the_exempt_ones(self, tmp_path: Path):
        cmd_file = tmp_path / "cmd.txt"
        vc = _controller(tmp_path)
        vc.suspend()
        for phrase in ("landscape next", "help", "pause", "speed up"):
            vc._write_spoken(phrase, spoken_at=1.0)
        assert not cmd_file.exists()

    def test_suspend_still_lets_resume_and_quit_through(self, tmp_path: Path):
        cmd_file = tmp_path / "cmd.txt"
        vc = _controller(tmp_path)
        vc.suspend()
        vc._write_spoken("play", spoken_at=1.0)
        vc._write_spoken("quit", spoken_at=2.0)
        written = cmd_file.read_text(encoding="utf-8").splitlines()
        assert [parse_command_line(line).command for line in written] == ["play", "quit"]

    def test_a_pause_can_leave_the_device_on_him_and_still_hears_relief(self, tmp_path: Path):
        cmd_file = tmp_path / "cmd.txt"
        vc = _controller(tmp_path)
        vc.suspend()
        vc._write_spoken("relief omni pause", spoken_at=1.0)
        written = cmd_file.read_text(encoding="utf-8").splitlines()
        assert [parse_command_line(line).command for line in written] == ["relief_omnipause"]

    @pytest.mark.parametrize(
        ("phrase", "command"),
        [("enter vr", "enter_vr"), ("exit vr", "exit_vr"),
         ("recenter", "recenter_view"), ("vr reset", "vr_reset")],
    )
    def test_suspend_still_lets_enter_vr_exit_vr_recenter_and_vr_reset_through(
        self, tmp_path: Path, phrase, command,
    ):
        cmd_file = tmp_path / "cmd.txt"
        vc = _controller(tmp_path)
        vc.suspend()
        vc._write_spoken(phrase, spoken_at=1.0)
        written = cmd_file.read_text(encoding="utf-8").splitlines()
        assert [parse_command_line(line).command for line in written] == [command]

    def test_room_noise_heard_as_help_opens_no_popup_during_a_pause(self, tmp_path: Path):
        cmd_file = tmp_path / "cmd.txt"
        vc = _controller(tmp_path)
        vc.suspend()
        vc._write_spoken("help", spoken_at=1.0)
        vc._write_spoken("close help", spoken_at=2.0)
        assert not cmd_file.exists()

    def test_unsuspend_restores_every_command(self, tmp_path: Path):
        cmd_file = tmp_path / "cmd.txt"
        vc = _controller(tmp_path)
        vc.suspend()
        vc.unsuspend()
        vc._write_spoken("landscape next", spoken_at=1.0)
        assert cmd_file.read_text(encoding="utf-8") == "landscape_next @1.000\tlandscape next\n"

    def test_mute_beats_the_suspend_exemption(self, tmp_path: Path):
        cmd_file = tmp_path / "cmd.txt"
        vc = _controller(tmp_path)
        vc.suspend()
        vc.mute()
        vc._write_spoken("play", spoken_at=1.0)
        assert not cmd_file.exists()


def test_the_hosted_apps_action_names_are_the_satellites_filter_words_in_each_form_heard(tmp_path):
    vc = VoiceController(
        cmd_file=tmp_path / "cmd.txt",
        settings=VoiceControlConfig(enabled=True, model_path="unused"),
        hosted=HostedVoice(vocabulary=HostedVocabulary(
            actions_heard_as=(("alpha", ("alpha", "al fa")),))),
    )

    assert {phrase: vc.commands[phrase] for phrase in ("alpha", "al fa", "portrait alpha")} == {
        "alpha": set_command("satellites", "alpha"), "al fa": set_command("satellites", "alpha"),
        "portrait alpha": set_command("portrait", "alpha")}


def test_a_phrase_of_the_hosted_apps_is_heard_and_handed_on_as_said_to_its_satellite(tmp_path):
    vc = VoiceController(
        cmd_file=tmp_path / "cmd.txt",
        settings=VoiceControlConfig(enabled=True, model_path="unused"),
        hosted=HostedVoice(vocabulary=HostedVocabulary(frozenset({"fabricated order"}))),
    )

    vc.handle_heard(_as_voice_core_heard(Recognition(phrase="landscape fabricated order")))

    assert (tmp_path / "cmd.txt").read_text(encoding="utf-8") == (
        "landscape_say_fabricated_order @1.000\tlandscape fabricated order\n")


def _said_in_the_line_written_for(tmp_path, vocabulary: HostedVocabulary, phrase: str) -> str:
    vc = VoiceController(
        cmd_file=tmp_path / "cmd.txt",
        settings=VoiceControlConfig(enabled=True, model_path="unused"),
        hosted=HostedVoice(vocabulary=vocabulary),
    )

    vc.handle_heard(_as_voice_core_heard(Recognition(phrase=phrase)))

    [line] = (tmp_path / "cmd.txt").read_text(encoding="utf-8").splitlines()
    return parse_command_line(line).said


@pytest.mark.parametrize(("heard", "shown"), [("al fa", "Alpha"), ("portrait al fa", "portrait Alpha"),
                                              ("al fa landscape", "Alpha landscape")])
def test_an_action_heard_by_another_spelling_is_shown_by_the_name_the_hosted_app_gives_it(
        tmp_path, heard, shown):
    vocabulary = HostedVocabulary(actions_heard_as=(("Alpha", ("Alpha", "al fa")),))

    assert _said_in_the_line_written_for(tmp_path, vocabulary, heard) == shown


@pytest.mark.parametrize(("heard", "shown"), [("animate as al fa", "animate as Alpha"),
                                              ("portrait animate as al fa", "portrait animate as Alpha")])
def test_a_phrase_of_the_hosted_apps_is_shown_as_the_hosted_app_writes_it(tmp_path, heard, shown):
    vocabulary = HostedVocabulary(frozenset({"animate as al fa"}),
                                  written_as=(("animate as al fa", "animate as Alpha"),))

    assert _said_in_the_line_written_for(tmp_path, vocabulary, heard) == shown


_THE_HOSTED_APP = HostedVocabulary(frozenset({"request", "gamma shelf"}), frozenset({"request"}),
                                   "Fabricated hint.")


class TestWhatIsSaidToASatelliteShowingOrigenerator:
    def _controller(self, tmp_path: Path, *, when_said=NOT_TOLD_WHEN) -> VoiceController:
        return VoiceController(
            cmd_file=tmp_path / "cmd.txt",
            settings=VoiceControlConfig(enabled=True, model_path="unused"),
            hosted=HostedVoice(vocabulary=_THE_HOSTED_APP, cmd_file=tmp_path / "origenerator_cmd.txt", when_said=when_said),
            clock=lambda: HELD_FROM,
        )

    def test_while_one_is_open_the_words_of_everything_said_are_wanted(self, tmp_path):
        vc = self._controller(tmp_path)

        vc.request_opened("landscape")

        assert vc.wants_words(_as_voice_core_heard(Recognition(phrase="landscape next")))
        assert vc.wants_words(_as_voice_core_heard(Recognition(unrecognized_text="alpha beta")))

    def test_the_words_of_an_open_request_go_to_its_satellite_and_are_acted_on_by_nothing_here(
            self, tmp_path):
        vc = self._controller(tmp_path)
        vc.request_opened("landscape")
        heard = _as_voice_core_heard(Recognition(phrase="landscape next"))

        vc.handle_heard(heard)
        vc.handle_speech("No feet.", heard)

        assert (tmp_path / "origenerator_cmd.txt").read_text(encoding="utf-8") == (
            "LANDSCAPE_SAY:No feet.\n")
        assert not (tmp_path / "cmd.txt").exists()

    def test_the_words_of_an_open_request_carry_when_they_were_said_to_an_app_taking_it(
            self, tmp_path):
        vc = self._controller(tmp_path, when_said=WhenSaid(" @{said_at_epoch_seconds}"))
        vc.request_opened("landscape")
        on_the_wall, spoken_at = time.time() - 2.0, time.monotonic() - 2.0
        heard = replace(_as_voice_core_heard(Recognition(phrase="landscape next")), spoken_at=spoken_at)

        vc.handle_speech("No feet.", heard)

        line = (tmp_path / "origenerator_cmd.txt").read_text(encoding="utf-8").strip()
        words, _, stamp = line.partition(" @")
        assert words == "LANDSCAPE_SAY:No feet."
        assert float(stamp) == pytest.approx(on_the_wall, abs=0.1)

    @pytest.mark.parametrize(("phrase", "command"), [("stop", "relief_omnipause"), ("quit", "quit")])
    def test_what_a_paused_app_still_hears_is_still_a_command_while_one_is_open(
            self, tmp_path, phrase, command):
        vc = self._controller(tmp_path)
        vc.request_opened("landscape")
        heard = _as_voice_core_heard(Recognition(phrase=phrase))

        wanted = vc.wants_words(heard)
        vc.handle_heard(heard)

        assert not wanted
        [line] = (tmp_path / "cmd.txt").read_text(encoding="utf-8").splitlines()
        assert parse_command_line(line).command == command

    def test_once_it_is_closed_what_is_said_is_a_command_again(self, tmp_path):
        vc = self._controller(tmp_path)
        vc.request_opened("landscape")

        vc.request_closed("landscape")
        vc.handle_heard(_as_voice_core_heard(Recognition(phrase="landscape next")))

        assert parse_command_line((tmp_path / "cmd.txt").read_text(
            encoding="utf-8").strip()).command == "landscape_next"

    def test_a_muted_app_takes_no_words_down_for_one(self, tmp_path):
        vc = self._controller(tmp_path)
        vc.request_opened("landscape")

        vc.mute()

        assert not vc.wants_words(_as_voice_core_heard(Recognition(unrecognized_text="alpha beta")))

    def test_its_words_said_before_omnipause_are_taken_down_though_heard_during_it(
            self, tmp_path):
        vc = self._controller(tmp_path)
        vc.request_opened("landscape")
        vc.suspend()

        assert vc.wants_words(replace(_as_voice_core_heard(Recognition(unrecognized_text="alpha beta")),
                                      spoken_at=HELD_FROM - 1))

    def test_one_said_whole_in_one_breath_goes_to_the_satellite_it_names(self, tmp_path):
        vc = self._controller(tmp_path)
        heard = _formed(Recognition(unconfirmed_phrase="landscape request",
                                    heard="landscape request no"))

        wanted = vc.wants_words(heard)
        vc.handle_heard(heard)
        vc.handle_speech("Landscape request, no feet, over.", heard)

        assert wanted
        assert (tmp_path / "origenerator_cmd.txt").read_text(encoding="utf-8") == (
            "LANDSCAPE_SAY:request, no feet, over.\n")
        assert not vc.accept_what_it_was_not_sure_of()

    def test_one_its_words_do_not_bear_out_is_reported_as_any_other_miss(self, tmp_path):
        vc = self._controller(tmp_path)
        heard = _formed(Recognition(unconfirmed_phrase="landscape request",
                                    heard="landscape request no"))

        vc.handle_heard(heard)
        vc.handle_speech("Landscape reset.", heard)

        assert not (tmp_path / "origenerator_cmd.txt").exists()
        assert vc.accept_what_it_was_not_sure_of()

    def test_a_reading_it_could_not_place_led_by_such_a_satellite_has_its_words_taken_down(
            self, tmp_path):
        vc = self._controller(tmp_path)

        assert vc.wants_words(_as_voice_core_heard(Recognition(unrecognized_text="portrait gamma",
                                                 heard="portrait gamma")))

    def test_words_of_it_that_are_one_of_the_apps_phrases_go_on_as_that_command(self, tmp_path):
        vc = self._controller(tmp_path)
        heard = _formed(Recognition(unrecognized_text="portrait gamma", heard="portrait gamma"))

        vc.handle_heard(heard)
        vc.handle_speech("Portrait gamma shelf.", heard)

        assert parse_command_line((tmp_path / "cmd.txt").read_text(
            encoding="utf-8").strip()).command == "portrait_say_gamma_shelf"

    @pytest.mark.parametrize("words", ["Portrait next.", "Portrait gamma."])
    def test_words_of_it_that_are_none_of_the_apps_phrases_go_nowhere(self, tmp_path, words):
        vc = self._controller(tmp_path)
        heard = _formed(Recognition(unrecognized_text="portrait gamma", heard="portrait gamma"))

        vc.handle_heard(heard)
        vc.handle_speech(words, heard)

        assert not (tmp_path / "cmd.txt").exists()
        assert not (tmp_path / "origenerator_cmd.txt").exists()

    def test_the_listener_takes_words_down_when_asked_with_the_hint_the_app_gave(self, tmp_path):
        vc = self._controller(tmp_path)

        assert (vc.listener_events.speech, vc.listener_events.wants_words) == (
            vc.handle_speech, vc.wants_words)
        assert vc.engines.take_down is not None
        assert vc.listener_settings.speech_hint == "Fabricated hint."


def test_a_session_whose_hosted_app_opens_no_requests_takes_nothing_down(tmp_path):
    vc = VoiceController(
        cmd_file=tmp_path / "cmd.txt",
        settings=VoiceControlConfig(enabled=True, model_path="unused"),
    )

    assert (vc.listener_events.speech, vc.engines.take_down) == (None, None)
