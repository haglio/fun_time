from __future__ import annotations

import logging
from collections.abc import Collection, Iterator, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from funestra.hud_kinds import FILL_HEIGHT_COMMAND
from funestra.said_to_a_funestra import SAID_TO_A_FUNESTRA, aimed_at
from funestra.said_to_either_app import (
    FUNSCRIPTS_SAID,
    GENAU_SAID,
    SAID_TO_EITHER_APP,
    said_to_genau,
)
from funestra.said_to_the_osr2 import SAID_TO_THE_OSR2

from fun_time.filter_vocab import Said, aimed_each_way, named_first_or_last

from .command_value import main_funestras_own, say_command
from .content import Noun, genau_flick_noun, load_content
from .crown import Crown
from .fun_time_funestras import FunTimeFunestra
from .osr2_section import OSR2

logger = logging.getLogger(__name__)

_SPOKEN_AT_SEP = " @"
_PRESSED_AT_SEP = " #"
_SENT_AT_SEP = " !"
_SAID_SEP = "\t"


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


def _crown_phrases(commands: dict[str, str]) -> None:
    for crown in Crown:
        commands.update(named_first_or_last(crown, "crown", crown.command))
    commands.update(named_first_or_last("main", "kino mode", "main_kino_activate"))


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
        **SAID_TO_EITHER_APP,
        **FUNSCRIPTS_SAID,
        **said_to_genau(flick),
        "enter vr": "enter_vr",
        "enter v r": "enter_vr",
        "exit vr": "exit_vr",
        "exit v r": "exit_vr",
        "vr reset": "vr_reset",
        "v r reset": "vr_reset",
        "start broker": "broker_start",
        "stop broker": "broker_stop",
        "projection": "projection_cycle",
        "cycle projection": "projection_cycle",
        "recenter": "recenter_view",
    "tilt up": "tilt_up",
    "tilt down": "tilt_down",
    "level": "tilt_reset",
        "save snippet": "genaumacher_save",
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
    _crown_phrases(commands)
    _said_to_a_funestra(commands)
    commands.update({said: f"{OSR2}_{verb}" for said, verb in SAID_TO_THE_OSR2.items()})

    _shadowed = set(filter_commands) & set(commands)
    if _shadowed:
        logger.warning("These label names are already spoken commands, so saying one keeps its "
                       "command and filters nothing: %s", sorted(_shadowed))
    commands.update({phrase: command for phrase, command in filter_commands.items()
                     if phrase not in _shadowed})
    for said in hosted_said(origenerator_phrases):
        commands.setdefault(said.phrase, said.command)
    return MappingProxyType(commands)


def hosted_said(phrases: Collection[str],
                written_as: Mapping[str, str] = MappingProxyType({})) -> Iterator[Said]:
    for phrase in phrases:
        written = written_as.get(phrase, phrase)
        if phrase not in GENAU_SAID:
            yield Said(phrase, written, say_command("active", phrase))
        yield from aimed_each_way(phrase, written, _SATELLITE_WORDS,
                                  lambda satellite, phrase=phrase: say_command(satellite, phrase))


VOICE_COMMANDS: Mapping[str, str] = build_voice_commands()
