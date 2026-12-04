from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from app_support import haglio_settings, kino_folder
from app_support.flick_folder import flat_flicks_in

from fun_time.config import ProjectConfig

SETTINGS_NAME = "haglio_settings.json"


def genau_audio_beside(genau: Path) -> Path:
    return genau.parent / "genau_audio"


def made_up_genau(root: Path) -> Path:
    genau = root / "genau"
    flat_flicks_in(genau / "flicks").mkdir(parents=True, exist_ok=True)
    genau_audio_beside(genau).mkdir(parents=True, exist_ok=True)
    return genau


def with_made_up_genau(config: ProjectConfig, root: Path) -> ProjectConfig:
    genau = made_up_genau(root)
    return replace(config, paths=replace(
        config.paths, genau_dir=genau, genau_audio_dir=genau_audio_beside(genau)))


def write_settings_naming_genau(folder: Path, genau: Path, audio: Path, *,
                                kino: Path | None = None) -> Path:
    settings = folder / SETTINGS_NAME
    settings.write_text(json.dumps({
        **haglio_settings.load(), "genau_dir": str(genau), "genau_audio_dir": str(audio),
        **({} if kino is None else {"kino_dir": str(kino)}),
    }), encoding="utf-8")
    return settings


def made_up_kino(root: Path) -> Path:
    kino = root / "kino"
    for orientation in ("portrait", "landscape"):
        (kino_folder.upscales_in(kino) / orientation).mkdir(parents=True, exist_ok=True)
    kino_folder.trash_folder_in(kino).mkdir(parents=True, exist_ok=True)
    return kino


def kino_upscales_at(monkeypatch, root: Path) -> Path:
    kino = made_up_kino(root)
    settings = root / "kino_settings.json"
    settings.write_text(json.dumps({**haglio_settings.load(), "kino_dir": str(kino)}), encoding="utf-8")
    monkeypatch.setenv(haglio_settings.SETTINGS_ENV, str(settings))
    return kino_folder.upscales_in(kino)


def point_the_shared_settings_at(monkeypatch, genau: Path, audio: Path | None = None) -> None:
    settings = write_settings_naming_genau(genau.parent, genau, audio or genau_audio_beside(genau),
                                           kino=made_up_kino(genau.parent / "videos" / "videos"))
    monkeypatch.setenv(haglio_settings.SETTINGS_ENV, str(settings))


def settings_of_a_reorganized_library(library: Path | str, **the_rest: object) -> dict:
    return {**haglio_settings.load(), "library_root": str(library), "library_reorganized": True, **the_rest}


def the_library_is_reorganized(monkeypatch, library: Path) -> Path:
    settings = library.parent / "reorganized_settings.json"
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(json.dumps(settings_of_a_reorganized_library(library)), encoding="utf-8")
    monkeypatch.setenv(haglio_settings.SETTINGS_ENV, str(settings))
    return library


def the_flicks_are_called_pips(monkeypatch, folder: Path) -> None:
    settings = folder / SETTINGS_NAME
    settings.write_text(json.dumps({**haglio_settings.load(),
                                    "genau_flick_words": {"one": "pip", "many": "pips"}}),
                        encoding="utf-8")
    monkeypatch.setenv(haglio_settings.SETTINGS_ENV, str(settings))
