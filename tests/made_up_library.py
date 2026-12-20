from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from app_support import haglio_settings, library_layout, library_plays

from fun_time.config import ProjectConfig, flicks_word, genaus_sounds, vr_as_it_was_made

SETTINGS_NAME = "haglio_settings.json"


def made_up_library(root: Path) -> Path:
    library = root / "library"
    for folder in library_plays.folders_played(library, flicks_word()):
        (folder / library_layout.FLAT).mkdir(parents=True, exist_ok=True)
    vr_as_it_was_made(library, flicks_word()).mkdir(parents=True, exist_ok=True)
    genaus_sounds(library).mkdir(parents=True, exist_ok=True)
    for folder in library_plays.folders_played(library, library_layout.VIDEOS):
        folder.mkdir(parents=True, exist_ok=True)
    return library


def with_a_made_up_library(config: ProjectConfig, root: Path) -> ProjectConfig:
    return replace(config, paths=replace(config.paths, library=made_up_library(root)))


def settings_of_a_reorganized_library(library: Path | str, **the_rest: object) -> dict:
    return {**haglio_settings.load(), "library_root": str(library), "library_reorganized": True, **the_rest}


def write_settings_naming(folder: Path, library: Path, **the_rest: object) -> Path:
    settings = folder / SETTINGS_NAME
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(json.dumps(settings_of_a_reorganized_library(library, **the_rest)), encoding="utf-8")
    return settings


def the_library_is_reorganized(monkeypatch, library: Path) -> Path:
    monkeypatch.setenv(haglio_settings.SETTINGS_ENV, str(write_settings_naming(library.parent, library)))
    return library


def a_made_up_library_in_the_settings(monkeypatch, root: Path) -> Path:
    return the_library_is_reorganized(monkeypatch, made_up_library(root))


def the_flicks_are_called_pips(monkeypatch, folder: Path) -> None:
    settings = folder / SETTINGS_NAME
    settings.write_text(json.dumps({**haglio_settings.load(),
                                    "genau_flick_words": {"one": "pip", "many": "pips"}}),
                        encoding="utf-8")
    monkeypatch.setenv(haglio_settings.SETTINGS_ENV, str(settings))


def a_folder_genau_plays_flicks_from(library: Path, *, made_by_a_model: bool, geometry: str = "landscape") -> Path:
    place = library_layout.Place(
        library_layout.ENHANCED if made_by_a_model else library_layout.ORIGINALS,
        flicks_word(), library_layout.FLAT, geometry,
        *((library_layout.AI, library_layout.ORIGENERATOR, "example model") if made_by_a_model
          else (library_layout.NON_AI, library_layout.GENAUMACHER, "example studio")))
    folder = place.folder_in(library, library_layout.ITEMS)
    folder.mkdir(parents=True, exist_ok=True)
    return folder
