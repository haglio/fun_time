from __future__ import annotations

import argparse
import logging
import math
import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pygame
from app_support.cli import preparse_config_path
from app_support.logging_utils import configure_logging, install_exception_logging
from app_support.threading_utils import start_daemon_thread
from app_support.video_names import strip_processing_suffixes
from funestra.audio_outputs import Output, pick_output
from funestra.file_channel import read_paused_state
from pygame._sdl2.audio import get_audio_device_names

from .audio_companion_runtime import AudioCompanionRuntime
from .audio_volume import MAX_VOLUME, read_volume
from .config import load_config
from .sound_wake import listen_for_the_session
from .win32_desktop import on_hidden_desktop

SUPPORTED_EXTS = [".mp3", ".wav", ".ogg", ".flac", ".m4a"]


def build_parser(config) -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Play Genau companion audio.")
    ap.add_argument("--config", help="Path to a JSON config file.")
    ap.add_argument("--audio-folder", default=str(config.paths.genau_sounds))
    ap.add_argument("--host", default=config.audio_companion.host)
    ap.add_argument("--port", type=int, default=config.audio_companion.port)
    ap.add_argument("--mode-file", default=str(config.broker_mode_file))
    ap.add_argument("--paused-file", default=str(config.audio_paused_file))
    ap.add_argument("--volume-file", default=str(config.audio_volume_file))
    ap.add_argument("--audio-device", default=None,
                    help="Play on the output whose name contains this (a headset), "
                         "rather than the default device")
    return ap


def _the_output_the_funestras_pick(wanted: str) -> str | None:
    pygame.mixer.init(devicename=None)
    try:
        outputs = [Output(str(name), str(name)) for name in get_audio_device_names(False)]
    finally:
        pygame.mixer.quit()
    picked = pick_output(outputs, wanted)
    return picked.handle if picked else None


def init_mixer(wanted: str | None) -> str | None:
    device = _the_output_the_funestras_pick(wanted) if wanted else None
    pygame.mixer.init(devicename=device)
    return device


def silenced_for_a_hidden_or_test_run() -> bool:
    return os.environ.get("FUN_TIME_MUTE_AUDIO") == "1" or on_hidden_desktop()


def _preferred_first(sound: Path) -> int:
    suffix = sound.suffix.lower()
    return SUPPORTED_EXTS.index(suffix) if suffix in SUPPORTED_EXTS else len(SUPPORTED_EXTS)


class SoundsIn:
    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self._by_stem: dict[str, Path] = {}

    def named(self, stem: str) -> Path | None:
        filed_under = strip_processing_suffixes(stem)
        if filed_under not in self._by_stem:
            self._by_stem = self._read()
        return self._by_stem.get(filed_under)

    def _read(self) -> dict[str, Path]:
        found: dict[str, Path] = {}
        for folder, _folders, names in os.walk(self._folder):
            for sound in sorted((Path(folder, name) for name in names), key=_preferred_first):
                if sound.suffix.lower() in SUPPORTED_EXTS:
                    found.setdefault(strip_processing_suffixes(sound.stem), sound)
        return found


@dataclass
class AudioPlaybackController:
    audio_folder: Path
    logger: logging.Logger
    music: Any
    sound_length: Callable[[Path], float | None]
    force_muted: bool = False
    volume: int = MAX_VOLUME
    current_path: Path | None = None
    visible: bool = False
    mode_active: bool = False
    paused: bool = False
    manual_paused: bool = False
    playback_running: bool = False
    play_started_at: float = 0.0
    play_start_position: float = 0.0
    clip_positions: dict[Path, float] = field(default_factory=dict)
    clip_lengths: dict[Path, float | None] = field(default_factory=dict)
    measure_aside: Callable[[Callable[[], None]], None] = field(
        default=lambda measure: start_daemon_thread(target=measure, name="sound-length"))
    being_measured: set[Path] = field(default_factory=set)
    sounds: SoundsIn = field(init=False)

    def __post_init__(self) -> None:
        self.sounds = SoundsIn(self.audio_folder)

    def get_clip_length(self, path: Path) -> float | None:
        if path in self.clip_lengths:
            return self.clip_lengths[path]
        if path not in self.being_measured:
            self.being_measured.add(path)
            self.measure_aside(lambda: self._keep_the_length(path, self.sound_length(path)))
        return None

    def _keep_the_length(self, path: Path, length: float | None) -> None:
        if length is not None and (not math.isfinite(length) or length <= 0):
            length = None
        self.clip_lengths[path] = length

    def normalize_position(self, path: Path, value: float) -> float:
        if value < 0:
            return 0.0

        length = self.get_clip_length(path)
        if length is None:
            return value

        if length <= 0:
            return 0.0

        return value % length

    def current_position_for_active_clip(self) -> float:
        if self.current_path is None:
            return 0.0

        if self.playback_running:
            elapsed = max(0.0, time.monotonic() - self.play_started_at)
            return self.normalize_position(self.current_path, self.play_start_position + elapsed)

        return self.normalize_position(self.current_path, self.play_start_position)

    def save_active_clip_position(self) -> None:
        if self.current_path is None:
            return

        position = self.current_position_for_active_clip()
        self.clip_positions[self.current_path] = position
        self.play_start_position = position

    def play_current_clip_from_saved_position(self) -> None:
        if self.current_path is None:
            return

        start_position = self.normalize_position(self.current_path, self.clip_positions.get(self.current_path, 0.0))
        try:
            self.music.play(-1, start=start_position)
        except TypeError:
            self.music.play(-1)
            if start_position > 0:
                try:
                    self.music.set_pos(start_position)
                except (RuntimeError, OSError) as exc:
                    self.logger.warning(
                        "Could not seek %s to %.1fs (%s); starting it over",
                        self.current_path.name, start_position, exc)
                    start_position = 0.0
        except (RuntimeError, OSError) as exc:  # pygame.error is a RuntimeError
            self.logger.warning(
                "Could not start %s at %.1fs (%s); starting it over",
                self.current_path.name, start_position, exc)
            self.music.play(-1)
            start_position = 0.0

        self.play_start_position = start_position
        self.play_started_at = time.monotonic()
        self.playback_running = True
        self.paused = False

    def apply_state(self) -> None:
        should_play = self.mode_active and self.visible and self.current_path is not None and not self.manual_paused

        if should_play:
            if self.music.get_busy():
                if self.paused:
                    self.music.unpause()
                    self.play_started_at = time.monotonic()
                    self.playback_running = True
                    self.paused = False
            else:
                self.play_current_clip_from_saved_position()
        elif self.music.get_busy() and not self.paused:
            self.save_active_clip_position()
            self.music.pause()
            self.playback_running = False
            self.paused = True

    def switch_clip(self, path: Path | None) -> None:
        if self.current_path is not None:
            self.save_active_clip_position()

        self.current_path = path

        if self.current_path is None:
            self.music.stop()
            self.paused = False
            self.playback_running = False
            self.play_start_position = 0.0
            return

        self.music.load(str(self.current_path))
        self.play_start_position = self.normalize_position(self.current_path, self.clip_positions.get(self.current_path, 0.0))
        self.playback_running = False
        self.paused = False

        self.apply_state()

    def set_manual_paused(self, paused: bool) -> None:
        if self.manual_paused == paused:
            return
        self.manual_paused = paused
        self.apply_state()
        self.logger.info("Audio %s", "paused" if paused else "resumed")

    def set_volume(self, volume: int) -> None:
        if self.force_muted or volume == self.volume:
            return
        self.volume = volume
        self.music.set_volume(volume / MAX_VOLUME)

    def set_mode_active(self, active: bool) -> None:
        self.mode_active = active
        self.apply_state()

    def handle_udp_line(self, line: str) -> None:
        if line.startswith("FLICK "):
            stem = line[len("FLICK "):].strip()
            path = self.sounds.named(stem)

            if path is not None:
                self.logger.info("Switching audio clip to %s", path.name)
                self.switch_clip(path)
            else:
                self.logger.info("No audio file found for stem %s", stem)
                self.switch_clip(None)

        elif line == "VISIBLE 1":
            self.visible = True
            self.apply_state()

        elif line == "VISIBLE 0":
            self.visible = False
            self.apply_state()


def set_up_logging(config) -> logging.Logger:
    logger = configure_logging("fun_time.genau_audio", config.log_file("genau_audio"))
    install_exception_logging(logger)
    return logger


def main(argv: list[str] | None = None) -> None:
    config = load_config(preparse_config_path(argv))
    logger = set_up_logging(config)
    args = build_parser(config).parse_args(argv)

    audio_folder = Path(args.audio_folder)
    if not audio_folder.exists():
        raise RuntimeError(f"Audio folder does not exist: {audio_folder}")

    mode_file = Path(args.mode_file)
    paused_file = Path(args.paused_file)
    volume_file = Path(args.volume_file)

    device = init_mixer(args.audio_device)
    if args.audio_device:
        logger.info("Audio device %r -> %s", args.audio_device, device or "no match; default")
    muted = silenced_for_a_hidden_or_test_run()
    if muted:
        pygame.mixer.music.set_volume(0)
        logger.info("Audio muted (FUN_TIME_MUTE_AUDIO=1)")
    logger.info("Audio companion listening on %s:%s", args.host, args.port)

    sock = listen_for_the_session(args.host, args.port, config.paths.state_dir)

    def read_flag(path: Path) -> bool:
        return read_paused_state(path, logger=logger)

    def clip_length(path: Path) -> float | None:
        try:
            return float(pygame.mixer.Sound(str(path)).get_length())
        except (pygame.error, OSError, TypeError, ValueError) as exc:
            logger.warning("Could not measure %s (%s); it will not wrap",
                           path.name, exc)
            return None

    controller = AudioPlaybackController(
        audio_folder=audio_folder,
        logger=logger,
        music=pygame.mixer.music,
        sound_length=clip_length,
        force_muted=muted,
    )
    runtime = AudioCompanionRuntime(
        sock=sock,
        controller=controller,
        mode_file=mode_file,
        read_mode_active=read_flag,
        paused_file=paused_file,
        read_paused_state=read_flag,
        volume_file=volume_file,
        read_volume=read_volume,
    )

    try:
        runtime.run_forever()
    finally:
        runtime.close()


if __name__ == "__main__":
    main()
