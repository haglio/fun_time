from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from typing import NamedTuple

from funestra.said_to_a_funestra import aimed_at
from funestra.video_families import normalized_text

from .command_value import set_command

Acts = Mapping[str, tuple[str, ...]]

_SCOPE_TOKENS: tuple[str, ...] = ("satellites", "portrait", "landscape")


class Said(NamedTuple):
    phrase: str
    written: str
    command: str


def named_first_or_last(funestra_word: str, words: str, command: str) -> dict[str, str]:
    return dict.fromkeys(aimed_at(funestra_word, words), command)


def aimed_each_way(heard: str, written: str, scopes: tuple[str, ...],
                   command_for: Callable[[str], str]) -> Iterator[Said]:
    for scope in scopes:
        for phrase, aimed_written in zip(aimed_at(scope, heard), aimed_at(scope, written), strict=True):
            yield Said(phrase, aimed_written, command_for(scope))


def _filters_said(acts: Acts) -> Iterator[Said]:
    for query, forms in acts.items():
        for heard in map(normalized_text, forms):
            yield Said(heard, query, set_command("satellites", query))
            yield from aimed_each_way(heard, query, _SCOPE_TOKENS,
                                      lambda satellite, query=query: set_command(satellite, query))


def filter_voice_commands(acts: Acts) -> dict[str, str]:
    return {said.phrase: said.command for said in _filters_said(acts)}


def filters_written(acts: Acts) -> list[Said]:
    return list(_filters_said(acts))


def set_commands_for_scope(scope: str, acts: Acts) -> tuple[str, ...]:
    return tuple(set_command(scope, query) for query in acts)


def display_forms(acts: Acts) -> tuple[str, ...]:
    return tuple(acts)
