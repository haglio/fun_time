from __future__ import annotations

import logging
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from funestra.hud_kinds import FILL_HEIGHT_COMMAND
from funestra.said_to_a_funestra import SAID_TO_A_FUNESTRA, aimed_at

from fun_time.filter_vocab import named_first_or_last

from .command_value import main_funestras_own, say_command
from .content import Noun, genau_flick_noun, load_content
from .crown import Crown
from .fun_time_funestras import FunTimeFunestra

logger = logging.getLogger(__name__)

_SPOKEN_AT_SEP = " @"
_PRESSED_AT_SEP = " #"
_SENT_AT_SEP = " !"
_SAID_SEP = "\t"
_MOST_SECONDS = 60


@dataclass(frozen=True)
class CommandLine:
    command: str
    spoken_at: float | None = None
    said: str = ""
    pressed_at: float | None = None
    already_sent: bool = False


def format_spoken_command(command: str, *, spoken_at: float, said: str) -> str:
    return f"{command}{_SPOKEN_AT_SEP}{spoken_at:.3f}{_SAID_SEP}{said}"


def format_pressed_command(command: str, pressed_at: float) -> str:
    return f"{command}{_PRESSED_AT_SEP}{pressed_at:.3f}"


def parse_command_line(line: str) -> CommandLine:
    stamped, _, said = line.partition(_SAID_SEP)
    command, spoken_at = _stamp_off(stamped, _SPOKEN_AT_SEP)
    if spoken_at is not None:
        return CommandLine(command, spoken_at, said)
    command, sent_at = _stamp_off(line, _SENT_AT_SEP)
    if sent_at is not None:
        return CommandLine(command, pressed_at=sent_at, already_sent=True)
    command, pressed_at = _stamp_off(line, _PRESSED_AT_SEP)
    return CommandLine(command, pressed_at=pressed_at)


def _stamp_off(line: str, separator: str) -> tuple[str, float | None]:
    command, found, stamp = line.rpartition(separator)
    if not found:
        return line, None
    try:
        return command, float(stamp)
    except ValueError:
        return line, None


GENAU_SAID: tuple[str, ...] = ("genau", "go now")
RELIEF_SAID_IN_A_HURRY = "stop"
_SATELLITE_NAMES = tuple(funestra.label for funestra in FunTimeFunestra.SATELLITES)
_SATELLITE_WORDS = (*_SATELLITE_NAMES, "satellites")
SPECIAL_COLLECTIONS = ("favorites", "enhanced")


_ANSWERED_BY_ALL: Mapping[str, str] = MappingProxyType({
    **{verb: verb for collection in SPECIAL_COLLECTIONS
       for verb in (f"{collection}_on", f"{collection}_off")},
    "reset": "all_reset",
})
_BARE_ON_THE_MAIN = "cycle_version"


def _said_to_a_funestra(commands: dict[str, str]) -> None:
    for phrase, verb in SAID_TO_A_FUNESTRA.items():
        on_the_main = main_funestras_own(verb)
        commands[phrase] = on_the_main if verb == _BARE_ON_THE_MAIN else f"active_{verb}"
        for satellite in _SATELLITE_WORDS:
            commands.update(dict.fromkeys(aimed_at(satellite, phrase), f"{satellite}_{verb}"))
        if on_the_main is not None:
            commands.update(dict.fromkeys(aimed_at("main", phrase), on_the_main))
        if verb in _ANSWERED_BY_ALL:
            commands.update(named_first_or_last("all", phrase, _ANSWERED_BY_ALL[verb]))


def _mode_and_reference_phrases(commands: dict[str, str]) -> None:
    for crown in Crown:
        commands.update(named_first_or_last(crown, "crown", crown.command))
    commands.update(named_first_or_last("main", "kino mode", "main_kino_activate"))

    for _ref_phrase in ("help", "reference", "hot keys", "voice commands"):
        commands[_ref_phrase] = "help_reference"
        commands[f"close {_ref_phrase}"] = "help_reference_close"


def _number_phrases(commands: dict[str, str], flick: str) -> None:
    _NUMBER_WORDS: dict[str, int] = {
        "zero": 0, "ten": 10, "twenty": 20, "thirty": 30, "forty": 40,
        "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
        "one hundred": 100,
    }

    _NUMERIC_PREFIXES: dict[str, str] = {
        "amp": "robot_hand_amp",
        "center": "robot_hand_center",
        "speed": "robot_hand_speed",
    }

    for _word, _value in _NUMBER_WORDS.items():
        for _prefix, _cmd_prefix in _NUMERIC_PREFIXES.items():
            commands[f"{_prefix} {_word}"] = f"{_cmd_prefix}_{_value}"

    _SPOKEN_ONES: dict[str, int] = {
        "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
        "six": 6, "seven": 7, "eight": 8, "nine": 9,
    }
    _SPOKEN_TEENS: dict[str, int] = {
        "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
        "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
    }
    _SPOKEN_TENS: dict[str, int] = {
        "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
    }


    def _spoken_seconds() -> dict[str, int]:
        words = {**_SPOKEN_ONES, **_SPOKEN_TEENS}
        for _tens_word, _tens in _SPOKEN_TENS.items():
            words[_tens_word] = _tens
            if _tens < _MOST_SECONDS:
                for _ones_word, _ones in _SPOKEN_ONES.items():
                    words[f"{_tens_word} {_ones_word}"] = _tens + _ones
        return words


    for _word, _value in _spoken_seconds().items():
        commands[f"{flick} seconds {_word}"] = f"genau_flick_seconds_{_value}"

    _EXTREMES: dict[str, int] = {"min": 0, "max": 100}
    for _label, _value in _EXTREMES.items():
        for _prefix in ("amp", "center"):
            commands[f"{_label} {_prefix}"] = f"{_NUMERIC_PREFIXES[_prefix]}_{_value}"


def build_voice_commands(
    *,
    filter_commands: Mapping[str, str] = MappingProxyType({}),
    clip_jump_phrases: tuple[str, ...] | None = None,
    flick_flip_phrases: tuple[str, ...] | None = None,
    fill_height_phrases: tuple[str, ...] | None = None,
    origenerator_phrases: Collection[str] = (),
    genau_flick_words: Noun | None = None,
) -> Mapping[str, str]:
    flick = (genau_flick_words or genau_flick_noun()).one
    commands: dict[str, str] = {
        "quit": "quit",
        "enter vr": "enter_vr",
        "enter v r": "enter_vr",
        "exit vr": "exit_vr",
        "exit v r": "exit_vr",
        "vr reset": "vr_reset",
        "v r reset": "vr_reset",
        "pause": "pause",
        "play": "play",
        "resume": "play",
        "un pause": "play",
        "omni pause": "pause",
        "omni play": "play",
        "relief omni pause": "relief_omnipause",
        RELIEF_SAID_IN_A_HURRY: "relief_omnipause",
        "park": "robot_hand_park",
        "park it": "robot_hand_park",
        "o s r two control off": "robot_hand_park",
        "oh es are two control off": "robot_hand_park",
        "o s r two control on": "robot_hand_release",
        "oh es are two control on": "robot_hand_release",
        "un park": "robot_hand_release",

        **{phrase: "genau_activate" for said in GENAU_SAID for phrase in (said, f"{said} mode")},
        "kino": "kino_activate",
        "kino mode": "kino_activate",
        "start broker": "broker_start",
        "stop broker": "broker_stop",
        "projection": "projection_cycle",
        "cycle projection": "projection_cycle",
        "recenter": "recenter_view",
    "tilt up": "tilt_up",
    "tilt down": "tilt_down",
    "level": "tilt_reset",
        "save snippet": "genaumacher_save",
        f"save {flick}": "genaumacher_save",
        "record": "main_funestra_record_down",
        "snippet": "main_funestra_record_up",
        **dict.fromkeys(("end snippet", "no snippet", "snippet off"), "main_funestra_snippet_cancel"),
        "clips only": "main_funestra_length_clips",
        "full only": "main_funestra_length_full",
        "clips and full": "main_funestra_length_mixed",
        "full and clips": "main_funestra_length_mixed",
        "vr only": "main_projection_vr",
        "flat only": "main_projection_flat",
        "two d only": "main_projection_flat",
        "flat and vr": "main_projection_both",
        "vr and flat": "main_projection_both",
        "two d and vr": "main_projection_both",
        "vr and two d": "main_projection_both",
        "portrait only": "main_orientation_portrait",
        "only portrait": "main_orientation_portrait",
        "landscape only": "main_orientation_landscape",
        "only landscape": "main_orientation_landscape",
        "portrait and landscape": "main_orientation_both",
        "landscape and portrait": "main_orientation_both",
        "compilation": "main_funestra_compilation",
        "end compilation": "main_funestra_end_compilation",
        "full video": "main_funestra_full_vid",
        "full vid": "main_funestra_full_vid",
        "slow down": "speed_down",
        "speed down": "speed_down",
        "speed up": "speed_up",
        "amp down": "robot_hand_amplitude_down",
        "amp up": "robot_hand_amplitude_up",
        "center down": "robot_hand_center_down",
        "center up": "robot_hand_center_up",
        "next shape": "robot_hand_cycle_shape",
        "previous shape": "robot_hand_cycle_shape_prev",
        "human inspired": "robot_hand_toggle_learned",
        "human inspired on": "robot_hand_learned_on",
        "human inspired off": "robot_hand_learned_off",
        "hi on": "robot_hand_learned_on",
        "hi off": "robot_hand_learned_off",
        f"previous {flick}": "genau_prev_flick",
        f"next {flick}": "genau_next_flick",
        f"lock {flick}": "main_lock_on",
        f"unlock {flick}": "main_lock_off",
        "voice off": "voice_off",
        "mic off": "voice_off",
    }

    if clip_jump_phrases is None:
        clip_jump_phrases = tuple(load_content()["clip_jump_phrases"])
    commands.update(dict.fromkeys(clip_jump_phrases, "main_funestra_clip_jump"))
    if flick_flip_phrases is None:
        flick_flip_phrases = tuple(load_content()["flick_flip_phrases"])
    commands.update(dict.fromkeys(flick_flip_phrases, "genau_flip_ends"))
    if fill_height_phrases is None:
        fill_height_phrases = tuple(load_content()["fill_height_phrases"])
    commands.update(dict.fromkeys(fill_height_phrases, FILL_HEIGHT_COMMAND))
    _mode_and_reference_phrases(commands)
    _said_to_a_funestra(commands)
    _number_phrases(commands, flick)

    _shadowed = set(filter_commands) & set(commands)
    if _shadowed:
        logger.warning("These label names are already spoken commands, so saying one keeps its "
                       "command and filters nothing: %s", sorted(_shadowed))
    commands.update({phrase: command for phrase, command in filter_commands.items()
                     if phrase not in _shadowed})
    for _phrase in origenerator_phrases:
        _aimed = {} if _phrase in GENAU_SAID else {_phrase: say_command("active", _phrase)}
        for _satellite in _SATELLITE_WORDS:
            _aimed.update(named_first_or_last(_satellite, _phrase, say_command(_satellite, _phrase)))
        for _spoken, _said in _aimed.items():
            commands.setdefault(_spoken, _said)
    return MappingProxyType(commands)


VOICE_COMMANDS: Mapping[str, str] = build_voice_commands()


_AS_VOSK_HEARS_IT_AND_AS_HE_READS_IT: tuple[tuple[str, str], ...] = (
    ("go now", "genau"),
    ("hot keys", "hotkeys"),
    ("un mute", "unmute"),
    ("un pause", "unpause"),
    ("fun script", "funscript"),
    ("omni pause", "omnipause"),
    ("omni play", "omniplay"),
    ("un park", "unpark"),
    ("hi on", "HI on"),
    ("hi off", "HI off"),
    ("o s r two", "OSR2"),
    ("oh es are two", "OSR2"),
    ("v r", "VR"),
    ("vr", "VR"),
    ("two d", "2D"),
)


def friendly_voice(phrase: str) -> str:
    for raw, nice in _AS_VOSK_HEARS_IT_AND_AS_HE_READS_IT:
        phrase = phrase.replace(raw, nice)
    return phrase
