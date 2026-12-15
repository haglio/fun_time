from __future__ import annotations

import argparse
import json
import os
from collections.abc import Callable
from functools import partial
from pathlib import Path

from app_support import ports
from funestra.channel_manifest import add_channel_arguments
from funestra.messages import MessageWriter
from funestra.play_points import play_points_filename
from funestra.playlist import PlaylistItem, read_playlist
from shared_ui.geometry import GEOMETRIES

from fun_time.modes import source_roots
from fun_time.vr_videos import SHAPES
from fun_time.win32_desktop import on_hidden_desktop

from .clip_nav import ClipNav
from .gallery_names import GalleryNames
from .kino import Kino, KinoLibrary
from .library import collapse_playlist_versions
from .library_source import LibrarySource, NoGallery, TheGallerysAnswers, build_library_source
from .mode_memory import ModeMemory

MAIN_FUNESTRAS_CHANNELS = ("playlist", "command", "paused", "status", "notice", "console",
                           "drive", "dashboard_cmd", "osr2_port")


def load_config(config_path: Path) -> dict:
    if config_path.exists():
        return json.loads(config_path.read_text())
    return {}


def _folders(spec: str) -> tuple[Path, ...]:
    return tuple(source_roots(spec))


def build_parser(config: dict) -> argparse.ArgumentParser:
    main_funestra = config.get("main_player", {})
    audio_companion = config.get("audio_companion", {})
    p = argparse.ArgumentParser(description="Fun Time's Main Funestra, which plays funscript videos")
    p.add_argument("--config", type=Path, default=None,
                   help="Fun Time's config file, whose main_player section supplies "
                        "the defaults below and whose genau section tunes Genau's engine")
    p.add_argument("--kino-folders", type=_folders, default=(),
                   help="The folders Kino plays from, with | between them")
    p.add_argument("--genau-folders", type=_folders, default=(),
                   help="The folders Genau mode plays from, with | between them")
    p.add_argument("--genau-vr-folders", type=_folders, default=(),
                   help="The folders of VR flicks Genau mode plays from too, with | between them")
    p.add_argument("--state-dir", type=Path,
                   help="Where the compilation it is in and the point it left each "
                        "video at are kept")
    p.add_argument("--metadata-dir", type=Path, default=main_funestra.get("metadata_dir"),
                   help="Metadata sidecar root; when set, version families come "
                        "from Evolver's sidecars instead of clip names")
    p.add_argument("--vr-folder", type=Path, action="append", default=[],
                   help="A folder of VR videos, which are never zoomed past black margins")
    add_channel_arguments(p, MAIN_FUNESTRAS_CHANNELS)
    p.add_argument("--width", type=int, default=1200)
    p.add_argument("--height", type=int, default=900)
    p.add_argument("--x", type=int, default=None)
    p.add_argument("--y", type=int, default=None)
    p.add_argument("--hidden", action="store_true", default=False)
    p.add_argument("--origenerator-command-file", type=Path, default=None,
                   help="Where Genau tells the Origenerator this session hosts of each "
                        "flick it sent to Trash; left off, the flick waits there alone")
    p.add_argument("--gallery-names-file", type=Path, default=None,
                   help="Where the hosted Origenerator publishes each video's name in its "
                        "gallery, which Kino shows in place of the video's title")
    p.add_argument("--genau-command-file", type=Path, default=None,
                   help="Poll this file for Fun Time's verbs to Genau, which runs on "
                        "this window beside Kino; left off, Kino runs alone")
    p.add_argument("--genau-paused-file", type=Path, default=None,
                   help="Flag file that pauses what Genau plays under the OSR2's own beat")
    p.add_argument("--genau-status-file", type=Path, default=None,
                   help="Where Genau publishes what the hand and the screen are doing")
    p.add_argument("--genau-start-flick", default=None,
                   help="What Genau opens on: where the last session left it")
    p.add_argument("--genau-latest", action="store_true", default=False,
                   help="Browse Genau newest-first from the start")
    p.add_argument("--genau-geometries", nargs="*", choices=GEOMETRIES, default=None,
                   help="The geometries Genau plays; absent is both")
    p.add_argument("--genau-shapes", nargs="+", choices=SHAPES, default=None,
                   help="The shapes Genau plays, flat or VR; absent is both")
    p.add_argument("--genau-favorites", action="store_true", default=False,
                   help="Browse only the favorites from the start")
    p.add_argument("--genau-enhanced", action="store_true", default=False,
                   help="Browse only the enhanced flicks from the start")
    p.add_argument("--notify-host", default=audio_companion.get("host", "127.0.0.1"),
                   help="Where Genau tells the audio companion what is up")
    p.add_argument("--notify-port", type=int,
                   default=audio_companion.get("port", ports.AUDIO_COMPANION))
    p.add_argument("--no-audio", action="store_true", default=False,
                   help="Never extract or play audio (silent)")
    p.add_argument("--taskbar-identity", default=None,
                   help="Group this window under Fun Time's taskbar button: its "
                        "AppUserModelID")
    p.add_argument("--icon", type=Path, default=None,
                   help="The window icon Fun Time hands over, so an Alt-Tab entry "
                        "says whose window this is")
    return p


def audio_muted(args) -> bool:
    return (bool(args.no_audio)
            or os.environ.get("FUN_TIME_MUTE_AUDIO") == "1"
            or on_hidden_desktop())


def _state_path(args, name: str) -> Path:
    if args.state_dir:
        base = Path(args.state_dir)
    elif args.config is not None:
        base = Path(args.config).resolve().parent
    else:
        base = Path.cwd()
    return base / name


def mode_memory(args) -> ModeMemory:
    return ModeMemory(_state_path(args, "main_player_mode.txt"))


PLAY_POINTS = play_points_filename("main_player")


def play_points_path(args) -> Path:
    return _state_path(args, PLAY_POINTS)


def library_source(
    args,
    *,
    on_progress: Callable[[str], None] | None = None,
    gallery: TheGallerysAnswers | None = None,
) -> LibrarySource | None:
    if not args.kino_folders:
        return None
    return build_library_source(
        args.kino_folders,
        metadata_root=Path(args.metadata_dir) if args.metadata_dir else None,
        gallery=gallery,
        on_progress=on_progress,
    )


def resolve_playlist(
    args, *, source: LibrarySource | None = None,
) -> list[PlaylistItem]:
    items = read_playlist(Path(args.playlist))
    if source is not None:
        items = collapse_playlist_versions(items, source.version_index)
    return items


def _clip_nav(source: LibrarySource | None) -> ClipNav:
    if source is None:
        return ClipNav.of({})
    gallery = source.gallery or NoGallery()
    return ClipNav.of(source.records, version_group_of=gallery.version_group_of,
                      full_video_of=gallery.full_video_of)


def kino_on(args, *, source: LibrarySource | None, memory: ModeMemory) -> Callable[[object], Kino]:
    library = KinoLibrary(
        source=source,
        clip_nav=_clip_nav(source),
        resolve_playlist=partial(resolve_playlist, args, source=source),
        gallery_names=GalleryNames(args.gallery_names_file))
    return partial(
        Kino, library=library, messages=MessageWriter(args.notice), memory=memory,
        remembered=memory.read())
