from __future__ import annotations

import configparser
import json
import logging
import os
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlparse
from urllib.request import url2pathname

import pytest
from app_support import osr2_hold
from funestra.channel_manifest import channel_flag
from funestra.modes import MainMode
from funestra.playlist import read_playlist
from funestra.program.launch import Asked, launch_command
from funestra.program.placement import WindowPlacement
from funestra.robot_hand import FULL_INTENSITY
from shared_ui.preview import Preview

from fun_time import audio_commands, preview_marker, windows_bridge_startup
from fun_time.audio_volume import MAX_VOLUME, read_volume
from fun_time.child_launch import no_child_log
from fun_time.fun_time_funestras import FunTimeFunestra
from fun_time.funestra_deaths import (
    FunestraDied,
    LaunchedFunestra,
    funestra_died_message,
    logs_as_they_stand,
    raise_if_a_funestra_died,
)
from fun_time.hosted_contract import CONTRACT_FILE as HOSTED_CONTRACT_FILE
from fun_time.loopback_server import omnipause_url
from fun_time.main_list import MainList, MainListSettings, WrittenList
from fun_time.media_metadata import mark_favorite
from fun_time.process_identity import NAMER
from fun_time.project_paths import PROJECT_ICON
from fun_time.random_faves_browser_manifest import prepare_random_faves_browser_manifest
from fun_time.satellite_launch import SatelliteLaunch
from fun_time.shared_state import (
    BridgeState,
    read_shared_state,
    shared_state_path,
    write_shared_state,
)
from fun_time.startup_steps import STEP_LINE
from fun_time.win32_taskbar import APP_USER_MODEL_ID
from fun_time.window_layout import WindowLayoutPlan, WindowRect
from fun_time.windows_bridge_startup import (
    ChildProgram,
    GenauStart,
    HandedFunestra,
    OrigeneratorSession,
    ensure_broker,
    launch_audio_companion,
    launch_core_apps,
    launch_main_funestra,
    launch_origenerator,
    launch_satellite,
    launch_ui_companions,
    origenerator_interpreter,
    origenerator_session_args,
    reap_orphaned_satellites,
    seed_startup_states,
    start_core_session,
    the_taskbar_identity_a_child_must_be_told,
)
from main_funestra.cli import build_parser as main_funestra_parser
from satellite.contract import SatelliteChannels
from tests.dispatch_sweep import desktop_manifest
from tests.made_up_machine import running


def test_ensure_broker_does_not_kill_on_a_merely_stale_heartbeat(tmp_path: Path):
    launcher = tmp_path / "osr2_broker" / "launch_broker_tray.vbs"
    launcher.parent.mkdir()
    launcher.touch()

    with patch("fun_time.windows_bridge_startup.broker.is_running", return_value=False), \
         patch("fun_time.windows_bridge_startup.stop_broker_processes") as stop, \
         patch("fun_time.windows_bridge_startup.broker.start") as start:
        ensure_broker(tmp_path, launcher)

    stop.assert_not_called()
    start.assert_called_once_with(launcher)


def test_ensure_broker_restarts_a_broker_older_than_its_own_code(tmp_path: Path):
    launcher = tmp_path / "osr2_broker" / "launch_broker_tray.vbs"
    launcher.parent.mkdir()
    launcher.touch()

    with patch("fun_time.windows_bridge_startup.broker_source_mtime", return_value=2000.0), \
         patch("fun_time.windows_bridge_startup.broker_process_started_at", return_value=1000.0), \
         patch("fun_time.windows_bridge_startup.broker.is_running", return_value=True), \
         patch("fun_time.windows_bridge_startup.stop_broker_processes") as stop, \
         patch("fun_time.windows_bridge_startup.broker.start") as launch:
        ensure_broker(tmp_path, launcher)

    stop.assert_called_once()
    launch.assert_called_once_with(launcher)


def test_ensure_broker_does_not_kill_a_broker_newer_than_its_code(tmp_path: Path):
    launcher = tmp_path / "osr2_broker" / "launch_broker_tray.vbs"
    launcher.parent.mkdir()
    launcher.touch()

    with patch("fun_time.windows_bridge_startup.broker_source_mtime", return_value=1000.0), \
         patch("fun_time.windows_bridge_startup.broker_process_started_at", return_value=2000.0), \
         patch("fun_time.windows_bridge_startup.broker.is_running", return_value=True), \
         patch("fun_time.windows_bridge_startup.stop_broker_processes") as stop:
        ensure_broker(tmp_path, launcher)

    stop.assert_not_called()


def test_ensure_broker_does_not_ask_about_the_process_when_it_cannot_read_the_code(
    tmp_path: Path,
):
    with patch("fun_time.windows_bridge_startup.broker_process_started_at") as started, \
         patch("fun_time.windows_bridge_startup.broker.is_running", return_value=True), \
         patch("fun_time.windows_bridge_startup.stop_broker_processes") as stop:
        ensure_broker(tmp_path, tmp_path / "nowhere" / "launch.vbs")

    started.assert_not_called()
    stop.assert_not_called()


def test_ensure_broker_leaves_a_live_broker_alone(tmp_path: Path):
    with patch("fun_time.windows_bridge_startup.broker.is_running", return_value=True) as running, \
         patch("fun_time.windows_bridge_startup.broker.start") as launch:
        ensure_broker(tmp_path, tmp_path / "launch_broker_tray.vbs")

    running.assert_called_once_with(tmp_path)
    launch.assert_not_called()


SATELLITES_ON_THE_MACHINE = [
    (41, "FunTime-Portrait.exe",
     r"FunTime-Portrait.exe -m satellite --status-file C:\state\portrait_status.txt", 0.0),
    (42, "pythonw.exe",
     r"pythonw.exe -m satellite --status-file C:\state\landscape_status.txt", 0.0),
    (43, "FunTime-Portrait.exe",
     r"FunTime-Portrait.exe -m satellite --status-file C:\live\portrait_status.txt", 0.0),
    (44, "FunTime-MainFunestra.exe",
     r"FunTime-MainFunestra.exe -m main_funestra --status-file C:\state\portrait_status.txt", 0.0),
    (45, "pythonw.exe",
     r"pythonw.exe -m satellite_tools --status-file C:\state\portrait_status.txt", 0.0),
    (46, "Other-Portrait.exe",
     r"Other-Portrait.exe -m satellite --status-file C:\state\portrait_status.txt", 0.0),
]


def _reaped_from_the_machine() -> list[int]:
    with running("fun_time.windows_bridge_startup", SATELLITES_ON_THE_MACHINE) as ended:
        reap_orphaned_satellites(
            "satellite",
            [Path(r"C:\state\portrait_status.txt"), Path(r"C:\state\landscape_status.txt")],
        )
    return ended


def test_reap_orphaned_satellites_ends_the_funestras_stranded_on_this_sessions_files():
    assert {41, 42} <= set(_reaped_from_the_machine())


def test_reap_orphaned_satellites_leaves_another_sessions_satellites_alone():
    assert 43 not in _reaped_from_the_machine()


def test_reap_orphaned_satellites_reaches_only_the_satellite_module():
    assert not {44, 45} & set(_reaped_from_the_machine())


def test_reap_orphaned_satellites_does_nothing_without_state_files_to_claim():
    with running("fun_time.windows_bridge_startup", SATELLITES_ON_THE_MACHINE) as ended:
        reap_orphaned_satellites("satellite", [])

    assert ended == []


def _rfb_config(cfg_factory, tmp_path: Path, *, lazy_load: bool) -> Path:
    user_data_dir = tmp_path / "User Data"
    user_data_dir.mkdir()
    (user_data_dir / "Local State").write_text(
        json.dumps({"profile": {"info_cache": {"Profile 2": {"name": "Jane Doe"}}}}),
        encoding="utf-8",
    )
    favorite = tmp_path / "videos" / "videos" / "scene one.mp4"
    favorite.parent.mkdir(parents=True, exist_ok=True)
    favorite.write_bytes(b"")
    records = tmp_path / "videos" / "metadata"
    mark_favorite(favorite, records, True, page="https://example.com/image/abc")
    return cfg_factory(
        {
            "regen": {"metadata_root": str(records)},
            "random_faves_browser": {
                "enabled": True,
                "profile_name": "Jane Doe",
                "user_data_dir": str(user_data_dir),
                "open_count": 10,
                "lazy_load": lazy_load,
            },
        }
    )


def test_prepare_random_faves_browser_manifest_defers_each_tab_after_a_local_page(
    cfg_factory, tmp_path: Path
):
    cfg_path = _rfb_config(cfg_factory, tmp_path, lazy_load=True)
    output_path = tmp_path / "browser_manifest.txt"

    prepare_random_faves_browser_manifest(cfg_path, output_path)

    profile, tab_uri = output_path.read_text(encoding="utf-8").splitlines()
    assert profile == "Profile 2"
    assert tab_uri.startswith("file:///")
    page = Path(url2pathname(urlparse(tab_uri).path)).read_text(encoding="utf-8")
    assert "https://example.com/image/abc" in page


def test_prepare_random_faves_browser_manifest_pages_poll_the_port_this_session_serves_on(
    cfg_factory, tmp_path: Path
):
    cfg_path = _rfb_config(cfg_factory, tmp_path, lazy_load=True)
    raw = json.loads(cfg_path.read_text(encoding="utf-8"))
    raw["loopback_port"] = 8771
    cfg_path.write_text(json.dumps(raw), encoding="utf-8")
    output_path = tmp_path / "browser_manifest.txt"

    prepare_random_faves_browser_manifest(cfg_path, output_path)

    _profile, tab_uri = output_path.read_text(encoding="utf-8").splitlines()
    page = Path(url2pathname(urlparse(tab_uri).path)).read_text(encoding="utf-8")
    assert omnipause_url(8771) in page


def test_prepare_random_faves_browser_manifest_lists_urls_directly_without_lazy_load(
    cfg_factory, tmp_path: Path
):
    cfg_path = _rfb_config(cfg_factory, tmp_path, lazy_load=False)
    output_path = tmp_path / "browser_manifest.txt"

    prepare_random_faves_browser_manifest(cfg_path, output_path)

    assert output_path.read_text(encoding="utf-8").splitlines() == [
        "Profile 2",
        "https://example.com/image/abc",
    ]


def _seed_startup_states(tmp_path: Path, *, genau_cmd_file=None, audio_volume_file=None,
                         mode=None, **left_as):
    manifest = desktop_manifest(tmp_path / "app")
    manifest = replace(
        manifest,
        commands=replace(
            manifest.commands,
            genau_paused_file=str(tmp_path / "genau_paused.txt"),
            audio_paused_file=str(tmp_path / "audio_paused.txt"),
            main_funestra_paused_file=str(tmp_path / "main_player_paused.txt"),
            audio_volume_file=str(audio_volume_file or tmp_path / "audio_volume.txt"),
            genau_cmd_file=str(genau_cmd_file or tmp_path / "genau_cmd.txt"),
            main_funestra_cmd_file=str(tmp_path / "main_player_cmd.txt")),
        portrait=replace(manifest.portrait, cmd_file=tmp_path / "portrait_cmd.txt"),
        landscape=replace(manifest.landscape, cmd_file=tmp_path / "landscape_cmd.txt"),
    )
    carried = replace(BridgeState(), **left_as)
    if mode is not None:
        carried = replace(carried, main_mode=MainMode(mode))
    seed_startup_states(manifest, carried)


def test_seed_startup_states_writes_all_three_pause_flags(tmp_path: Path):
    genau_file = tmp_path / "genau_paused.txt"
    audio_file = tmp_path / "audio_paused.txt"
    main_funestra_file = tmp_path / "main_player_paused.txt"

    _seed_startup_states(tmp_path)

    assert genau_file.read_text(encoding="utf-8") == "1"
    assert audio_file.read_text(encoding="utf-8") == "1"
    assert main_funestra_file.read_text(encoding="utf-8") == "1"


def test_startup_seeds_the_main_funestra_several_verbs_and_loses_none(tmp_path: Path):
    genau_cmd = tmp_path / "genau_cmd.txt"

    _seed_startup_states(tmp_path, genau_cmd_file=genau_cmd)

    assert genau_cmd.read_text(encoding="utf-8").splitlines() == ["PAUSE", "SET_VOLUME 100 0"]
    assert _main_funestra_verbs(tmp_path) == ["SHOW kino", "SET_VOLUME 100 0"]


def _main_funestra_verbs(tmp_path: Path) -> list[str]:
    return (tmp_path / "main_player_cmd.txt").read_text(encoding="utf-8").split("\n")[:-1]


def test_seed_startup_states_gives_genau_the_window_for_a_genau_session(tmp_path: Path):
    genau_cmd = tmp_path / "genau_cmd.txt"

    _seed_startup_states(tmp_path, genau_cmd_file=genau_cmd, mode="genau")

    assert genau_cmd.read_text(encoding="utf-8").splitlines() == ["PAUSE", "SET_VOLUME 100 0"]
    assert _main_funestra_verbs(tmp_path) == ["SHOW genau", "SET_VOLUME 100 0"]


def test_seed_startup_states_holds_every_funestra_for_the_reveal(tmp_path: Path):
    for mode in ("kino", "genau"):
        _seed_startup_states(tmp_path, mode=mode)

        assert (tmp_path / "genau_paused.txt").read_text(encoding="utf-8") == "1", mode
        assert (tmp_path / "audio_paused.txt").read_text(encoding="utf-8") == "1", mode
        assert (tmp_path / "main_player_paused.txt").read_text(encoding="utf-8") == "1", mode


def _genau_play_verb(tmp_path: Path) -> str | None:
    verbs = [
        verb for verb in (tmp_path / "genau_cmd.txt").read_text(encoding="utf-8").splitlines()
        if verb in ("PAUSE", "RESUME")
    ]
    return verbs[-1] if verbs else None


def test_seed_startup_states_pauses_genau_by_verb_as_well_as_by_flag(tmp_path: Path):
    for mode in ("kino", "genau"):
        _seed_startup_states(tmp_path, mode=mode)

        assert _genau_play_verb(tmp_path) == "PAUSE", mode
        assert (tmp_path / "genau_paused.txt").read_text(encoding="utf-8") == "1", mode


def test_seed_startup_states_clears_what_a_crashed_session_left_queued_for_genau(
        tmp_path: Path):
    genau_cmd = tmp_path / "genau_cmd.txt"
    genau_cmd.write_text("RESUME\nSET_VOLUME 10 0\n", encoding="utf-8")

    _seed_startup_states(tmp_path, genau_cmd_file=genau_cmd)

    assert genau_cmd.read_text(encoding="utf-8").splitlines() == ["PAUSE", "SET_VOLUME 100 0"]


def _the_level_each_sound_sink_was_told(state_dir: Path) -> tuple[list[str], list[str], int]:
    def told(command_file: str) -> list[str]:
        return [verb for verb in (state_dir / command_file).read_text(encoding="utf-8").splitlines()
                if verb.startswith("SET_VOLUME")]
    return (told("main_player_cmd.txt"), told("genau_cmd.txt"),
            read_volume(state_dir / "audio_volume.txt"))


def test_a_resumed_mute_shows_on_screen_as_the_live_mute_does(tmp_path: Path):
    resumed, live = tmp_path / "resumed", tmp_path / "live"
    live.mkdir()

    _seed_startup_states(resumed, volume=40, muted=True)
    audio_commands.publish_audio_level(
        main_funestra_cmd_file=live / "main_player_cmd.txt",
        genau_cmd_file=live / "genau_cmd.txt",
        audio_volume_file=live / "audio_volume.txt", volume=40, muted=True)

    assert _the_level_each_sound_sink_was_told(resumed) == _the_level_each_sound_sink_was_told(live)


def test_seed_startup_states_opens_a_fresh_session_at_full_volume(tmp_path: Path):
    volume_file = tmp_path / "audio_volume.txt"
    volume_file.write_text("0", encoding="utf-8")

    _seed_startup_states(tmp_path, audio_volume_file=volume_file)

    assert read_volume(volume_file) == MAX_VOLUME
    assert _main_funestra_verbs(tmp_path) == ["SHOW kino", "SET_VOLUME 100 0"]


def test_players_that_launch_at_full_volume_are_told_the_level_it_was_left_at(tmp_path: Path):
    volume_file = tmp_path / "audio_volume.txt"

    _seed_startup_states(tmp_path, audio_volume_file=volume_file, volume=40)

    assert read_volume(volume_file) == 40
    assert _main_funestra_verbs(tmp_path)[1] == "SET_VOLUME 40 0"


def test_seed_startup_states_tells_genau_the_level_in_every_mode(tmp_path: Path):
    for mode in ("kino", "genau"):
        genau_cmd = tmp_path / mode / "genau_cmd.txt"

        _seed_startup_states(tmp_path / mode, genau_cmd_file=genau_cmd, mode=mode,
                             volume=40, muted=True)

        verbs = genau_cmd.read_text(encoding="utf-8").splitlines()
        assert verbs[-1] == "SET_VOLUME 40 1", mode
        assert verbs[-1] == _main_funestra_verbs(tmp_path / mode)[1], (
            "the two Funestras are told the same")


def test_seed_startup_states_holds_every_funestra_that_can_drive_the_osr2_to_its_max_intensity(
        tmp_path: Path):
    satellites = (tmp_path / "portrait_cmd.txt", tmp_path / "landscape_cmd.txt")

    _seed_startup_states(tmp_path, max_intensity=30)

    assert "SET_MAX_INTENSITY 30" in _main_funestra_verbs(tmp_path)
    for command_file in (tmp_path / "genau_cmd.txt", *satellites):
        assert "SET_MAX_INTENSITY 30" in command_file.read_text(encoding="utf-8").splitlines()


def test_seed_startup_states_seeds_a_mute_as_silence_and_as_a_mute(tmp_path: Path):
    volume_file = tmp_path / "audio_volume.txt"

    _seed_startup_states(tmp_path, audio_volume_file=volume_file, volume=40, muted=True)

    assert read_volume(volume_file) == 0
    assert _main_funestra_verbs(tmp_path)[1] == "SET_VOLUME 40 1"


def _start_core_session_kwargs(tmp_path: Path) -> dict:
    state_dir = tmp_path / "state"
    return {
        "config_path": "fun_time_config.json",
        "broker_cmd_file": state_dir / "broker_cmd.txt",
        "broker_state_dir": state_dir,
        "random_faves_browser_manifest_file": tmp_path / "browser_manifest.txt",
        "genau_paused_file": tmp_path / "genau_paused.txt",
        "genau_cmd_file": tmp_path / "genau_cmd.txt",
        "audio_paused_file": tmp_path / "audio_paused.txt",
        "main_funestra_paused_file": tmp_path / "main_player_paused.txt",
        "audio_volume_file": tmp_path / "audio_volume.txt",
        "main_funestra_cmd_file": state_dir / "main_player_cmd.txt",
        "satellite_python_exe": "fun_time_python.exe",
        "satellite_module": "satellite",
        "portrait": _launch(FunTimeFunestra.PORTRAIT, state_dir,
                       WindowRect(x=2560, y=0, width=1440, height=2500)),
        "landscape": _launch(FunTimeFunestra.LANDSCAPE, state_dir,
                        WindowRect(x=1664, y=0, width=896, height=1392)),
        "main_funestra_status_file": state_dir / "main_player_status.txt",
        "main_sources": f"{tmp_path / 'main_a'}|{tmp_path / 'main_b'}",
        "state_dir": state_dir,
        "result_file": tmp_path / "core_session.ini",
        "regen_metadata_root": tmp_path / "metadata",
    }


def _a_session_manifest(tmp_path: Path, **sections):
    manifest = desktop_manifest(tmp_path / "app")
    return replace(manifest, **{name: replace(getattr(manifest, name), **fields)
                                for name, fields in sections.items()})


def _manifest_from(kwargs: dict):
    m = desktop_manifest(kwargs["state_dir"].parent / "app")
    channels = {name: kwargs[name].channels for name in ("portrait", "landscape")}
    return replace(
        m,
        runtime=replace(m.runtime, config_path=kwargs["config_path"]),
        executables=replace(m.executables, python_exe=kwargs["satellite_python_exe"]),
        modules=replace(m.modules, satellite_module=kwargs["satellite_module"]),
        media=replace(m.media, main_funestra_library_sources=kwargs["main_sources"]),
        random_faves_browser=replace(
            m.random_faves_browser,
            manifest_file=str(kwargs["random_faves_browser_manifest_file"])),
        regen=replace(m.regen, metadata_root=str(kwargs["regen_metadata_root"])),
        commands=replace(
            m.commands,
            broker_cmd_file=str(kwargs["broker_cmd_file"]),
            broker_state_dir=str(kwargs["broker_state_dir"]),
            genau_paused_file=str(kwargs["genau_paused_file"]),
            genau_cmd_file=str(kwargs["genau_cmd_file"]),
            audio_paused_file=str(kwargs["audio_paused_file"]),
            main_funestra_paused_file=str(kwargs["main_funestra_paused_file"]),
            audio_volume_file=str(kwargs["audio_volume_file"]),
            main_funestra_cmd_file=str(kwargs["main_funestra_cmd_file"]),
            main_funestra_status_file=str(kwargs["main_funestra_status_file"])),
        portrait=replace(m.portrait, cmd_file=channels["portrait"].command),
        landscape=replace(m.landscape, cmd_file=channels["landscape"].command),
    )


def _start_core_session(kwargs: dict) -> str:
    return start_core_session(
        _manifest_from(kwargs), portrait=kwargs["portrait"], landscape=kwargs["landscape"],
        state_dir=kwargs["state_dir"], result_file=kwargs["result_file"])


def test_start_core_session_runs_broker_seed_playlists_and_core_launch(tmp_path: Path):
    kwargs = _start_core_session_kwargs(tmp_path)
    state_dir = kwargs["state_dir"]
    result_file = kwargs["result_file"]

    with patch("fun_time.windows_bridge_startup.reap_orphaned_satellites") as reap, patch(
        "fun_time.windows_bridge_startup.ensure_broker"
    ) as ensure, patch(
        "fun_time.windows_bridge_startup.seed_startup_states"
    ) as seed, patch("fun_time.windows_bridge_startup.launch_core_apps") as launch:
        _start_core_session(kwargs)

    reap.assert_called_once_with(
        "satellite",
        [state_dir / "portrait_status.txt", state_dir / "landscape_status.txt"],
    )
    ensure.assert_called_once_with(str(state_dir), None)
    manifest, carried = seed.call_args.args
    assert manifest == _manifest_from(kwargs)
    assert (carried.volume, carried.muted, carried.max_intensity, carried.main_mode) == (
        MAX_VOLUME, False, FULL_INTENSITY, "kino")
    assert MainListSettings.of(carried) == MainListSettings.of(
        read_shared_state(shared_state_path(state_dir)))
    launch.assert_called_once_with(
        _manifest_from(kwargs), kwargs["portrait"], kwargs["landscape"], result_file)


def _seed_resumable_session(kwargs: dict) -> dict[str, list[str]]:
    state_dir = kwargs["state_dir"]
    state_dir.mkdir(parents=True, exist_ok=True)
    sources = {
        "portrait": str(state_dir.parent / "portrait_a"),
        "landscape": str(state_dir.parent / "landscape_a"),
        "main_player": kwargs["main_sources"].split("|")[0],
    }
    left_on = {}
    for name, source_dir in sources.items():
        Path(source_dir).mkdir(parents=True, exist_ok=True)
        videos = []
        for index in (1, 2):
            video = Path(source_dir) / f"{name} scene {index}.mp4"
            video.write_bytes(b"")
            videos.append(str(video))
        left_on[name] = videos
        (state_dir / f"{name}_playlist.tsv").write_text(
            "".join(f"{c}\n" for c in videos), encoding="utf-8"
        )
        (state_dir / f"{name}_status.txt").write_text(f"video={videos[1]}\n", encoding="utf-8")
    return left_on


def _run_start_core_session(kwargs: dict) -> str:
    with patch("fun_time.windows_bridge_startup.reap_orphaned_satellites"), patch(
        "fun_time.windows_bridge_startup.ensure_broker"
    ), patch("fun_time.windows_bridge_startup.launch_core_apps"):
        return _start_core_session(kwargs)


def test_each_satellite_opens_on_an_empty_list_until_the_app_hands_it_its_slideshow(
        tmp_path: Path):
    kwargs = _start_core_session_kwargs(tmp_path)
    _seed_resumable_session(kwargs)
    kept_aside = kwargs["state_dir"] / "portrait_playlist.kept.tsv"
    kept_aside.write_text("C:/v/old.mp4\n", encoding="utf-8")

    _run_start_core_session(kwargs)

    for launch in (kwargs["portrait"], kwargs["landscape"]):
        assert read_playlist(Path(launch.channels.playlist)) == []
        assert not Path(launch.channels.command).exists()
    assert not kept_aside.exists()


def test_no_satellite_starts_on_the_status_the_last_session_left(tmp_path: Path):
    kwargs = _start_core_session_kwargs(tmp_path)
    _seed_resumable_session(kwargs)

    _run_start_core_session(kwargs)

    for launch in (kwargs["portrait"], kwargs["landscape"]):
        assert not Path(launch.channels.status).exists(), (
            "the wait for this Satellite to draw would end at once on what it drew last session")


def test_start_core_session_opens_the_primary_slot_in_the_mode_it_was_left_in(tmp_path: Path):
    kwargs = _start_core_session_kwargs(tmp_path)
    _seed_resumable_session(kwargs)
    write_shared_state(
        shared_state_path(kwargs["state_dir"]), BridgeState(main_mode=MainMode.GENAU)
    )

    assert _run_start_core_session(kwargs) == "genau"

    assert kwargs["genau_cmd_file"].read_text(encoding="utf-8").splitlines() == [
        "PAUSE", "SET_VOLUME 100 0",
    ]
    assert kwargs["main_funestra_cmd_file"].read_text(encoding="utf-8").splitlines()[0] == "SHOW genau"
    assert kwargs["main_funestra_paused_file"].read_text(encoding="utf-8") == "1"


def test_start_core_session_puts_the_primary_back_in_the_snippet_it_was_running(tmp_path: Path):
    kwargs = _start_core_session_kwargs(tmp_path)
    left_on = _seed_resumable_session(kwargs)
    write_shared_state(shared_state_path(kwargs["state_dir"]), BridgeState(
        main_snippet_video=left_on["main_player"][1], main_snippet_bounds_ms="2000 4000"))

    _run_start_core_session(kwargs)

    assert "SET_SNIPPET 2000 4000" in kwargs["main_funestra_cmd_file"].read_text(
        encoding="utf-8"
    ).splitlines()


def _left_playing_at(kwargs: dict, *, main: float) -> None:
    write_shared_state(shared_state_path(kwargs["state_dir"]), BridgeState(main_speed=main))


def _queued(command_file) -> list[str]:
    path = Path(command_file)
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def test_a_reopen_hands_the_main_funestra_the_rate_it_was_playing_at(tmp_path: Path):
    kwargs = _start_core_session_kwargs(tmp_path)
    _seed_resumable_session(kwargs)
    _left_playing_at(kwargs, main=0.25)

    _run_start_core_session(kwargs)

    assert "SET_SPEED 0.25" in _queued(kwargs["main_funestra_cmd_file"])
    assert not any(verb.startswith("SET_SPEED")
                   for launch in (kwargs["portrait"], kwargs["landscape"])
                   for verb in _queued(launch.channels.command))


def test_a_reopen_hands_the_main_funestra_back_the_unlock_it_was_left_in(tmp_path: Path):
    kwargs = _start_core_session_kwargs(tmp_path)
    _seed_resumable_session(kwargs)
    write_shared_state(shared_state_path(kwargs["state_dir"]), BridgeState(main_locked=False))

    _run_start_core_session(kwargs)

    assert "LOCK_OFF" in _queued(kwargs["main_funestra_cmd_file"])


def test_a_reopen_hands_genau_back_the_robot_hand_it_was_left_with(tmp_path: Path):
    kwargs = _start_core_session_kwargs(tmp_path)
    _seed_resumable_session(kwargs)
    write_shared_state(shared_state_path(kwargs["state_dir"]),
                       BridgeState(genau_speed=76, genau_learned=True))

    _run_start_core_session(kwargs)

    queued = _queued(kwargs["genau_cmd_file"])
    assert queued[0] == "PAUSE", "the fresh session's reset must still lead"
    assert queued[-2:] == ["SPEED 76", "LEARNED_ON"]


def test_start_core_session_drops_a_snippet_whose_video_did_not_come_back(tmp_path: Path):
    kwargs = _start_core_session_kwargs(tmp_path)
    _seed_resumable_session(kwargs)
    write_shared_state(shared_state_path(kwargs["state_dir"]), BridgeState(
        main_snippet_video=str(tmp_path / "deleted.mp4"), main_snippet_bounds_ms="2000 4000"))

    _run_start_core_session(kwargs)

    assert "SET_SNIPPET" not in kwargs["main_funestra_cmd_file"].read_text(encoding="utf-8")


def test_start_core_session_opens_a_fresh_session_in_kino_mode(tmp_path: Path):
    kwargs = _start_core_session_kwargs(tmp_path)

    assert _run_start_core_session(kwargs) == "kino"


def test_start_core_session_reopens_the_main_funestra_with_the_favorites_it_was_left_with(
    tmp_path: Path,
):
    kwargs = _start_core_session_kwargs(tmp_path)
    _seed_resumable_session(kwargs)
    state_file = shared_state_path(kwargs["state_dir"])
    write_shared_state(state_file, BridgeState(main_favorites_filter=True))

    _run_start_core_session(kwargs)

    state = read_shared_state(state_file)
    assert state is not None
    assert state.main_favorites_filter is True


def test_start_core_session_comes_up_at_the_sound_level_it_was_left_at(tmp_path: Path):
    kwargs = _start_core_session_kwargs(tmp_path)
    _seed_resumable_session(kwargs)
    write_shared_state(
        shared_state_path(kwargs["state_dir"]), BridgeState(volume=40, muted=True)
    )

    _run_start_core_session(kwargs)

    state = read_shared_state(shared_state_path(kwargs["state_dir"]))
    assert (state.volume, state.muted) == (40, True)
    assert read_volume(kwargs["audio_volume_file"]) == 0
    assert kwargs["main_funestra_cmd_file"].read_text(encoding="utf-8").splitlines()[1] == (
        "SET_VOLUME 40 1"
    )


def test_start_core_session_clears_an_omnipause_a_crashed_session_left_set(tmp_path: Path):
    kwargs = _start_core_session_kwargs(tmp_path)
    state_file = shared_state_path(kwargs["state_dir"])
    write_shared_state(state_file, BridgeState(omni_paused=True))

    _run_start_core_session(kwargs)

    assert replace(read_shared_state(state_file), main_shuffle_seed=0) == BridgeState()


def test_start_core_session_drops_the_favorites_of_a_main_list_that_comes_out_empty(
        tmp_path: Path):
    kwargs = _start_core_session_kwargs(tmp_path)
    state_file = shared_state_path(kwargs["state_dir"])
    write_shared_state(state_file, BridgeState(main_favorites_filter=True))

    _run_start_core_session(kwargs)

    assert read_shared_state(state_file).main_favorites_filter is False


def test_start_core_session_builds_the_main_list_under_the_settings_it_was_left_in(
        tmp_path: Path):
    kwargs = _start_core_session_kwargs(tmp_path)
    left_on = _seed_resumable_session(kwargs)
    state_dir = kwargs["state_dir"]
    left = BridgeState(main_favorites_filter=True, main_latest=True, main_shuffle_seed=7)
    write_shared_state(shared_state_path(state_dir), left)

    with patch.object(MainList, "write", autospec=True,
                      return_value=WrittenList(["x"], nothing_left=False)) as build:
        _run_start_core_session(kwargs)

    (the_list, settings), asked = build.call_args
    assert (the_list.sources, the_list.state_dir, the_list.metadata_root) == (
        kwargs["main_sources"], state_dir, kwargs["regen_metadata_root"])
    assert settings == MainListSettings.of(left)
    assert asked == {"on_screen": left_on["main_player"][1]}


def test_start_core_session_rebuilds_a_main_list_the_headset_wrote_vr_videos_into(
    tmp_path: Path, caplog
):
    kwargs = _start_core_session_kwargs(tmp_path)
    state_dir = kwargs["state_dir"]
    left_on = _seed_resumable_session(kwargs)
    vr_video = tmp_path / "vr_library" / "headset scene.mp4"
    vr_video.parent.mkdir(parents=True, exist_ok=True)
    vr_video.write_bytes(b"")
    main_funestra_playlist = state_dir / "main_player_playlist.tsv"
    main_funestra_playlist.write_text(
        f"{vr_video}\n{left_on['main_player'][0]}\n", encoding="utf-8"
    )
    (state_dir / "main_player_status.txt").write_text(f"video={vr_video}\n", encoding="utf-8")
    left_browsing_vr_only = BridgeState(main_plays_vr=True, main_plays_flat=False)
    write_shared_state(shared_state_path(state_dir), left_browsing_vr_only)

    with (
        patch("fun_time.windows_bridge_startup.reap_orphaned_satellites"),
        patch(
        "fun_time.windows_bridge_startup.ensure_broker"
    ),
        patch("fun_time.windows_bridge_startup.seed_startup_states"),
        patch("fun_time.windows_bridge_startup.launch_core_apps"),
        caplog.at_level("INFO", logger="fun_time"),
    ):
        _start_core_session(kwargs)

    rebuilt = main_funestra_playlist.read_text(encoding="utf-8").splitlines()
    assert sorted(line.split("\t")[0] for line in rebuilt) == sorted(left_on["main_player"])
    assert "opens at the top of its list" in caplog.text


def test_start_core_session_keeps_the_video_when_it_leaves_the_headset(
    tmp_path: Path, caplog
):
    kwargs = _start_core_session_kwargs(tmp_path)
    state_dir = kwargs["state_dir"]
    left_on = _seed_resumable_session(kwargs)
    vr_video = tmp_path / "vr_library" / "headset scene.mp4"
    vr_video.parent.mkdir(parents=True, exist_ok=True)
    vr_video.write_bytes(b"")
    main_funestra_playlist = state_dir / "main_player_playlist.tsv"
    watching = left_on["main_player"][1]
    main_funestra_playlist.write_text(f"{vr_video}\n{watching}\n", encoding="utf-8")
    (state_dir / "main_player_status.txt").write_text(f"video={watching}\n", encoding="utf-8")

    with (
        patch("fun_time.windows_bridge_startup.reap_orphaned_satellites"),
        patch(
        "fun_time.windows_bridge_startup.ensure_broker"
    ),
        patch("fun_time.windows_bridge_startup.seed_startup_states"),
        patch("fun_time.windows_bridge_startup.launch_core_apps"),
        caplog.at_level("INFO", logger="fun_time"),
    ):
        _start_core_session(kwargs)

    rebuilt = main_funestra_playlist.read_text(encoding="utf-8").splitlines()
    assert rebuilt[0].split("\t")[0] == watching
    assert str(vr_video) not in [line.split("\t")[0] for line in rebuilt]
    assert "opens on the video it was left on" in caplog.text


def test_start_core_session_hands_the_main_snippet_back_across_a_crossing(tmp_path: Path):
    kwargs = _start_core_session_kwargs(tmp_path)
    state_dir = kwargs["state_dir"]
    left_on = _seed_resumable_session(kwargs)
    vr_video = tmp_path / "vr_library" / "headset scene.mp4"
    vr_video.parent.mkdir(parents=True, exist_ok=True)
    vr_video.write_bytes(b"")
    watching = left_on["main_player"][1]
    (state_dir / "main_player_playlist.tsv").write_text(
        f"{vr_video}\n{watching}\n", encoding="utf-8"
    )
    (state_dir / "main_player_status.txt").write_text(f"video={watching}\n", encoding="utf-8")
    write_shared_state(shared_state_path(state_dir), BridgeState(
        main_snippet_video=watching, main_snippet_bounds_ms="1000 4000"))

    with patch("fun_time.windows_bridge_startup.reap_orphaned_satellites"), patch(
        "fun_time.windows_bridge_startup.ensure_broker"
    ), patch("fun_time.windows_bridge_startup.seed_startup_states"), patch("fun_time.windows_bridge_startup.launch_core_apps"):
        _start_core_session(kwargs)

    queued = Path(kwargs["main_funestra_cmd_file"]).read_text(encoding="utf-8")
    assert "SET_SNIPPET 1000 4000" in queued


def test_start_core_session_clears_stale_satellite_paused_flags(tmp_path: Path):
    kwargs = _start_core_session_kwargs(tmp_path)
    portrait_paused = kwargs["portrait"].channels.paused
    landscape_paused = kwargs["landscape"].channels.paused
    portrait_paused.parent.mkdir(parents=True, exist_ok=True)
    portrait_paused.write_text("1", encoding="utf-8")
    landscape_paused.write_text("1", encoding="utf-8")

    with patch("fun_time.windows_bridge_startup.reap_orphaned_satellites"), patch(
        "fun_time.windows_bridge_startup.ensure_broker"
    ), patch("fun_time.windows_bridge_startup.seed_startup_states"), patch("fun_time.windows_bridge_startup.launch_core_apps"):
        _start_core_session(kwargs)

    assert portrait_paused.read_text(encoding="utf-8") == "0"
    assert landscape_paused.read_text(encoding="utf-8") == "0"


def test_start_core_session_parks_the_osr2_before_the_startup_wait(tmp_path: Path):
    kwargs = _start_core_session_kwargs(tmp_path)
    broker_cmd_file = kwargs["broker_cmd_file"]

    with patch("fun_time.windows_bridge_startup.reap_orphaned_satellites"), patch(
        "fun_time.windows_bridge_startup.ensure_broker"
    ), patch("fun_time.windows_bridge_startup.seed_startup_states"), patch("fun_time.windows_bridge_startup.launch_core_apps"):
        _start_core_session(kwargs)

    assert broker_cmd_file.read_text(encoding="utf-8").split() == [osr2_hold.PARK]


GENAUS_FILES = {
    "genau_command_file": "a-state-dir/genau_cmd.txt",
    "genau_paused_file": "a-state-dir/genau_paused.txt",
    "genau_status_file": "a-state-dir/genau_status.txt",
}


_MANIFEST_FIELDS_OF_A_MAIN_FUNESTRA = {
    "python_exe": ("executables", "python_exe"),
    "main_funestra_module": ("modules", "main_funestra_module"),
    "config_path": ("runtime", "config_path"),
    "sibling_checkouts": ("runtime", "sibling_checkouts"),
    "playlist_file": ("commands", "main_funestra_playlist_file"),
    "command_file": ("commands", "main_funestra_cmd_file"),
    "paused_file": ("commands", "main_funestra_paused_file"),
    "status_file": ("commands", "main_funestra_status_file"),
    "console_file": ("commands", "main_funestra_console_file"),
    "dashboard_cmd_file": ("commands", "dashboard_cmd_file"),
    "notice_file": ("commands", "main_funestra_notice_file"),
    "osr2_port": ("commands", "osr2_slot_port"),
    "genau_command_file": ("commands", "genau_cmd_file"),
    "genau_paused_file": ("commands", "genau_paused_file"),
    "genau_status_file": ("commands", "genau_status_file"),
    "genau_folders": ("media", "genau_flat_flicks"),
    "metadata_dir": ("regen", "metadata_root"),
    "origenerator_dir": ("runtime", "origenerator_dir"),
    "origenerator_cmd_file": ("commands", "origenerator_cmd_file"),
    "vr_library_dirs": ("media", "vr_library_dirs"),
}
_GENAU_STARTS = {"genau_start_flick": "start_flick", "genau_latest": "latest",
                 "genau_favorites": "favorites", "genau_enhanced": "enhanced",
                 "genau_orientations": "orientations"}


def _a_main_funestra_launch(tmp_path: Path, **overrides) -> dict:
    launch = dict(
        python_exe="python.exe", main_funestra_module="main_funestra", config_path="cfg.json",
        playlist_file="pl.tsv", command_file="cmd", paused_file="paused",
        status_file="status", console_file="console.json",
        dashboard_cmd_file="dash_cmd.txt", notice_file="", osr2_port="", genau_folders="",
        metadata_dir="", sibling_checkouts="", state_dir="a-state-dir",
        origenerator_dir="", origenerator_cmd_file="", vr_library_dirs="",
        main_funestra_x=0, main_funestra_y=0, main_funestra_width=100, main_funestra_height=100,
        log_file=tmp_path / "main_funestra.log", **GENAUS_FILES)
    launch.update(overrides)
    manifest = desktop_manifest(tmp_path / "app")
    sections = {}
    for name, (section, field) in _MANIFEST_FIELDS_OF_A_MAIN_FUNESTRA.items():
        sections.setdefault(section, {})[field] = launch[name]
    return {
        "m": replace(manifest, **{section: replace(getattr(manifest, section), **fields)
                               for section, fields in sections.items()}),
        "state_dir": launch["state_dir"], "log_file": launch["log_file"],
        "rect": WindowRect(launch["main_funestra_x"], launch["main_funestra_y"],
                        launch["main_funestra_width"], launch["main_funestra_height"]),
        "genau": GenauStart(**{field: launch[name] for name, field in _GENAU_STARTS.items()
                            if name in launch})}


def _launched_main_funestra(tmp_path: Path, **overrides) -> list[str]:
    class FakeProc:
        pid = 42

    with patch("fun_time.windows_bridge_startup.subprocess.Popen", return_value=FakeProc()) as popen, patch(
        "fun_time.windows_bridge_startup.hidden_subprocess_kwargs", return_value={}
    ):
        launch_main_funestra(**_a_main_funestra_launch(tmp_path, **overrides))
    return popen.call_args.args[0]


@pytest.mark.parametrize("metadata_dir", ["", "C:/example/library/metadata"])
def test_the_line_it_builds_parses_in_the_main_funestras_own_parser(tmp_path: Path, metadata_dir: str):
    command = _launched_main_funestra(tmp_path, metadata_dir=metadata_dir)

    args = main_funestra_parser({}).parse_args(command[command.index("-m") + 2:])

    assert args.metadata_dir == (Path(metadata_dir) if metadata_dir else None)


def test_the_main_funestra_is_told_the_vr_folders_whose_videos_it_never_zooms(tmp_path: Path):
    command = _launched_main_funestra(
        tmp_path, vr_library_dirs="C:/example/vr | C:/example/more vr")

    args = main_funestra_parser({}).parse_args(command[command.index("-m") + 2:])

    assert args.vr_folder == [Path("C:/example/vr"), Path("C:/example/more vr")]


def test_genaus_files_are_named_by_the_session_never_found_by_genau(tmp_path: Path):
    command = _launched_main_funestra(tmp_path)

    assert command[command.index("--genau-command-file") + 1] == "a-state-dir/genau_cmd.txt"
    assert command[command.index("--genau-paused-file") + 1] == "a-state-dir/genau_paused.txt"
    assert command[command.index("--genau-status-file") + 1] == "a-state-dir/genau_status.txt"


def test_kino_reads_the_gallery_names_where_the_hosted_origenerator_keeps_them(tmp_path: Path):
    checkout = tmp_path / "origenerator"
    checkout.mkdir()
    (checkout / HOSTED_CONTRACT_FILE).write_text(
        json.dumps({"gallery_names_file": "state/gallery_names.json"}), encoding="utf-8")

    with patch("fun_time.hosted_contract.primary_checkout_of", lambda _checkout: tmp_path):
        command = _launched_main_funestra(tmp_path, origenerator_dir=str(checkout))

    args = main_funestra_parser({}).parse_args(command[command.index("-m") + 2:])
    assert args.gallery_names_file == tmp_path / "state" / "gallery_names.json"


def test_an_origenerator_that_keeps_no_gallery_names_hands_kino_none(tmp_path: Path):
    command = _launched_main_funestra(tmp_path, origenerator_dir=str(tmp_path))

    assert "--gallery-names-file" not in command


def test_genau_is_handed_origenerators_commands(tmp_path: Path):
    command = _launched_main_funestra(tmp_path, origenerator_cmd_file="a-state-dir/origenerator_cmd.txt")

    assert command[command.index("--origenerator-command-file") + 1] == (
        "a-state-dir/origenerator_cmd.txt")


def test_the_main_funestra_opens_genau_on_the_flick_it_was_left_showing(tmp_path: Path):
    command = _launched_main_funestra(tmp_path, genau_start_flick="C:/flicks/alpha.mp4")

    assert command[command.index("--genau-start-flick") + 1] == "C:/flicks/alpha.mp4"


def test_the_main_funestra_names_no_flick_for_a_session_with_none_to_resume(tmp_path: Path):
    assert "--genau-start-flick" not in _launched_main_funestra(tmp_path, genau_start_flick="")


def test_the_launch_names_latest_only_for_a_session_left_browsing_it(tmp_path: Path):
    assert "--genau-latest" in _launched_main_funestra(tmp_path, genau_latest=True)
    assert "--genau-latest" not in _launched_main_funestra(tmp_path, genau_latest=False)


def test_the_launch_names_favorites_only_for_a_session_left_with_them(tmp_path: Path):
    assert "--genau-favorites" in _launched_main_funestra(tmp_path, genau_favorites=True)
    assert "--genau-favorites" not in _launched_main_funestra(tmp_path, genau_favorites=False)


def test_the_launch_names_enhanceds_only_for_a_session_left_with_it(tmp_path: Path):
    assert "--genau-enhanced" in _launched_main_funestra(tmp_path, genau_enhanced=True)
    assert "--genau-enhanced" not in _launched_main_funestra(tmp_path, genau_enhanced=False)


def test_the_launch_names_genaus_orientations_only_for_a_session_left_narrowed(tmp_path: Path):
    def named(orientations) -> list[str]:
        command = _launched_main_funestra(tmp_path, genau_orientations=orientations)
        if "--genau-orientations" not in command:
            return []
        at = command.index("--genau-orientations") + 1
        return ["--genau-orientations", *[word for word in command[at:at + 2]
                                           if word in ("portrait", "landscape")]]

    assert named((True, True)) == []
    assert named((True, False)) == ["--genau-orientations", "portrait"]
    assert named((False, False)) == ["--genau-orientations"]


def test_the_main_funestra_is_handed_where_its_messages_are_read(tmp_path: Path):
    command = _launched_main_funestra(tmp_path, notice_file="a-state-dir/main_player_notice.txt")

    assert Path(command[command.index(channel_flag("notice")) + 1]) == Path(
        "a-state-dir/main_player_notice.txt")


def test_what_the_main_funestra_says_as_it_dies_importing_is_what_the_alert_quotes(tmp_path: Path):
    checkout = tmp_path / "a-fun-time-checkout"
    checkout.mkdir()
    (checkout / "a_sibling_without_the_name.py").write_text("", encoding="utf-8")
    (checkout / "a_main_funestra_that_dies_importing.py").write_text(
        "from a_sibling_without_the_name import a_name_it_never_had\n", encoding="utf-8")
    log = tmp_path / "state" / "main_funestra.log"
    logs = logs_as_they_stand(log)
    real_popen = subprocess.Popen
    started: list[subprocess.Popen] = []

    def started_and_kept(*args, **kwargs) -> subprocess.Popen:
        started.append(real_popen(*args, **kwargs))
        return started[-1]

    with patch.object(NAMER, "named_exe", side_effect=lambda exe, _role: str(exe)), \
         patch("fun_time.windows_bridge_startup.subprocess.Popen", side_effect=started_and_kept):
        pid = launch_main_funestra(**_a_main_funestra_launch(
            tmp_path, python_exe=sys.executable, main_funestra_module="a_main_funestra_that_dies_importing",
            log_file=log, sibling_checkouts=str(checkout)))
    started[0].wait(timeout=60)

    with pytest.raises(FunestraDied) as died:
        raise_if_a_funestra_died([LaunchedFunestra("the Main Funestra", pid, logs)])

    assert ("cannot import name 'a_name_it_never_had' from 'a_sibling_without_the_name'"
            in funestra_died_message(died.value.funestra, died.value.said))


def test_the_main_funestras_memory_is_kept_out_of_the_checkout_its_config_sits_in(tmp_path: Path):
    class FakeProc:
        def __init__(self, pid: int):
            self.pid = pid

    with patch("fun_time.windows_bridge_startup.subprocess.Popen", return_value=FakeProc(7)) as popen, patch(
        "fun_time.windows_bridge_startup.hidden_subprocess_kwargs", return_value={}
    ):
        launch_main_funestra(**_a_main_funestra_launch(
            tmp_path,
            python_exe="python.exe",
            main_funestra_module="main_funestra",
            config_path="cfg.json",
            playlist_file="pl.tsv",
            command_file="cmd",
            paused_file="paused",
            status_file="status",
            console_file="console.json",
            dashboard_cmd_file="dash_cmd.txt",
            log_file=tmp_path / "main_funestra.log",
            state_dir=tmp_path,
            main_funestra_x=0,
            main_funestra_y=0,
            main_funestra_width=100,
            main_funestra_height=100,
        ))

    command = popen.call_args.args[0]
    assert command[command.index("--state-dir") + 1] == str(tmp_path)


def test_launch_main_funestra_forwards_metadata_dir_when_given(tmp_path: Path):
    class FakeProc:
        def __init__(self, pid: int):
            self.pid = pid

    with patch("fun_time.windows_bridge_startup.subprocess.Popen", return_value=FakeProc(7)) as popen, patch(
        "fun_time.windows_bridge_startup.hidden_subprocess_kwargs", return_value={}
    ):
        launch_main_funestra(**_a_main_funestra_launch(
            tmp_path,
            python_exe="python.exe",
            main_funestra_module="main_funestra",
            config_path="cfg.json",
            playlist_file="pl.tsv",
            command_file="cmd",
            paused_file="paused",
            status_file="status",
            console_file="console.json",
            dashboard_cmd_file="dash_cmd.txt",
            log_file=tmp_path / "main_funestra.log",
            state_dir=tmp_path,
            main_funestra_x=0,
            main_funestra_y=0,
            main_funestra_width=100,
            main_funestra_height=100,
            metadata_dir="C:/videos/metadata",
        ))

    command = popen.call_args.args[0]
    assert "--metadata-dir" in command
    assert command[command.index("--metadata-dir") + 1] == "C:/videos/metadata"


def test_launch_main_funestra_omits_metadata_dir_when_absent(tmp_path: Path):
    class FakeProc:
        def __init__(self, pid: int):
            self.pid = pid

    with patch("fun_time.windows_bridge_startup.subprocess.Popen", return_value=FakeProc(7)) as popen, patch(
        "fun_time.windows_bridge_startup.hidden_subprocess_kwargs", return_value={}
    ):
        launch_main_funestra(**_a_main_funestra_launch(
            tmp_path,
            python_exe="python.exe",
            main_funestra_module="main_funestra",
            config_path="cfg.json",
            playlist_file="pl.tsv",
            command_file="cmd",
            paused_file="paused",
            status_file="status",
            console_file="console.json",
            dashboard_cmd_file="dash_cmd.txt",
            log_file=tmp_path / "main_funestra.log",
            state_dir=tmp_path,
            main_funestra_x=0,
            main_funestra_y=0,
            main_funestra_width=100,
            main_funestra_height=100,
        ))

    assert "--metadata-dir" not in popen.call_args.args[0]


def test_launch_main_funestra_forwards_genaus_folders_when_given(tmp_path: Path):
    class FakeProc:
        def __init__(self, pid: int):
            self.pid = pid

    with patch("fun_time.windows_bridge_startup.subprocess.Popen", return_value=FakeProc(7)) as popen, patch(
        "fun_time.windows_bridge_startup.hidden_subprocess_kwargs", return_value={}
    ):
        launch_main_funestra(**_a_main_funestra_launch(
            tmp_path,
            python_exe="python.exe",
            main_funestra_module="main_funestra",
            config_path="cfg.json",
            playlist_file="pl.tsv",
            command_file="cmd",
            paused_file="paused",
            status_file="status",
            console_file="console.json",
            dashboard_cmd_file="dash_cmd.txt",
            log_file=tmp_path / "main_funestra.log",
            state_dir=tmp_path,
            main_funestra_x=0,
            main_funestra_y=0,
            main_funestra_width=100,
            main_funestra_height=100,
            genau_folders="C:/videos/genau/flicks/2D|C:/videos/more/flicks/2D",
        ))

    command = popen.call_args.args[0]
    assert command[command.index("--genau-folders") + 1] == (
        "C:/videos/genau/flicks/2D|C:/videos/more/flicks/2D")


def test_launch_main_funestra_omits_genaus_folders_when_absent(tmp_path: Path):
    class FakeProc:
        def __init__(self, pid: int):
            self.pid = pid

    with patch("fun_time.windows_bridge_startup.subprocess.Popen", return_value=FakeProc(7)) as popen, patch(
        "fun_time.windows_bridge_startup.hidden_subprocess_kwargs", return_value={}
    ):
        launch_main_funestra(**_a_main_funestra_launch(
            tmp_path,
            python_exe="python.exe",
            main_funestra_module="main_funestra",
            config_path="cfg.json",
            playlist_file="pl.tsv",
            command_file="cmd",
            paused_file="paused",
            status_file="status",
            console_file="console.json",
            dashboard_cmd_file="dash_cmd.txt",
            log_file=tmp_path / "main_funestra.log",
            state_dir=tmp_path,
            main_funestra_x=0,
            main_funestra_y=0,
            main_funestra_width=100,
            main_funestra_height=100,
        ))

    assert "--genau-folders" not in popen.call_args.args[0]


def test_launch_main_funestra_hands_it_fun_times_icon(tmp_path: Path):
    class FakeProc:
        def __init__(self, pid: int):
            self.pid = pid

    with patch("fun_time.windows_bridge_startup.subprocess.Popen", return_value=FakeProc(7)) as popen, patch(
        "fun_time.windows_bridge_startup.hidden_subprocess_kwargs", return_value={}
    ):
        launch_main_funestra(**_a_main_funestra_launch(
            tmp_path,
            python_exe="python.exe",
            main_funestra_module="main_funestra",
            config_path="cfg.json",
            playlist_file="pl.tsv",
            command_file="cmd",
            paused_file="paused",
            status_file="status",
            console_file="console.json",
            dashboard_cmd_file="dash_cmd.txt",
            log_file=tmp_path / "main_funestra.log",
            state_dir=tmp_path,
            main_funestra_x=0,
            main_funestra_y=0,
            main_funestra_width=100,
            main_funestra_height=100,
        ))

    command = popen.call_args.args[0]
    assert command[command.index("--icon") + 1] == str(PROJECT_ICON)


class TestEveryFunestraWearsFunTimesTaskbarIdentity:
    class _FakeProc:
        def __init__(self, pid: int = 1):
            self.pid = pid

    def _launched(self, launch, **kwargs) -> list[str]:
        with patch("fun_time.windows_bridge_startup.subprocess.Popen",
                   return_value=self._FakeProc()) as popen, \
             patch("fun_time.windows_bridge_startup.hidden_subprocess_kwargs", return_value={}):
            launch(**kwargs)
        return popen.call_args.args[0]

    @staticmethod
    def _identity(command: list[str]) -> str | None:
        if "--taskbar-identity" not in command:
            return None
        return command[command.index("--taskbar-identity") + 1]

    def test_the_satellites_are_told_who_they_belong_to(self):
        command = launch_command(
            "python.exe", _a_satellite_channels(), module="satellite",
            placement=WindowPlacement(x=0, y=0, width=100, height=100,
                                      title="Portrait AI Funestra",
                                      taskbar_identity=APP_USER_MODEL_ID))

        assert self._identity(command) == APP_USER_MODEL_ID

    def test_main_funestra_is_told_who_it_belongs_to(self, tmp_path: Path):
        command = self._launched(
            launch_main_funestra, **_a_main_funestra_launch(tmp_path, state_dir=tmp_path))

        assert self._identity(command) == APP_USER_MODEL_ID

    def test_it_is_the_identity_the_pinned_shortcut_is_stamped_with(self):
        assert the_taskbar_identity_a_child_must_be_told() == ("--taskbar-identity", APP_USER_MODEL_ID)

    def test_a_branch_sessions_funestras_join_its_own_button_wearing_its_yellow_letter(
            self, tmp_path: Path, monkeypatch):
        monkeypatch.setenv(preview_marker.FLAG, "1")
        monkeypatch.setattr(preview_marker, "preview_of", lambda checkout: Preview(feature=None))
        monkeypatch.setattr(preview_marker, "INKED_ICON_FOLDER", tmp_path / "inked")
        command = self._launched(
            launch_main_funestra, **_a_main_funestra_launch(tmp_path, state_dir=tmp_path))

        assert self._identity(command) == preview_marker.session_identity(Preview(feature=None))
        assert Path(command[command.index("--icon") + 1]).parent == tmp_path / "inked"


    def test_a_branch_sessions_satellites_wear_its_yellow_letter(self, tmp_path: Path, monkeypatch):
        monkeypatch.setenv(preview_marker.FLAG, "1")
        monkeypatch.setattr(preview_marker, "preview_of", lambda checkout: Preview(feature=None))
        monkeypatch.setattr(preview_marker, "INKED_ICON_FOLDER", tmp_path / "inked")
        state_dir = tmp_path / "state"
        rect = WindowRect(x=0, y=0, width=100, height=100)

        with patch("fun_time.windows_bridge_startup.launch_satellite",
                   side_effect=[202, 303]) as launched:
            launch_core_apps(
                _a_session_manifest(tmp_path),
                _launch(FunTimeFunestra.PORTRAIT, state_dir, rect),
                _launch(FunTimeFunestra.LANDSCAPE, state_dir, rect),
                tmp_path / "core_apps.ini",
            )

        icons = [call.kwargs["placement"].icon for call in launched.call_args_list]
        assert [icon.parent for icon in icons] == [tmp_path / "inked"] * 2

    def test_the_random_faves_browser_joins_the_sessions_button_wearing_its_letter(
            self, monkeypatch):
        monkeypatch.delenv(preview_marker.FLAG, raising=False)
        dressed, worn = [], []
        monkeypatch.setattr(preview_marker, "dress_window",
                            lambda hwnd, app_id, app: dressed.append((hwnd, app_id)))
        monkeypatch.setattr(windows_bridge_startup, "set_the_icon_alt_tab_draws",
                            lambda hwnd, icon: worn.append((hwnd, Path(icon))))
        monkeypatch.setattr(windows_bridge_startup, "take_the_overlay_icon_off", lambda hwnd: None)

        windows_bridge_startup.dress_as_one_of_the_sessions_windows(4242)

        assert dressed == [(4242, APP_USER_MODEL_ID)]
        assert worn == [(4242, PROJECT_ICON)]

    def test_the_random_faves_browser_leaves_chromes_profile_picture_off_the_sessions_button(
            self, monkeypatch):
        events = []
        monkeypatch.setattr(preview_marker, "dress_window",
                            lambda hwnd, app_id, app: events.append(("dressed", hwnd)))
        monkeypatch.setattr(windows_bridge_startup, "set_the_icon_alt_tab_draws",
                            lambda hwnd, icon: None)
        monkeypatch.setattr(windows_bridge_startup, "take_the_overlay_icon_off",
                            lambda hwnd: events.append(("overlay icon off", hwnd)))

        windows_bridge_startup.dress_as_one_of_the_sessions_windows(4242)

        assert events == [("dressed", 4242), ("overlay icon off", 4242)]

    def test_a_taskbar_that_refuses_to_take_the_overlay_icon_off_is_logged_and_the_session_goes_on(
            self, monkeypatch, caplog):
        monkeypatch.setattr(preview_marker, "dress_window", lambda hwnd, app_id, app: None)
        monkeypatch.setattr(windows_bridge_startup, "set_the_icon_alt_tab_draws",
                            lambda hwnd, icon: None)

        def refuse(hwnd):
            raise OSError("CoCreateInstance(TaskbarList) failed: HRESULT 0x80070057")

        monkeypatch.setattr(windows_bridge_startup, "take_the_overlay_icon_off", refuse)

        with caplog.at_level(logging.INFO, logger=windows_bridge_startup.logger.name):
            windows_bridge_startup.dress_as_one_of_the_sessions_windows(4242)

        assert "0x80070057" in caplog.text


class TestTheCheckoutsTheMainFunestraStartsWith:
    class _Proc:
        pid = 42

    def _popen(self):
        return patch("fun_time.windows_bridge_startup.subprocess.Popen",
                     return_value=self._Proc())

    @staticmethod
    def _main_funestra(tmp_path: Path, **overrides):
        return _a_main_funestra_launch(tmp_path, state_dir=tmp_path, **overrides)

    @staticmethod
    def _path(popen) -> list[str]:
        return popen.call_args.kwargs["env"]["PYTHONPATH"].split(os.pathsep)

    def test_a_siblings_branch_runs_ahead_of_the_install_the_venv_pins(self, tmp_path: Path):
        checkout = tmp_path / "worktree"
        checkout.mkdir()

        with self._popen() as popen, patch(
                "fun_time.windows_bridge_startup.hidden_subprocess_kwargs", return_value={}):
            launch_main_funestra(**self._main_funestra(tmp_path, sibling_checkouts=str(checkout)))

        assert self._path(popen)[0] == str(checkout)

    def test_a_change_spanning_two_repos_runs_both_its_branches_together(self, tmp_path: Path):
        fun_time, core = tmp_path / "fun_time", tmp_path / "funestra"
        fun_time.mkdir()
        core.mkdir()

        with self._popen() as popen, patch(
                "fun_time.windows_bridge_startup.hidden_subprocess_kwargs", return_value={}):
            launch_main_funestra(**self._main_funestra(
                tmp_path, sibling_checkouts=os.pathsep.join([str(fun_time), str(core)])))

        assert self._path(popen)[:2] == [str(fun_time), str(core)]

    def test_naming_none_leaves_it_to_its_venv(self, tmp_path: Path):
        with self._popen() as popen, patch(
                "fun_time.windows_bridge_startup.hidden_subprocess_kwargs", return_value={}):
            launch_main_funestra(**self._main_funestra(tmp_path))

        assert "env" not in popen.call_args.kwargs

    def test_a_checkout_that_is_gone_is_dropped_rather_than_fatal(self, tmp_path: Path):
        with self._popen() as popen, patch(
                "fun_time.windows_bridge_startup.hidden_subprocess_kwargs", return_value={}):
            launch_main_funestra(**self._main_funestra(tmp_path, sibling_checkouts=str(tmp_path / "removed")))

        assert "env" not in popen.call_args.kwargs


def test_launch_main_funestra_sends_child_output_to_its_own_log(tmp_path: Path):
    class FakeProc:
        pid = 43

    log_file = tmp_path / "main_funestra.log"
    with patch("fun_time.windows_bridge_startup.subprocess.Popen", return_value=FakeProc()) as popen, patch(
        "fun_time.windows_bridge_startup.hidden_subprocess_kwargs", return_value={}
    ):
        launch_main_funestra(**_a_main_funestra_launch(
            tmp_path,
            python_exe="pythonw.exe",
            main_funestra_module="main_funestra",
            config_path="cfg.json",
            playlist_file="state/main_player_playlist.tsv",
            command_file="state/main_player_cmd.txt",
            paused_file="state/main_player_paused.txt",
            status_file="state/main_player_status.txt",
            console_file="state/main_player_console.json",
            dashboard_cmd_file="state/dashboard_cmd.txt",
            log_file=log_file,
            state_dir=tmp_path,
            main_funestra_x=100,
            main_funestra_y=200,
            main_funestra_width=300,
            main_funestra_height=400,
        ))

    stream = popen.call_args.kwargs["stdout"]
    assert popen.call_args.kwargs["stderr"] is stream
    assert Path(stream.name) == log_file
    assert stream.closed
    assert "-m main_funestra" in log_file.read_text(encoding="utf-8")


def test_launching_the_main_funestra_starts_it_and_says_which_process_it_is(tmp_path: Path):
    class FakeProc:
        def __init__(self, pid: int):
            self.pid = pid

    with patch("fun_time.windows_bridge_startup.subprocess.Popen", return_value=FakeProc(43)) as popen, patch(
        "fun_time.windows_bridge_startup.hidden_subprocess_kwargs", return_value={"creationflags": 1}
    ):
        launch = _a_main_funestra_launch(
            tmp_path,
            python_exe="python.exe",
            main_funestra_module="main_funestra",
            config_path="cfg.json",
            playlist_file="state/main_player_playlist.tsv",
            command_file="state/main_player_cmd.txt",
            paused_file="state/main_player_paused.txt",
            status_file="state/main_player_status.txt",
            console_file="state/main_player_console.json",
            dashboard_cmd_file="state/dashboard_cmd.txt",
            osr2_port="50599",
            log_file=tmp_path / "main_funestra.log",
            state_dir=tmp_path,
            main_funestra_x=100,
            main_funestra_y=200,
            main_funestra_width=300,
            main_funestra_height=400,
        )
        pid = launch_main_funestra(**launch)

    assert pid == 43
    assert popen.call_args.kwargs["creationflags"] == 1
    assert popen.call_args.args[0] == [
        "python.exe",
        "-m",
        "main_funestra",
        "--config",
        "cfg.json",
        channel_flag("playlist"),
        str(Path("state/main_player_playlist.tsv")),
        channel_flag("command"),
        str(Path("state/main_player_cmd.txt")),
        channel_flag("paused"),
        str(Path("state/main_player_paused.txt")),
        channel_flag("status"),
        str(Path("state/main_player_status.txt")),
        channel_flag("console"),
        str(Path("state/main_player_console.json")),
        channel_flag("drive"),
        str(Path(launch["m"].commands.genau_drive_file)),
        channel_flag("dashboard_cmd"),
        str(Path("state/dashboard_cmd.txt")),
        channel_flag("osr2_port"),
        "50599",
        "--state-dir",
        str(tmp_path),
        "--x",
        "100",
        "--y",
        "200",
        "--width",
        "300",
        "--height",
        "400",
        "--icon",
        str(PROJECT_ICON),
        "--hidden",
        *the_taskbar_identity_a_child_must_be_told(),
        "--genau-command-file",
        "a-state-dir/genau_cmd.txt",
        "--genau-paused-file",
        "a-state-dir/genau_paused.txt",
        "--genau-status-file",
        "a-state-dir/genau_status.txt",
        "--origenerator-command-file",
        launch["m"].commands.origenerator_cmd_file,
    ]


class _FakeProc:
    def __init__(self, pid: int):
        self.pid = pid


_DASHBOARD_COMMAND = [
    "python.exe", "-m", "fun_time.dashboard_app", "windows_bridge_launch.ini",
    "--x", "10", "--y", "20", "--width", "30", "--height", "40",
    "--rfb-x", "5", "--rfb-y", "44", "--rfb-width", "31", "--rfb-height", "96",
]
_AUDIO_COMMAND = [
    "python.exe", "-m", "fun_time.audio_companion_app",
    "--config", "cfg.json", "--audio-folder", "audio",
]
_A_UI_PLAN = WindowLayoutPlan(
    portrait=WindowRect(0, 0, 1, 1), landscape=WindowRect(0, 0, 1, 1),
    dashboard=WindowRect(10, 20, 30, 40), random_faves_browser=WindowRect(5, 44, 31, 96))


def _a_companions_manifest(tmp_path: Path, *, dashboard_enabled: bool = True,
                           python_exe="python.exe", sibling_checkouts="", **sections):
    manifest = _a_session_manifest(
        tmp_path, executables={"python_exe": str(python_exe)},
        modules={"dashboard_module": "fun_time.dashboard_app",
                     "audio_module": "fun_time.audio_companion_app"},
        runtime={"config_path": "cfg.json", "sibling_checkouts": sibling_checkouts},
        media={"genau_audio": "audio"}, **sections)
    return replace(manifest, dashboard_enabled=dashboard_enabled)


def _call_launch_ui_companions(tmp_path, result_file, *, dashboard_enabled, **over):
    launch_ui_companions(
        _a_companions_manifest(tmp_path, dashboard_enabled=dashboard_enabled, **over),
        plan=_A_UI_PLAN,
        manifest_path="windows_bridge_launch.ini",
        dashboard_log_file=None,
        result_file=result_file,
    )


def _ui_result(result_file):
    parser = configparser.ConfigParser()
    parser.optionxform = str
    parser.read(result_file, encoding="utf-8")
    return parser["result"]


def test_launch_ui_companions_launches_dashboard_and_audio(tmp_path: Path):
    result_file = tmp_path / "ui_companions.ini"

    with patch(
        "fun_time.windows_bridge_startup.subprocess.Popen",
        side_effect=[_FakeProc(11), _FakeProc(33)],
    ) as popen, patch(
        "fun_time.windows_bridge_startup.hidden_subprocess_kwargs", return_value={"creationflags": 1}
    ):
        _call_launch_ui_companions(tmp_path, result_file, dashboard_enabled=True)

    assert popen.call_count == 2
    assert popen.call_args_list[0].args[0] == _DASHBOARD_COMMAND
    assert popen.call_args_list[1].args[0] == _AUDIO_COMMAND

    result = _ui_result(result_file)
    assert result["dashboard_pid"] == "11"
    assert result["audio_pid"] == "33"
    assert set(result.keys()) == {"dashboard_pid", "audio_pid"}


def test_launch_ui_companions_sends_both_companions_to_the_named_checkouts(tmp_path: Path):
    checkout = tmp_path / "funestra"
    checkout.mkdir()
    result_file = tmp_path / "ui_companions.ini"

    with patch(
        "fun_time.windows_bridge_startup.subprocess.Popen",
        side_effect=[_FakeProc(11), _FakeProc(33)],
    ) as popen, patch(
        "fun_time.windows_bridge_startup.hidden_subprocess_kwargs", return_value={}
    ):
        _call_launch_ui_companions(tmp_path, result_file, dashboard_enabled=True,
                                   sibling_checkouts=str(checkout))

    for call in popen.call_args_list:
        assert call.kwargs["env"]["PYTHONPATH"].split(os.pathsep)[0] == str(checkout)


def test_the_dashboard_and_the_sound_start_ahead_of_background_work(tmp_path: Path):
    with patch(
        "fun_time.windows_bridge_startup.subprocess.Popen",
        side_effect=[_FakeProc(11), _FakeProc(33)],
    ) as popen:
        _call_launch_ui_companions(tmp_path, tmp_path / "ui_companions.ini", dashboard_enabled=True)

    assert [bool(call.kwargs["creationflags"] & subprocess.ABOVE_NORMAL_PRIORITY_CLASS)
            for call in popen.call_args_list] == [True, True]


def test_launch_ui_companions_skips_dashboard_when_disabled(tmp_path: Path):
    result_file = tmp_path / "ui_companions.ini"

    with patch(
        "fun_time.windows_bridge_startup.subprocess.Popen",
        side_effect=[_FakeProc(33)],
    ) as popen, patch(
        "fun_time.windows_bridge_startup.hidden_subprocess_kwargs", return_value={"creationflags": 1}
    ):
        _call_launch_ui_companions(tmp_path, result_file, dashboard_enabled=False)

    assert popen.call_count == 1
    assert popen.call_args_list[0].args[0] == _AUDIO_COMMAND

    result = _ui_result(result_file)
    assert result["dashboard_pid"] == "0"
    assert result["audio_pid"] == "33"


def test_launch_core_apps_spawns_two_native_satellites_and_writes_result(tmp_path: Path):
    result_file = tmp_path / "core_apps.ini"
    state_dir = tmp_path / "state"
    portrait_playlist = state_dir / "portrait_playlist.tsv"
    landscape_playlist = state_dir / "landscape_playlist.tsv"
    portrait_rect = WindowRect(x=2560, y=0, width=1440, height=2500)
    landscape_rect = WindowRect(x=1664, y=0, width=896, height=1392)

    with patch(
        "fun_time.windows_bridge_startup.launch_satellite", side_effect=[202, 303]
    ) as launch_satellite_mock:
        launch_core_apps(
            _a_session_manifest(tmp_path, executables={"python_exe": "fun_time_python.exe"},
                                modules={"satellite_module": "satellite"}),
            _launch(FunTimeFunestra.PORTRAIT, state_dir, portrait_rect),
            _launch(FunTimeFunestra.LANDSCAPE, state_dir, landscape_rect),
            result_file,
        )

    assert launch_satellite_mock.call_count == 2
    portrait_kwargs = launch_satellite_mock.call_args_list[0].kwargs
    landscape_kwargs = launch_satellite_mock.call_args_list[1].kwargs
    for call in launch_satellite_mock.call_args_list:
        assert call.args[0].python_exe == "fun_time_python.exe"
        assert call.args[0].module == "satellite"

    assert portrait_kwargs["placement"].title == "Portrait AI Funestra"
    assert portrait_kwargs["channels"].playlist == portrait_playlist
    assert portrait_kwargs["channels"].command == state_dir / "portrait_cmd.txt"
    assert portrait_kwargs["channels"].paused == state_dir / "portrait_paused.txt"
    assert portrait_kwargs["channels"].status == state_dir / "portrait_status.txt"

    assert landscape_kwargs["placement"].title == "Landscape AI Funestra"
    assert landscape_kwargs["channels"].playlist == landscape_playlist
    assert landscape_kwargs["channels"].command == state_dir / "landscape_cmd.txt"
    assert landscape_kwargs["channels"].paused == state_dir / "landscape_paused.txt"
    assert landscape_kwargs["channels"].status == state_dir / "landscape_status.txt"

    assert portrait_kwargs["log_file"] == state_dir / "portrait_satellite.log"
    assert landscape_kwargs["log_file"] == state_dir / "landscape_satellite.log"

    for kwargs, rect in ((portrait_kwargs, portrait_rect),
                         (landscape_kwargs, landscape_rect)):
        placed = kwargs["placement"]
        assert (placed.x, placed.y, placed.width, placed.height) == (
            rect.x, rect.y, rect.width, rect.height)

    parser = configparser.ConfigParser()
    parser.optionxform = str
    parser.read(result_file, encoding="utf-8")
    assert parser.get("result", "portrait_pid") == "202"
    assert parser.get("result", "landscape_pid") == "303"
    assert set(parser["result"].keys()) == {"portrait_pid", "landscape_pid"}


def _a_satellite_channels(**overrides) -> SatelliteChannels:
    return SatelliteChannels(
        playlist=Path("state/portrait_playlist.tsv"),
        command=Path("state/portrait_cmd.txt"),
        paused=Path("state/portrait_paused.txt"),
        status=Path("state/portrait_status.txt"),
        play_points=Path("state/portrait_play_points.json"),
        **overrides)


def _a_satellite_argv(*, title="Portrait AI Funestra", **channels) -> list[str]:
    return launch_command(
        "python.exe", _a_satellite_channels(**channels), module="satellite",
        placement=WindowPlacement(x=0, y=0, width=1, height=1, title=title))


def _launch(funestra, state_dir, rect) -> SatelliteLaunch:
    satellite = funestra.label
    return SatelliteLaunch(
        funestra=funestra,
        channels=SatelliteChannels(
            playlist=state_dir / f"{satellite}_playlist.tsv",
            command=state_dir / f"{satellite}_cmd.txt",
            paused=state_dir / f"{satellite}_paused.txt",
            status=state_dir / f"{satellite}_status.txt",
            play_points=Path(f"state/{satellite}_play_points.json")),
        log_file=state_dir / f"{satellite}_satellite.log",
        rect=rect,
    )


def test_a_satellites_launch_command_forwards_the_file_quartet_and_geometry():
    cmd = launch_command(
        "python.exe", SatelliteChannels(
            playlist=Path("state/portrait_playlist.tsv"),
            command=Path("state/portrait_cmd.txt"),
            paused=Path("state/portrait_paused.txt"),
            status=Path("state/portrait_status.txt"),
            notice=Path("state/portrait_notice.txt"),
            play_points=Path("state/portrait_play_points.json")), module="satellite",
        placement=WindowPlacement(x=2560, y=0, width=1440, height=2500,
                                  title="Portrait AI Funestra"),
    )
    assert cmd[:3] == ["python.exe", "-m", "satellite"]

    def _val(flag):
        return cmd[cmd.index(flag) + 1]

    assert _val("--title") == "Portrait AI Funestra"
    assert Path(_val(channel_flag("playlist"))) == Path("state/portrait_playlist.tsv")
    assert Path(_val(channel_flag("command"))) == Path("state/portrait_cmd.txt")
    assert Path(_val(channel_flag("paused"))) == Path("state/portrait_paused.txt")
    assert Path(_val(channel_flag("status"))) == Path("state/portrait_status.txt")
    assert Path(_val(channel_flag("notice"))) == Path("state/portrait_notice.txt")
    assert Path(_val(channel_flag("play_points"))) == Path("state/portrait_play_points.json")
    assert (_val("--x"), _val("--y"), _val("--width"), _val("--height")) == ("2560", "0", "1440", "2500")


def test_a_satellites_launch_command_forwards_the_distinct_title():
    cmd = _a_satellite_argv(title="Landscape AI Funestra")

    assert cmd[cmd.index("--title") + 1] == "Landscape AI Funestra"


def test_a_satellites_volume_control_is_not_killed_by_a_no_audio_flag():
    cmd = _a_satellite_argv()

    assert "--no-audio" not in cmd


def test_a_satellites_launch_command_passes_no_config_flag():
    cmd = _a_satellite_argv()

    assert "--config" not in cmd


def test_launching_a_satellite_starts_it_and_says_which_process_it_is(tmp_path: Path, tied_to_fun_time):
    class FakeProc:
        def __init__(self, pid: int):
            self.pid = pid

    with patch("fun_time.windows_bridge_startup.subprocess.Popen", return_value=FakeProc(51)) as popen, patch(
        "fun_time.windows_bridge_startup.hidden_subprocess_kwargs", return_value={"creationflags": 1}
    ):
        pid = launch_satellite(
            ChildProgram("python.exe", "satellite"),
            channels=_a_satellite_channels(),
            placement=WindowPlacement(x=2560, y=0, width=1440, height=2500,
                                      title="Portrait AI Funestra"),
            role="Portrait",
            log_file=tmp_path / "portrait_satellite.log",
        )

    assert pid == 51
    assert [part.pid for part in tied_to_fun_time] == [51]
    assert popen.call_args.kwargs["creationflags"] == 1
    assert popen.call_args.args[0][:3] == ["python.exe", "-m", "satellite"]
    argv = popen.call_args.args[0]
    assert argv[argv.index("--title") + 1] == "Portrait AI Funestra"


def test_launch_satellite_sends_child_output_to_its_own_log(tmp_path: Path):
    class FakeProc:
        pid = 51

    log_file = tmp_path / "portrait_satellite.log"
    with patch("fun_time.windows_bridge_startup.subprocess.Popen", return_value=FakeProc()) as popen, patch(
        "fun_time.windows_bridge_startup.hidden_subprocess_kwargs", return_value={}
    ):
        launch_satellite(
            ChildProgram("pythonw.exe", "satellite"),
            channels=_a_satellite_channels(),
            placement=WindowPlacement(title="Portrait AI Funestra"),
            role="Portrait",
            log_file=log_file,
        )

    stream = popen.call_args.kwargs["stdout"]
    assert popen.call_args.kwargs["stderr"] is stream
    assert Path(stream.name) == log_file
    assert stream.closed
    assert "-m satellite" in log_file.read_text(encoding="utf-8")


def test_a_satellites_launch_command_forwards_the_hud_files():
    cmd = _a_satellite_argv(hud=Path("state/portrait_hud.json"),
                            dashboard_cmd=Path("state/dashboard_cmd.txt"))

    assert Path(cmd[cmd.index(channel_flag("hud")) + 1]) == Path("state/portrait_hud.json")
    assert Path(cmd[cmd.index(channel_flag("dashboard_cmd")) + 1]) == Path("state/dashboard_cmd.txt")


def test_a_satellites_launch_command_omits_an_absent_hud():
    cmd = _a_satellite_argv(hud=None, dashboard_cmd=None)

    assert channel_flag("hud") not in cmd
    assert channel_flag("dashboard_cmd") not in cmd


class TestNoChildIsLaunchedAsAnAnonymousPythonw:
    @staticmethod
    def _an_interpreter_real_enough_to_carry_a_name(tmp_path: Path) -> Path:
        exe = tmp_path / ".venv" / "Scripts" / "pythonw.exe"
        exe.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(sys.executable, exe)
        return exe

    @staticmethod
    def _launched_exe(popen) -> str:
        return Path(popen.call_args[0][0][0]).name

    def test_the_audio_companion(self, tmp_path: Path):
        class FakeProc:
            pid = 7

        with patch("fun_time.windows_bridge_startup.subprocess.Popen", return_value=FakeProc()) as popen, patch(
            "fun_time.windows_bridge_startup.hidden_subprocess_kwargs", return_value={}
        ):
            launch_ui_companions(
                _a_companions_manifest(tmp_path, dashboard_enabled=False,
                                       python_exe=self._an_interpreter_real_enough_to_carry_a_name(tmp_path)),
                plan=_A_UI_PLAN,
                manifest_path=tmp_path / "manifest.ini",
                dashboard_log_file=None,
                result_file=tmp_path / "result.ini",
            )

        assert self._launched_exe(popen) == "FunTime-AudioCompanion.exe"

    def test_the_dashboard(self, tmp_path: Path):
        class FakeProc:
            pid = 8

        with patch("fun_time.windows_bridge_startup.subprocess.Popen", return_value=FakeProc()) as popen, patch(
            "fun_time.windows_bridge_startup.hidden_subprocess_kwargs", return_value={}
        ):
            launch_ui_companions(
                _a_companions_manifest(tmp_path, dashboard_enabled=True,
                                       python_exe=self._an_interpreter_real_enough_to_carry_a_name(tmp_path)),
                plan=_A_UI_PLAN,
                manifest_path=tmp_path / "manifest.ini",
                dashboard_log_file=None,
                result_file=tmp_path / "result.ini",
            )

        assert Path(popen.call_args_list[0][0][0][0]).name == "FunTime-Dashboard.exe"

    def test_each_satellite_under_the_satellite_it_plays(self, tmp_path: Path):
        class FakeProc:
            pid = 9

        for role, title in (("Portrait", "Portrait AI Funestra"), ("Landscape", "Landscape AI Funestra")):
            with patch("fun_time.windows_bridge_startup.subprocess.Popen", return_value=FakeProc()) as popen, patch(
                "fun_time.windows_bridge_startup.hidden_subprocess_kwargs", return_value={}
            ):
                launch_satellite(
                    ChildProgram(self._an_interpreter_real_enough_to_carry_a_name(tmp_path), "satellite"),
                    channels=_a_satellite_channels(),
                    placement=WindowPlacement(title=title),
                    role=role,
                    log_file=tmp_path / f"{role}.log",
                )

            assert self._launched_exe(popen) == f"FunTime-{role}.exe"

    def test_the_main_funestra(self, tmp_path: Path):
        class FakeProc:
            pid = 10

        with patch("fun_time.windows_bridge_startup.subprocess.Popen", return_value=FakeProc()) as popen, patch(
            "fun_time.windows_bridge_startup.hidden_subprocess_kwargs", return_value={}
        ):
            launch_main_funestra(**_a_main_funestra_launch(
                tmp_path,
                python_exe=self._an_interpreter_real_enough_to_carry_a_name(tmp_path),
                main_funestra_module="main_funestra",
                config_path=tmp_path / "genau.json",
                playlist_file="playlist.tsv",
                command_file="cmd.txt",
                paused_file="paused.txt",
                status_file="status.txt",
                console_file="console.json",
                dashboard_cmd_file="dash.txt",
                log_file=tmp_path / "main_funestra.log",
                state_dir=tmp_path,
                main_funestra_x=0,
                main_funestra_y=0,
                main_funestra_width=1,
                main_funestra_height=1,
            ))
        assert self._launched_exe(popen) == "FunTime-MainFunestra.exe"

    def test_the_hosted_origenerator(self, tmp_path: Path):
        class FakeProc:
            pid = 11

        plan = WindowLayoutPlan(
            portrait=WindowRect(x=2560, y=0, width=1440, height=1870),
            landscape=WindowRect(x=853, y=0, width=1707, height=1440),
            dashboard=WindowRect(x=0, y=0, width=853, height=206),
            random_faves_browser=WindowRect(x=0, y=206, width=853, height=1234),
        )
        with patch("fun_time.windows_bridge_startup.subprocess.Popen", return_value=FakeProc()) as popen, patch(
            "fun_time.windows_bridge_startup.hidden_subprocess_kwargs", return_value={}
        ):
            launch_origenerator(
                python_exe=self._an_interpreter_real_enough_to_carry_a_name(tmp_path),
                origenerator_dir=tmp_path / "origenerator",
                session=OrigeneratorSession(
                    layout_plan=plan,
                    command_file="state/origenerator_cmd.txt",
                    paused_file="state/origenerator_paused.txt",
                    status_file="state/origenerator_status.txt",
                    dashboard_cmd_file="state/dashboard_cmd.txt",
                    funestras=_handed_funestras()),
            )

        assert self._launched_exe(popen) == "FunTime-Origenerator.exe"

    def test_the_satellite_reap_can_still_find_a_funestra_under_its_new_name(self):
        assert 41 in _reaped_from_the_machine()


def _handed_funestras() -> dict[str, HandedFunestra]:
    return {
        satellite: HandedFunestra(
            playlist_file=f"state/{satellite}_playlist.tsv",
            cmd_file=f"state/{satellite}_cmd.txt",
            status_file=f"state/{satellite}_status.txt",
            hud_file=f"state/origenerator_{satellite}_hud.json",
            notice_file=f"state/origenerator_{satellite}_notice.txt",
        )
        for satellite in ("portrait", "landscape")
    }


def test_launch_origenerator_speaks_the_fun_time_contract(tmp_path: Path, tied_to_fun_time):
    class FakeProc:
        pid = 77

    plan = WindowLayoutPlan(
        portrait=WindowRect(x=2560, y=0, width=1440, height=1870),
        landscape=WindowRect(x=853, y=0, width=1707, height=1440),
        dashboard=WindowRect(x=0, y=0, width=853, height=206),
        random_faves_browser=WindowRect(x=0, y=206, width=853, height=1234),
    )
    with patch("fun_time.windows_bridge_startup.subprocess.Popen",
               return_value=FakeProc()) as popen, patch(
        "fun_time.windows_bridge_startup.hidden_subprocess_kwargs",
        return_value={"creationflags": 1},
    ):
        pid = launch_origenerator(
            python_exe="C:/py/python.exe",
            origenerator_dir=tmp_path / "origenerator",
            session=OrigeneratorSession(
                layout_plan=plan,
                command_file="state/origenerator_cmd.txt",
                paused_file="state/origenerator_paused.txt",
                status_file="state/origenerator_status.txt",
                dashboard_cmd_file="state/dashboard_cmd.txt",
                funestras=_handed_funestras()),
        )

    assert pid == 77
    assert [part.pid for part in tied_to_fun_time] == [77]
    command = popen.call_args.args[0]
    assert command[:3] == ["C:/py/python.exe", "-m", "origenerator"]
    assert "--fun-time" in command
    for flag, value in (
        ("--x", "0"), ("--y", "206"), ("--width", "853"), ("--height", "1234"),
        ("--portrait-playlist", "state/portrait_playlist.tsv"),
        ("--portrait-cmd-file", "state/portrait_cmd.txt"),
        ("--portrait-status-file", "state/portrait_status.txt"),
        ("--portrait-hud-file", "state/origenerator_portrait_hud.json"),
        ("--landscape-playlist", "state/landscape_playlist.tsv"),
        ("--landscape-hud-file", "state/origenerator_landscape_hud.json"),
        ("--portrait-message-file", "state/origenerator_portrait_notice.txt"),
        ("--landscape-message-file", "state/origenerator_landscape_notice.txt"),
        ("--command-file", "state/origenerator_cmd.txt"),
        ("--paused-file", "state/origenerator_paused.txt"),
        ("--status-file", "state/origenerator_status.txt"),
        ("--dashboard-cmd-file", "state/dashboard_cmd.txt"),
        ("--taskbar-identity", APP_USER_MODEL_ID),
    ):
        assert flag in command, flag
        assert command[command.index(flag) + 1] == value, flag
    assert popen.call_args.kwargs["cwd"] == str(tmp_path / "origenerator")
    assert "env" not in popen.call_args.kwargs


def test_the_hosted_app_is_told_where_a_show_without_a_funestra_goes():
    plan = WindowLayoutPlan(
        portrait=WindowRect(x=2560, y=0, width=1440, height=1870),
        landscape=WindowRect(x=853, y=0, width=1707, height=1440),
        dashboard=WindowRect(x=0, y=0, width=853, height=206),
        random_faves_browser=WindowRect(x=0, y=206, width=853, height=1234),
    )

    args = origenerator_session_args(OrigeneratorSession(
        layout_plan=plan,
        command_file="state/origenerator_cmd.txt",
        paused_file="state/origenerator_paused.txt",
        status_file="state/origenerator_status.txt",
        dashboard_cmd_file="state/dashboard_cmd.txt",
        funestras={}))

    for flag, value in (
        ("--portrait-x", "2560"), ("--portrait-y", "0"),
        ("--portrait-width", "1440"), ("--portrait-height", "1870"),
        ("--landscape-x", "853"), ("--landscape-y", "0"),
        ("--landscape-width", "1707"), ("--landscape-height", "1440"),
    ):
        assert args[args.index(flag) + 1] == value, flag


def test_hosting_a_worktree_runs_it_as_a_branch_session(tmp_path: Path):
    class FakeProc:
        pid = 78

    plan = WindowLayoutPlan(
        portrait=WindowRect(x=0, y=0, width=10, height=20),
        landscape=WindowRect(x=0, y=0, width=20, height=10),
        dashboard=WindowRect(x=0, y=0, width=10, height=10),
        random_faves_browser=WindowRect(x=0, y=0, width=10, height=10),
    )
    worktree = tmp_path / "origenerator" / ".claude" / "worktrees" / "my-branch"
    with patch("fun_time.windows_bridge_startup.subprocess.Popen",
               return_value=FakeProc()) as popen, patch(
        "fun_time.windows_bridge_startup.hidden_subprocess_kwargs", return_value={},
    ):
        launch_origenerator(
            python_exe="C:/py/python.exe",
            origenerator_dir=worktree,
            session=OrigeneratorSession(
                layout_plan=plan,
                command_file="c.txt", paused_file="p.txt",
                status_file="s.txt", dashboard_cmd_file="d.txt",
                funestras=_handed_funestras()),
        )

    env = popen.call_args.kwargs["env"]
    assert env["ORIGENERATOR_BRANCH_SESSION"] == "1"


def test_a_hosted_checkout_is_run_from_its_own_install(tmp_path: Path):
    checkout = tmp_path / "origenerator"

    assert origenerator_interpreter(checkout) == checkout / ".venv" / "Scripts" / "python.exe"


def test_a_hosted_worktree_is_run_from_the_primary_checkouts_install(tmp_path: Path):
    primary = tmp_path / "origenerator"
    worktree = primary / ".claude" / "worktrees" / "my-branch"
    for command in (["init", str(primary)],
                    ["-C", str(primary), "-c", "user.name=Example", "-c", "user.email=example@example.com",
                     "commit", "--allow-empty", "-m", "Example"],
                    ["-C", str(primary), "worktree", "add", str(worktree)]):
        subprocess.run(["git", *command], check=True, capture_output=True)

    assert origenerator_interpreter(worktree).resolve() == (primary / ".venv" / "Scripts" / "python.exe").resolve()


class TestLaunchingTheAudioCompanionOnItsOwn:
    def _launch(self, tmp_path: Path, *, audio_device=None, sibling_checkouts=""):
        manifest = _a_session_manifest(
            tmp_path,
            executables={"python_exe": "C:/example/python.exe"},
            modules={"audio_module": "fun_time.audio_companion_app"},
            runtime={"config_path": "C:/example/fun_time_config.json",
                         "sibling_checkouts": sibling_checkouts},
            media={"genau_audio": "C:/example/audio"})
        with patch(
            "fun_time.windows_bridge_startup.subprocess.Popen", return_value=_FakeProc(33),
        ) as popen, patch(
            "fun_time.windows_bridge_startup.hidden_subprocess_kwargs", return_value={"creationflags": 1}
        ):
            proc = launch_audio_companion(manifest, audio_device=audio_device)
        return proc, popen.call_args.args[0], popen.call_args.kwargs

    def test_the_command_is_the_one_the_desktop_session_uses(self, tmp_path: Path):
        proc, argv, kwargs = self._launch(tmp_path)

        assert proc.pid == 33
        assert argv[1:] == [
            "-m", "fun_time.audio_companion_app",
            "--config", "C:/example/fun_time_config.json",
            "--audio-folder", "C:/example/audio",
        ]
        assert kwargs == {"creationflags": 1, **no_child_log()}

    def test_a_named_output_rides_as_the_audio_device(self, tmp_path: Path):
        _proc, argv, _kwargs = self._launch(tmp_path, audio_device="Pimax")

        assert argv[-2:] == ["--audio-device", "Pimax"]

    def test_no_named_output_leaves_the_command_alone(self, tmp_path: Path):
        _proc, argv, _kwargs = self._launch(tmp_path, audio_device=None)

        assert "--audio-device" not in argv

    def test_it_runs_the_same_checkouts_as_the_funestras_beside_it(self, tmp_path: Path):
        checkout = tmp_path / "funestra"
        checkout.mkdir()

        _proc, _argv, kwargs = self._launch(tmp_path, sibling_checkouts=str(checkout))

        assert kwargs["env"]["PYTHONPATH"].split(os.pathsep)[0] == str(checkout)


def test_only_the_portrait_funestra_is_launched_to_tile(tmp_path):
    state_dir = tmp_path / "state"
    with patch("fun_time.windows_bridge_startup.launch_satellite",
               side_effect=[202, 303]) as launch:
        launch_core_apps(
            _a_session_manifest(tmp_path),
            _launch(FunTimeFunestra.PORTRAIT, state_dir,
                    WindowRect(x=2560, y=0, width=1440, height=2500)),
            _launch(FunTimeFunestra.LANDSCAPE, state_dir,
                    WindowRect(x=1664, y=0, width=896, height=1392)),
            tmp_path / "core_apps.ini",
        )

    assert [call.kwargs["placement"].tiles for call in launch.call_args_list] == [True, False]


def test_each_satellite_is_told_the_vr_folders_whose_videos_it_never_zooms(tmp_path):
    state_dir = tmp_path / "state"
    rect = WindowRect(x=0, y=0, width=10, height=10)
    with patch("fun_time.windows_bridge_startup.launch_satellite",
               side_effect=[202, 303]) as launch:
        launch_core_apps(
            _a_session_manifest(tmp_path, media={"vr_library_dirs": "C:/example/vr|C:/example/more vr"}),
            _launch(FunTimeFunestra.PORTRAIT, state_dir, rect),
            _launch(FunTimeFunestra.LANDSCAPE, state_dir, rect),
            tmp_path / "core_apps.ini",
        )

    assert [call.kwargs["asked"] for call in launch.call_args_list] == [
        Asked(hidden=True, vr_folders=(Path("C:/example/vr"), Path("C:/example/more vr")))] * 2


def test_a_satellite_launched_to_tile_is_told_so_on_its_command_line():
    placement = WindowPlacement(x=0, y=0, width=1, height=1, title="Portrait AI Funestra")

    tiling = launch_command(
        "python.exe", _a_satellite_channels(), module="satellite",
        placement=replace(placement, tiles=True))
    plain = launch_command(
        "python.exe", _a_satellite_channels(), module="satellite", placement=placement)

    assert ("--tile" in tiling, "--tile" in plain) == (True, False)


def _steps_timed_in(caplog) -> list[str]:
    return [record.args[0] for record in caplog.records
            if record.msg == STEP_LINE]


def test_a_slow_start_says_how_long_each_companion_took_to_launch(tmp_path: Path, caplog):
    with caplog.at_level("INFO", logger="fun_time.windows_bridge_startup"), patch(
        "fun_time.windows_bridge_startup.subprocess.Popen",
        side_effect=[_FakeProc(11), _FakeProc(33)],
    ), patch("fun_time.windows_bridge_startup.hidden_subprocess_kwargs", return_value={}):
        _call_launch_ui_companions(tmp_path, tmp_path / "ui_companions.ini", dashboard_enabled=True)

    assert _steps_timed_in(caplog) == ["launching the dashboard", "launching the sound companion"]


def test_a_slow_start_says_how_long_each_satellite_took_to_launch(tmp_path: Path, caplog):
    state_dir = tmp_path / "state"
    rect = WindowRect(x=0, y=0, width=10, height=10)

    with caplog.at_level("INFO", logger="fun_time.windows_bridge_startup"), patch(
        "fun_time.windows_bridge_startup.launch_satellite", side_effect=[202, 303],
    ):
        launch_core_apps(
            _a_session_manifest(tmp_path, executables={"python_exe": "fun_time_python.exe"},
                                modules={"satellite_module": "satellite"}),
            _launch(FunTimeFunestra.PORTRAIT, state_dir, rect),
            _launch(FunTimeFunestra.LANDSCAPE, state_dir, rect),
            tmp_path / "core_apps.ini",
        )

    assert _steps_timed_in(caplog) == [
        "launching the Portrait satellite", "launching the Landscape satellite"]


def test_the_main_funestra_opens_where_nobody_sees_it_until_its_video_is_up(tmp_path: Path):
    command = _launched_main_funestra(tmp_path)

    assert main_funestra_parser({}).parse_args(command[command.index("-m") + 2:]).hidden is True


def test_a_satellite_opens_where_nobody_sees_it_until_it_draws(tmp_path: Path):
    class FakeProc:
        pid = 51

    with patch("fun_time.windows_bridge_startup.subprocess.Popen", return_value=FakeProc()) as popen, patch(
        "fun_time.windows_bridge_startup.hidden_subprocess_kwargs", return_value={}
    ):
        launch_satellite(
            ChildProgram("python.exe", "satellite"),
            channels=_a_satellite_channels(),
            placement=WindowPlacement(title="Portrait AI Funestra"),
            role="Portrait",
            log_file=tmp_path / "portrait_satellite.log",
        )

    assert "--hidden" in popen.call_args.args[0]


def test_the_main_funestra_ends_with_fun_time(tmp_path: Path, tied_to_fun_time):
    class FakeProc:
        pid = 7

    with patch("fun_time.windows_bridge_startup.subprocess.Popen", return_value=FakeProc()), patch(
        "fun_time.windows_bridge_startup.hidden_subprocess_kwargs", return_value={}
    ):
        launch_main_funestra(**_a_main_funestra_launch(tmp_path))

    assert [part.pid for part in tied_to_fun_time] == [7]


def test_the_dashboard_and_the_audio_companion_end_with_fun_time(tmp_path: Path, tied_to_fun_time):
    class FakeProc:
        pid = 8

    with patch("fun_time.windows_bridge_startup.subprocess.Popen", return_value=FakeProc()), patch(
        "fun_time.windows_bridge_startup.hidden_subprocess_kwargs", return_value={}
    ):
        launch_ui_companions(
            _a_companions_manifest(tmp_path, dashboard_enabled=True),
            plan=_A_UI_PLAN,
            manifest_path=tmp_path / "manifest.ini",
            dashboard_log_file=None,
            result_file=tmp_path / "result.ini",
        )

    assert len(tied_to_fun_time) == 2
