from __future__ import annotations

import logging
import os
from pathlib import Path

import pygame
from app_support.cli import preparse_config_path
from app_support.haglio_settings import the_computers_library
from app_support.osr2_slot import Osr2Sender
from funestra.funestra import Funestra
from funestra.funestra_priority import ahead_on_the_processor
from funestra.funestra_setup import FunestraSetup
from funestra.genau import ROBOT_HAND, Genau, GenauOutputs, seams_that_zoom
from funestra.genau_engine import GenauChannels
from funestra.genau_notifier import GenauNotifier
from funestra.genau_settings import GenauSettings
from funestra.messages import MessageWriter
from funestra.modes import MainMode
from funestra.program.input import Input
from funestra.program.window import (
    before_the_window_exists,
    claim_the_sessions_taskbar_identity,
    replace_pygames_logo_with,
    run_the_window,
    take_outside_resizes,
    wear_the_sessions_taskbar_button,
)
from funestra.zoom_to_fit import ZoomsNothing, ZoomToFit, zoom_leaving_vr_alone

from fun_time.gallery import the_librarys_gallery

from .cli import (
    audio_muted,
    build_parser,
    kino_on,
    library_source,
    load_config,
    mode_memory,
    resolve_playlist,
)
from .contract import MainChannels
from .gallery_names import GalleryNames
from .genau_verbs import geometries_from, shapes_from
from .library_flicks import LibraryFlicks
from .loading import LoadingCanceled, LoadingScreen
from .whose_turn_warnings import say_whose_turn_warnings_on_the_dashboard

logger = logging.getLogger(__name__)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    args = build_parser(_defaults_from_the_config_the_line_names(argv)).parse_args(argv)
    with ahead_on_the_processor():
        return _run(args)


def _defaults_from_the_config_the_line_names(argv: list[str] | None) -> dict:
    named = preparse_config_path(argv)
    return load_config(Path(named)) if named else {}


def _genau(args, zoom: ZoomToFit | ZoomsNothing):
    if args.genau_command_file is None:
        return None
    channels = GenauChannels(
        command=args.genau_command_file, paused=args.genau_paused_file,
        status=args.genau_status_file, drive=args.drive)
    return lambda _playback: Genau(
        LibraryFlicks(
            args.genau_folders,
            vr_folders=args.genau_vr_folders,
            favorites=args.genau_favorites,
            enhanced=args.genau_enhanced,
            geometries=geometries_from(args.genau_geometries),
            shapes=shapes_from(args.genau_shapes),
            metadata_root=Path(args.metadata_dir) if args.metadata_dir else None,
            gallery=the_librarys_gallery(),
            gallery_names=GalleryNames(args.gallery_names_file),
            origenerator_commands=args.origenerator_command_file,
        ),
        settings=GenauSettings.read(args.config),
        channels=channels,
        outputs=GenauOutputs(
            notifier=GenauNotifier(args.notify_host, args.notify_port),
            tcode_sink=Osr2Sender(ROBOT_HAND, port=args.osr2_port),
            messages=MessageWriter(args.notice),
        ),
        start_flick=Path(args.genau_start_flick) if args.genau_start_flick else None,
        latest=args.genau_latest,
        seams=seams_that_zoom(zoom),
    )


def _users(args, *, kino, zoom: ZoomToFit | ZoomsNothing):
    users = {MainMode.KINO: kino}
    genau = _genau(args, zoom)
    if genau is not None:
        users[MainMode.GENAU] = genau
        say_whose_turn_warnings_on_the_dashboard(args.notice)
    return users


def _open_window(args):
    before_the_window_exists()
    pygame.init()
    if args.x is not None and args.y is not None:
        os.environ["SDL_VIDEO_WINDOW_POS"] = f"{args.x},{args.y}"
    replace_pygames_logo_with(pygame, args.icon)
    screen = pygame.display.set_mode((args.width, args.height),
                                     pygame.NOFRAME | (pygame.HIDDEN if args.hidden else 0))
    take_outside_resizes(pygame)
    pygame.display.set_caption("Main Funestra")
    wear_the_sessions_taskbar_button(pygame.display.get_wm_info()['window'], args.taskbar_identity)
    return screen


def _run(args) -> int:
    claim_the_sessions_taskbar_identity(args.taskbar_identity)
    screen = _open_window(args)
    wid = pygame.display.get_wm_info()["window"]
    memory = mode_memory(args)
    loading = LoadingScreen(screen, icon=args.icon)
    try:
        source = library_source(args, on_progress=loading.update,
                                gallery=the_librarys_gallery())
        items = resolve_playlist(args, source=source)
    except LoadingCanceled:
        logger.info("Closed while loading; never started playback")
        pygame.quit()
        return 0
    if not items:
        logger.error("Nothing to play in the playlist Fun Time passed")
        pygame.quit()
        return 1
    scripted = sum(1 for item in items if item.funscript is not None)
    logger.info("Found %d item(s), %d with funscripts", len(items), scripted)

    zoom = zoom_leaving_vr_alone(the_computers_library(), [*args.vr_folder, *args.genau_vr_folders])
    funestra = Funestra.on_window(wid, FunestraSetup(
        channels=MainChannels.from_args(args), playlist=items,
        audible=not audio_muted(args), tiles=True, locked=True, sound_is_the_rooms=True,
        users=_users(args, kino=kino_on(args, source=source, memory=memory), zoom=zoom),
        zoom=zoom,
    ))
    run_the_window(pygame, funestra, Input(funestra).deal)
    return 0
