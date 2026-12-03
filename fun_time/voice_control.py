from __future__ import annotations

import logging
import re
import threading
import time
from bisect import bisect_right
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from funestra.as_he_reads_it import as_he_reads_it
from funestra.file_channel import append_command
from funestra.said_to_a_funestra import UNRECOGNIZED
from shared_ui.message_shape import answering_what_he_said
from voice_core.commands import CommandRules
from voice_core.listener import CommandListener, ListenerEvents, ListenerSettings, engines_for
from voice_core.listening import Heard

from fun_time.command_bell import ring as ring_the_command_bell
from fun_time.command_value import SAY, parse_command
from fun_time.config import VoiceControlConfig
from fun_time.event_log import (
    SOURCE_LANDSCAPE,
    SOURCE_MAIN,
    SOURCE_PORTRAIT,
    SOURCE_SYSTEM,
    flash_message,
    list_message,
)
from fun_time.filter_vocab import filter_voice_commands
from fun_time.fun_time_funestras import FunTimeFunestra
from fun_time.hosted_contract import (
    NO_HOSTED_VOCABULARY,
    NOT_TOLD_WHEN,
    HostedVocabulary,
    WhenSaid,
    said_to_the_hosted_app,
    with_when_said,
)
from fun_time.unlogged_messages import flash_unlogged
from fun_time.voice_commands import (
    GENAU_SAID,
    build_voice_commands,
    format_spoken_command,
)

logger = logging.getLogger(__name__)

WORKING_ON_IT = "Figuring out what you said..."
DID_NOT_CATCH_IT = "couldn't catch what you said"
NOTHING_TO_ACCEPT = "Nothing to accept"
PRESS_ENTER_TO_ACCEPT = "(press Enter to accept)"


def _words(text: str | None) -> list[str]:
    return re.findall(r"[a-z']+", (text or "").lower())


def _without_its_first_word(text: str) -> str:
    return re.sub(r"^\W*[\w']+\W*", "", text, count=1)


def _how_many(words: str) -> str:
    count = len(words.split())
    return f"{count} word{'' if count == 1 else 's'}"


_THE_ONE_FUNESTRA_A_WORD_NAMES: dict[str, str] = {
    "portrait": SOURCE_PORTRAIT,
    "landscape": SOURCE_LANDSCAPE,
    "main": SOURCE_MAIN,
}


def _where_the_speaker_is_looking(text: str) -> str:
    for word in text.lower().split():
        source = _THE_ONE_FUNESTRA_A_WORD_NAMES.get(word)
        if source is not None:
            return source
    return SOURCE_SYSTEM


SPOKEN_FOR_THE_KEYS_A_PAUSE_LEAVES_LIVE: frozenset[str] = frozenset({"play", "quit", "relief_omnipause"})
THE_HEADSETS_FOUR: frozenset[str] = frozenset({"enter_vr", "exit_vr", "recenter_view", "vr_reset"})
SUSPEND_EXEMPT_COMMANDS: frozenset[str] = SPOKEN_FOR_THE_KEYS_A_PAUSE_LEAVES_LIVE | THE_HEADSETS_FOUR


@dataclass(frozen=True)
class VoiceHold:
    heard: frozenset[str]
    ignored_while: str


DURING_OMNIPAUSE = VoiceHold(SUSPEND_EXEMPT_COMMANDS, "during OmniPause")
WHILE_NOT_WEARING_HEADSET = VoiceHold(frozenset({"quit"}), "while not wearing headset")


class VoiceHolds:
    def __init__(self) -> None:
        self._changes: list[tuple[float, VoiceHold | None]] = []

    @property
    def now(self) -> VoiceHold | None:
        return self._changes[-1][1] if self._changes else None

    def change(self, hold: VoiceHold | None, *, at: float) -> None:
        if hold != self.now:
            self._changes.append((at, hold))

    def when(self, moment: float) -> VoiceHold | None:
        changes_by_then = bisect_right(self._changes, moment, key=lambda change: change[0])
        return self._changes[changes_by_then - 1][1] if changes_by_then else None


def _costs_too_much_for_a_second_best_reading(command: str) -> bool:
    return (
        command in {"quit", "relief_omnipause", "robot_hand_park"}
        or command.endswith("_reset")
    )


def _written(phrase: str) -> str | None:
    friendly = as_he_reads_it(phrase)
    return friendly if friendly != phrase else None


def _said_in(phrase: str) -> str | None:
    return "de" if any(said in phrase for said in GENAU_SAID) else None


def command_rules(commands: Mapping[str, str], *, confidence_threshold: float,
                  confirm_commands: bool) -> CommandRules:
    too_urgent_for_a_second_opinion = frozenset(
        phrase for phrase, command in commands.items() if command == "relief_omnipause")
    return CommandRules(
        phrases=frozenset(commands),
        never_repaired=lambda phrase: _costs_too_much_for_a_second_best_reading(commands[phrase]),
        confidence_threshold=confidence_threshold,
        stands_alone=(too_urgent_for_a_second_opinion if confirm_commands
                      else frozenset(commands)).__contains__,
        written=_written,
        said_in=_said_in,
    )


@dataclass(frozen=True)
class _MissLine:
    logged: str
    shown: str
    then: str = ""


_NOT_SURE_ENOUGH = _MissLine("not sure enough of a command", "not sure enough of",
                             PRESS_ENTER_TO_ACCEPT)
_NO_COMMAND = _MissLine(UNRECOGNIZED, UNRECOGNIZED)
_TOO_QUIET = _MissLine("too quiet to act on", "too quiet to act on")


@dataclass(frozen=True)
class _NotSureOf:
    phrase: str
    spoken_at: float


@dataclass(frozen=True)
class HostedVoice:
    vocabulary: HostedVocabulary = NO_HOSTED_VOCABULARY
    cmd_file: Path | str | None = None
    when_said: WhenSaid = NOT_TOLD_WHEN


NO_HOSTED_VOICE = HostedVoice()


class VoiceController:
    def __init__(
        self,
        *,
        cmd_file: Path | str,
        settings: VoiceControlConfig,
        verifying_listener: Callable[[bytes, str], str] | None = None,
        hosted: HostedVoice = NO_HOSTED_VOICE,
        clock: Callable[[], float] = time.monotonic,
        ring: Callable[[Path], object] = ring_the_command_bell,
    ) -> None:
        self.cmd_file = Path(cmd_file)
        self._ring = ring
        hosted_vocabulary = hosted.vocabulary
        self.commands = build_voice_commands(
            origenerator_phrases=hosted_vocabulary.phrases,
            filter_commands=filter_voice_commands(dict(hosted_vocabulary.actions_heard_as)))
        self.hosted = hosted_vocabulary
        self._hosted_cmd_file = hosted.cmd_file
        self._hosted_when_said = hosted.when_said
        self._request_satellite: str | None = None
        self._muted = threading.Event()
        self._clock = clock
        self._holds = VoiceHolds()
        self._not_sure_of: _NotSureOf | None = None
        self._not_sure_of_lock = threading.Lock()
        self._words_forming = False
        self.done_starting = threading.Event()
        self.active_funestra: Callable[[], int | None] = lambda: None
        self.listener_settings = ListenerSettings(
            model_name=settings.model_path,
            device_name=settings.device_name,
            sample_rate=settings.sample_rate,
            caption_misses=True,
            miss_dir=self.cmd_file.parent / "voice_misses",
            speech_hint=hosted_vocabulary.speech_hint,
        )
        takes_requests = bool(hosted_vocabulary.openers)
        self.listener_events = ListenerEvents(
            heard=self.handle_heard,
            partial=self._say_it_is_being_worked_on,
            recovered=self._announce_the_microphone_is_back,
            listening=self.done_starting.set,
            keeps_misses=self._is_listening,
            muted=self._muted.is_set,
            speech=self.handle_speech if takes_requests else None,
            wants_words=self.wants_words if takes_requests else None,
        )
        rules = command_rules(self.commands, confidence_threshold=settings.confidence_threshold,
                              confirm_commands=settings.confirm_commands)
        self.engines = engines_for(rules, self.listener_events, clock=clock,
                                   verifying_listener=verifying_listener)
        self._listener = CommandListener(rules, self.listener_settings, self.listener_events,
                                         self.engines)

    def request_opened(self, satellite: str) -> None:
        self._request_satellite = satellite

    def request_closed(self, satellite: str) -> None:
        if self._request_satellite == satellite:
            self._request_satellite = None

    def _satellite_taking_a_request(self) -> str | None:
        satellite = self._request_satellite
        return satellite if satellite in FunTimeFunestra.SATELLITE_LABELS else None

    def _heard_through_a_request(self, heard: Heard) -> bool:
        phrase = heard.recognition.phrase
        return bool(phrase) and self.commands[phrase] in SUSPEND_EXEMPT_COMMANDS

    def _hosted_satellite_leading(self, text: str | None) -> str | None:
        said = _words(text)
        return said[0] if said and said[0] in FunTimeFunestra.SATELLITE_LABELS else None

    def _satellite_a_request_opens_on(self, text: str | None) -> str | None:
        match _words(text):
            case [_, opener, *_] if opener in self.hosted.openers:
                return self._hosted_satellite_leading(text)
        return None

    def wants_words(self, heard: Heard) -> bool:
        if not self._listened_to_when(heard.spoken_at):
            return False
        if self._satellite_taking_a_request() is not None:
            return not self._heard_through_a_request(heard)
        recognition = heard.recognition
        if recognition.phrase:
            return False
        if recognition.unrecognized_text is not None:
            return self._hosted_satellite_leading(recognition.heard) is not None
        return self._satellite_a_request_opens_on(recognition.heard) is not None

    def handle_speech(self, words: str, heard: Heard) -> None:
        satellite = self._satellite_taking_a_request()
        if satellite is not None:
            self._tell_the_hosted_app(satellite, words, heard)
            return
        satellite = self._satellite_a_request_opens_on(words)
        if satellite is not None:
            self._tell_the_hosted_app(satellite, _without_its_first_word(words), heard)
            return
        phrase = " ".join(_words(words))
        if self._said_to_a_hosted_satellite(phrase):
            self._hand_on(phrase, spoken_at=heard.spoken_at)
            return
        self._report_a_miss(heard)

    def _tell_the_hosted_app(self, satellite: str, words: str, heard: Heard) -> None:
        append_command(self._hosted_cmd_file, with_when_said(
            said_to_the_hosted_app(satellite, words), heard.spoken_at, self._hosted_when_said))

    def _said_to_a_hosted_satellite(self, phrase: str) -> bool:
        said = parse_command(self.commands.get(phrase, ""))
        return said.action == SAY and said.said_to in FunTimeFunestra.SATELLITE_LABELS

    @property
    def is_muted(self) -> bool:
        return self._muted.is_set()

    def _is_listening(self) -> bool:
        return not self._muted.is_set() and self._holds.now is None

    def _listened_to_when(self, spoken_at: float) -> bool:
        return not self._muted.is_set() and self._holds.when(spoken_at) is None

    def mute(self) -> None:
        self._muted.set()
        with self._not_sure_of_lock:
            self._not_sure_of = None

    def unmute(self) -> None:
        self._muted.clear()

    def suspend(self, hold: VoiceHold = DURING_OMNIPAUSE) -> None:
        self._holds.change(hold, at=self._clock())

    def unsuspend(self) -> None:
        self._holds.change(None, at=self._clock())

    def _write_spoken(self, phrase: str, *, spoken_at: float) -> bool:
        command = self.commands[phrase]
        if self._muted.is_set():
            return False
        hold = self._holds.when(spoken_at)
        if hold is not None and command not in hold.heard:
            return False
        written = append_command(self.cmd_file, format_spoken_command(
            command, spoken_at=spoken_at, said=as_he_reads_it(phrase)))
        if written:
            self._ring(self.cmd_file)
        return written

    def handle_heard(self, heard: Heard) -> None:
        with answering_what_he_said():
            self._answer_what_was_heard(heard)

    def _answer_what_was_heard(self, heard: Heard) -> None:
        if self.wants_words(heard):
            return
        if heard.recognition.phrase:
            self._hand_on(heard.recognition.phrase, spoken_at=heard.spoken_at)
            return
        self._report_a_miss(heard)

    def _report_a_miss(self, heard: Heard) -> None:
        recognition = heard.recognition
        if not heard.words_formed or self._muted.is_set():
            return
        doubted = recognition.refused_phrase or recognition.unconfirmed_phrase
        if doubted:
            if self._listened_to_when(heard.spoken_at):
                with self._not_sure_of_lock:
                    self._not_sure_of = _NotSureOf(doubted, heard.spoken_at)
            self._report_words(_NOT_SURE_ENOUGH, as_he_reads_it(doubted), heard_text=doubted,
                               spoken_at=heard.spoken_at)
        elif recognition.unrecognized_text:
            self._report_words(_NO_COMMAND, recognition.unrecognized_text,
                               heard_text=recognition.unrecognized_text,
                               spoken_at=heard.spoken_at)
        elif recognition.silent_reading:
            self._report_words(_TOO_QUIET, recognition.silent_reading,
                               heard_text=recognition.silent_reading, spoken_at=heard.spoken_at)
        else:
            flash_message(logger, DID_NOT_CATCH_IT, source=SOURCE_SYSTEM, level=logging.WARNING)

    def accept_what_it_was_not_sure_of(self) -> bool:
        with self._not_sure_of_lock:
            not_sure_of, self._not_sure_of = self._not_sure_of, None
        if not_sure_of is None:
            return False
        self._hand_on(not_sure_of.phrase, spoken_at=not_sure_of.spoken_at)
        return True

    def _hand_on(self, phrase: str, *, spoken_at: float) -> None:
        written = self._write_spoken(phrase, spoken_at=spoken_at)
        hold = self._holds.when(spoken_at)
        if not written and hold is not None and not self._muted.is_set():
            flash_message(logger, f"ignored {hold.ignored_while}: {as_he_reads_it(phrase)}",
                   source=parse_command(self.commands[phrase]).message_source(
                       self.active_funestra()),
                   level=logging.WARNING)

    def _report_words(self, line: _MissLine, words: str, *, heard_text: str,
                      spoken_at: float) -> None:
        source = _where_the_speaker_is_looking(heard_text)
        after = f" {line.then}" if line.then else ""
        list_message(logger, f"{line.logged} ({_how_many(words)}){after}", source=source,
                     level=logging.WARNING, spoken_at=spoken_at)
        flash_unlogged(self.cmd_file.parent, f"{line.shown}: {words}{after}", source=source,
                       level=logging.WARNING, spoken_at=spoken_at)

    def _say_it_is_being_worked_on(self, forming: str) -> None:
        if forming and not self._words_forming and self._is_listening():
            with answering_what_he_said():
                flash_message(logger, WORKING_ON_IT, source=SOURCE_SYSTEM)
        self._words_forming = bool(forming)

    def _announce_the_microphone_is_back(self) -> None:
        flash_message(logger, "Voice control: audio from the microphone resumed", source=SOURCE_SYSTEM)

    def stop(self) -> None:
        self._listener.stop()

    def run(self) -> None:
        try:
            self._listener.run()
            logger.info("Voice control stopped")
        except Exception:
            logger.exception("Voice control thread crashed")
        finally:
            self.done_starting.set()


class AppVoice:
    def __init__(self) -> None:
        self.controller: VoiceController | None = None
        self.headset_off = False

    @property
    def active(self) -> bool:
        return self.controller is not None and not self.controller.is_muted

    def hold(self, *, paused: bool) -> VoiceHold | None:
        if self.headset_off:
            return WHILE_NOT_WEARING_HEADSET
        if paused:
            return DURING_OMNIPAUSE
        return None

    def suspend_as_the_app_is(self, *, paused: bool) -> None:
        if self.controller is None:
            return
        hold = self.hold(paused=paused)
        if hold is None:
            self.controller.unsuspend()
        else:
            self.controller.suspend(hold)

    def headset_is(self, *, off: bool) -> bool:
        if off == self.headset_off:
            return False
        self.headset_off = off
        return True

    def toggle(self, command: str) -> bool | None:
        if self.controller is None:
            return None
        if command == "voice_off":
            self.controller.mute()
        elif self.controller.is_muted:
            self.controller.unmute()
        else:
            self.controller.mute()
        return self.controller.is_muted

    def request_news(self, satellite: str, opened: bool) -> None:
        if self.controller is None:
            return
        if opened:
            self.controller.request_opened(satellite)
        else:
            self.controller.request_closed(satellite)

    def accept(self) -> bool:
        return (self.controller is not None
                and self.controller.accept_what_it_was_not_sure_of())
