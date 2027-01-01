from __future__ import annotations

import configparser
import logging
import os
import re
import subprocess
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from typing import Protocol

from app_support import broker_state
from app_support.processes import kill_process_tree
from app_support.siblings import primary_checkout_of
from app_support.startup_steps import timed_step
from app_support.subprocess_utils import hidden_subprocess_kwargs
from app_support.win32 import process_started
from funestra import broker
from funestra.file_channel import append_command
from funestra.funestra_verbs import show
from funestra.his_command import tell_funscripts_on, tell_the_max_intensity
from funestra.inclusion_pair import BOTH, Included
from funestra.osr2_hold_asked import ask_as_the_app_starts
from funestra.program.launch import Asked, launch_command
from funestra.program.placement import WindowPlacement
from funestra.robot_hand import FULL_INTENSITY

from fun_time.vr_videos import shape_words
from main_funestra.contract import MainChannels
from main_funestra.genau_verbs import geometry_words
from satellite.contract import SatelliteChannels

from . import preview_marker
from .audio_volume import publish_audio_level
from .broker_control import write_broker_command
from .checkout_overrides import is_a_worktree, sibling_checkouts_kwargs
from .child_launch import no_child_log, open_child_log
from .ending_with_fun_time import tie_to_fun_time
from .fun_time_funestras import FunTimeFunestra
from .funestra_settings import reports_published_in
from .funestra_status import read_main_funestra_status
from .gallery import the_librarys_origenerator
from .good_copies import start_on_whole_files, what_a_crash_must_not_cost
from .hosted_contract import the_args_it_declares
from .kinos_library import kinos_library_args
from .live_priority import AHEAD_OF_BACKGROUND_WORK
from .main_list import MainList
from .manifest import CommandFiles, LaunchManifest
from .modes import source_roots
from .process_identity import NAMER
from .process_sweep import processes_matching
from .project_paths import PROJECT_ICON
from .runtime_flow import write_flag_file
from .satellite_launch import SatelliteLaunch, for_funestra
from .session_resume import (
    drop_what_the_last_session_drew,
    empty_the_satellites_lists,
    open_the_main_list,
    resume_main_snippet,
    resume_shared_state,
    resume_what_lives_in_a_funestra,
)
from .shared_state import BridgeState, shared_state_path
from .win32_process import unix_seconds
from .window_layout import WindowLayoutPlan, WindowRect

logger = logging.getLogger(__name__)


SATELLITE_PORTRAIT_TITLE = "Portrait AI Funestra"
SATELLITE_LANDSCAPE_TITLE = "Landscape AI Funestra"

def the_sessions_taskbar_identity() -> str:
    return preview_marker.session_identity(preview_marker.shown_as())


def the_taskbar_identity_a_child_must_be_told() -> tuple[str, str]:
    return ("--taskbar-identity", the_sessions_taskbar_identity())


def _the_session_icon() -> str:
    return str(preview_marker.icon_file(PROJECT_ICON, preview_marker.shown_as()))


def _write_result_file(result_file: str | Path, values: dict[str, int | str]) -> None:
    parser = configparser.ConfigParser()
    parser.optionxform = str
    parser["result"] = {key: str(value) for key, value in values.items()}
    result_path = Path(result_file)
    result_path.parent.mkdir(parents=True, exist_ok=True)
    with result_path.open("w", encoding="utf-8") as fp:
        parser.write(fp)


def _the_broker_and_the_tray_that_would_start_it_again(contract: broker.BrokerContract) -> list:
    return processes_matching(contract.image_pattern, contract.command_line_pattern)


def _the_script_that_launches_them(contract: broker.BrokerContract) -> list:
    return processes_matching(r"^wscript\.exe$", contract.launcher_pattern)


def stop_broker_processes(broker_tray_launcher: Path | str | None) -> None:
    contract = broker.read_contract(broker_tray_launcher)
    if contract is None:
        return
    for found in (*_the_broker_and_the_tray_that_would_start_it_again(contract),
                  *_the_script_that_launches_them(contract)):
        kill_process_tree(found.pid)


def reap_orphaned_satellites(
    satellite_module: str, status_files: Sequence[str | Path],
) -> None:
    if not status_files:
        return
    this_sessions_own_files = [str(path) for path in status_files]
    for found in processes_matching(NAMER.process_name_pattern,
                                    rf"-m\s+{re.escape(satellite_module)}(\s|$)"):
        if _runs_on_one_of(this_sessions_own_files, found.command_line):
            kill_process_tree(found.pid)


def _runs_on_one_of(files: Sequence[str], command_line: str) -> bool:
    return any(path in command_line for path in files)


def broker_source_mtime(broker_tray_launcher: Path | None) -> float | None:
    contract = broker.read_contract(broker_tray_launcher)
    if contract is None:
        return None
    package = broker_tray_launcher.parent / contract.package_dir
    try:
        return max((source.stat().st_mtime
                    for source in _the_code_a_running_broker_loaded(package)), default=None)
    except OSError:
        return None


def _the_code_a_running_broker_loaded(package: Path) -> Iterator[Path]:
    return package.rglob("*.py")


def broker_process_started_at(broker_tray_launcher: Path | str | None) -> float | None:
    contract = broker.read_contract(broker_tray_launcher)
    if contract is None:
        return None
    started = [created for found in processes_matching(
                   contract.image_pattern, contract.broker_command_line_pattern)
               if (created := process_started(found.pid)) is not None]
    if not started:
        return None
    the_likeliest_to_run_old_code = min(started)
    return unix_seconds(the_likeliest_to_run_old_code)


def _restarted_a_broker_that_predates_its_newest_verbs(broker_tray_launcher: Path | None) -> bool:
    older_by_s = _seconds_the_broker_is_older_than_its_code(broker_tray_launcher)
    if older_by_s is None or older_by_s <= 0:
        return False
    logger.info(
        "Broker started %.0fs before its own code was last written; restarting it",
        older_by_s,
    )
    _replace_a_broker_deaf_to_newer_verbs(broker_tray_launcher)
    return True


def ensure_broker(
    broker_state_dir: str | Path | None,
    broker_tray_launcher: Path | None = None,
) -> None:
    if _restarted_a_broker_that_predates_its_newest_verbs(broker_tray_launcher):
        return
    if broker_state_dir is not None and broker_state.running(Path(broker_state_dir)):
        return
    _start_beside_one_that_may_only_look_gone(broker_tray_launcher)


def _seconds_the_broker_is_older_than_its_code(broker_tray_launcher: Path | None) -> float | None:
    code_written_at = broker_source_mtime(broker_tray_launcher)
    if code_written_at is None:
        return None
    started_at_found_by_sweeping_every_process = broker_process_started_at(broker_tray_launcher)
    if started_at_found_by_sweeping_every_process is None:
        return None
    return code_written_at - started_at_found_by_sweeping_every_process


def _replace_a_broker_deaf_to_newer_verbs(broker_tray_launcher: Path | None) -> None:
    stop_broker_processes(broker_tray_launcher)
    broker.start(broker_tray_launcher)


def _start_beside_one_that_may_only_look_gone(broker_tray_launcher: Path | None) -> None:
    broker.start(broker_tray_launcher)


def seed_startup_states(manifest: LaunchManifest, carried: BridgeState) -> None:
    commands = manifest.commands
    genau_cmd_file = Path(commands.genau_cmd_file)
    main_funestra_cmd_file = Path(commands.main_funestra_cmd_file)
    _wipe_genaus_queue_down_to_a_lone_pause(genau_cmd_file)
    append_command(main_funestra_cmd_file, show(carried.main_mode))
    for path in (commands.genau_paused_file, commands.audio_paused_file,
                 commands.main_funestra_paused_file):
        write_flag_file(path, True)
    publish_audio_level(
        main_funestra_cmd_file=main_funestra_cmd_file,
        genau_cmd_file=genau_cmd_file,
        audio_volume_file=Path(commands.audio_volume_file),
        volume=carried.volume,
        muted=carried.muted,
    )
    if not carried.funscripts_on:
        tell_funscripts_on(
            (main_funestra_cmd_file,
             *(manifest.satellite(funestra).cmd_file for funestra in FunTimeFunestra.SATELLITES)),
            on=False)
    if carried.max_intensity < FULL_INTENSITY:
        tell_the_max_intensity(
            (genau_cmd_file, main_funestra_cmd_file,
             *(manifest.satellite(funestra).cmd_file for funestra in FunTimeFunestra.SATELLITES)),
            carried.max_intensity)


def _wipe_genaus_queue_down_to_a_lone_pause(genau_cmd_file: Path) -> None:
    genau_cmd_file.parent.mkdir(parents=True, exist_ok=True)
    genau_cmd_file.write_text("PAUSE\n", encoding="utf-8")


def start_the_satellites_playing_whatever_a_pause_left_behind(
    portrait_paused_file: str | Path,
    landscape_paused_file: str | Path,
) -> None:
    for path in (Path(portrait_paused_file), Path(landscape_paused_file)):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("0", encoding="utf-8")


def the_broker_launcher(commands: CommandFiles) -> Path | None:
    raw = commands.broker_tray_launcher.strip()
    return Path(raw) if raw else None


def start_core_session(
    m: LaunchManifest,
    *,
    portrait: SatelliteLaunch,
    landscape: SatelliteLaunch,
    state_dir: str | Path,
    result_file: str | Path,
) -> str:
    portrait = for_funestra(portrait, FunTimeFunestra.PORTRAIT)
    landscape = for_funestra(landscape, FunTimeFunestra.LANDSCAPE)
    carried = carry_the_last_session_in(m, (portrait, landscape), state_dir=Path(state_dir))
    launch_core_apps(m, portrait, landscape, result_file)
    return carried.main_mode


class PlaysFrom(Protocol):
    funestra: FunTimeFunestra
    channels: SatelliteChannels


def carry_the_last_session_in(
    m: LaunchManifest, satellites: Sequence[PlaysFrom], *, state_dir: Path,
) -> BridgeState:
    commands = m.commands
    reap_orphaned_satellites(m.modules.satellite_module, [s.channels.status for s in satellites])
    leave_a_park_for_the_brokers_next_tick(commands)
    ensure_broker(commands.broker_state_dir or None, the_broker_launcher(commands))
    main_funestra_status = read_main_funestra_status(Path(commands.main_funestra_status_file))
    start_on_whole_files(what_a_crash_must_not_cost(state_dir))
    empty_the_satellites_lists([Path(s.channels.playlist) for s in satellites])
    carried = resume_shared_state(
        shared_state_path(state_dir), last_reported=reports_published_in(
            state_dir, main_status_file=Path(commands.main_funestra_status_file),
            satellite_status_files={s.funestra: Path(s.channels.status) for s in satellites}))
    drop_what_the_last_session_drew([Path(s.channels.status) for s in satellites])
    main_list = the_main_list(m, state_dir)
    carried = open_the_main_list(main_list, carried, state_file=shared_state_path(state_dir),
                                 on_screen=main_funestra_status.video)
    seed_startup_states(m, carried)
    start_the_satellites_playing_whatever_a_pause_left_behind(
        *(s.channels.paused for s in satellites))
    resume_main_snippet(Path(commands.main_funestra_cmd_file), carried, main_list.file)
    resume_what_lives_in_a_funestra(
        carried, main_funestra_cmd_file=Path(commands.main_funestra_cmd_file),
        satellite_cmd_files={s.funestra: Path(s.channels.command) for s in satellites},
        genau_cmd_file=Path(commands.genau_cmd_file),
    )
    return carried


def the_main_list(m: LaunchManifest, state_dir: Path) -> MainList:
    return MainList(sources=m.media.main_funestra_library_sources, state_dir=state_dir,
                    vr_dirs=m.media.vr_library_dirs, metadata_root=m.regen.metadata_folder,
                    origenerator=the_librarys_origenerator())


def leave_a_park_for_the_brokers_next_tick(commands: CommandFiles) -> None:
    ask_as_the_app_starts(partial(write_broker_command, commands.broker_cmd_file))


def _start_a_funestra(cmd: list[str], *, log_file: str | Path, sibling_checkouts: str | None) -> int:
    with open_child_log(log_file, cmd) as the_launchers_handle_closed_at_once:
        proc = subprocess.Popen(
            cmd, stdout=the_launchers_handle_closed_at_once, stderr=the_launchers_handle_closed_at_once,
            **sibling_checkouts_kwargs(sibling_checkouts), **hidden_subprocess_kwargs())
    return tie_to_fun_time(proc)


@dataclass(frozen=True)
class HandedFunestra:
    playlist_file: str | Path
    cmd_file: str | Path
    status_file: str | Path
    hud_file: str | Path
    notice_file: str | Path


@dataclass(frozen=True)
class OrigeneratorSession:
    layout_plan: WindowLayoutPlan
    command_file: str | Path
    paused_file: str | Path
    status_file: str | Path
    dashboard_cmd_file: str | Path
    funestras: Mapping[str, HandedFunestra]
    frames_file: str | Path | None = None
    input_file: str | Path | None = None
    loading_port: int | None = None
    genau_cmd_file: str | Path | None = None


@dataclass(frozen=True)
class ChildProgram:
    python_exe: str | Path
    module: str
    sibling_checkouts: str | None = None


def child_program(m: LaunchManifest, module: str) -> ChildProgram:
    return ChildProgram(m.executables.python_exe, module, m.runtime.sibling_checkouts)


@dataclass(frozen=True)
class GenauStart:
    start_flick: str = ""
    latest: bool = False
    favorites: bool = False
    enhanced: bool = False
    geometries: Included = BOTH
    shapes: Included = BOTH


def rect_args(prefix: str, rect) -> list[str]:
    return [word
            for field in ("x", "y", "width", "height")
            for word in (f"--{prefix}{field}", str(getattr(rect, field)))]


def _where_a_show_it_opens_without_a_funestra_goes(plan: WindowLayoutPlan) -> list[str]:
    return [*rect_args("portrait-", plan.portrait), *rect_args("landscape-", plan.landscape)]


def origenerator_session_args(session: OrigeneratorSession) -> list[str]:
    args = ["--fun-time", *rect_args("", session.layout_plan.core_place)]
    args.extend(_where_a_show_it_opens_without_a_funestra_goes(session.layout_plan))
    for satellite, funestra in session.funestras.items():
        args.extend([
            f"--{satellite}-playlist", str(funestra.playlist_file),
            f"--{satellite}-cmd-file", str(funestra.cmd_file),
            f"--{satellite}-status-file", str(funestra.status_file),
            f"--{satellite}-hud-file", str(funestra.hud_file),
            f"--{satellite}-message-file", str(funestra.notice_file),
        ])
    if session.frames_file is not None and session.input_file is not None:
        args.extend(["--frames-file", str(session.frames_file),
                     "--input-file", str(session.input_file)])
    if session.genau_cmd_file is not None:
        args.extend(["--genau-cmd-file", str(session.genau_cmd_file)])
    args.extend(the_taskbar_identity_a_child_must_be_told())
    args.extend([
        "--command-file", str(session.command_file),
        "--paused-file", str(session.paused_file),
        "--status-file", str(session.status_file),
        "--dashboard-cmd-file", str(session.dashboard_cmd_file),
    ])
    if session.loading_port is not None:
        args.extend(["--loading-port", str(session.loading_port)])
    return args


ORIGENERATOR_MODULE = "origenerator"


def origenerator_launch_command(
        *, python_exe: str | Path, origenerator_dir: str | Path,
        session: OrigeneratorSession) -> list[str]:
    return [NAMER.named_exe(python_exe, "Origenerator"), "-m", ORIGENERATOR_MODULE,
            *the_args_it_declares(origenerator_dir, origenerator_session_args(session))]


def origenerator_interpreter(origenerator_dir: str | Path) -> Path:
    checkout = Path(origenerator_dir)
    installed_in = primary_checkout_of(checkout) if is_a_worktree(checkout) else checkout
    return installed_in / ".venv" / "Scripts" / "python.exe"


def origenerator_launch_kwargs(
    *,
    origenerator_dir: str | Path,
    sibling_checkouts: str | None = None,
) -> dict:
    the_checkout_dash_m_finds_the_package_in = str(origenerator_dir)
    kwargs: dict = {"cwd": the_checkout_dash_m_finds_the_package_in,
                    **sibling_checkouts_kwargs(sibling_checkouts),
                    **hidden_subprocess_kwargs()}
    checkout = Path(origenerator_dir)
    if is_a_worktree(checkout):
        env = kwargs.get("env") or {**os.environ}
        kwargs["env"] = {**env, "ORIGENERATOR_BRANCH_SESSION": "1"}
    return kwargs


def launch_origenerator(
    *,
    python_exe: str | Path,
    origenerator_dir: str | Path,
    session: OrigeneratorSession,
    sibling_checkouts: str | None = None,
) -> int:
    cmd = origenerator_launch_command(
        python_exe=python_exe, origenerator_dir=origenerator_dir, session=session)
    kwargs = origenerator_launch_kwargs(
        origenerator_dir=origenerator_dir, sibling_checkouts=sibling_checkouts)
    return tie_to_fun_time(subprocess.Popen(cmd, **no_child_log(), **kwargs))


def launch_main_funestra(
    m: LaunchManifest,
    *,
    state_dir: str | Path,
    log_file: str | Path,
    rect: WindowRect,
    genau: GenauStart,
) -> int:
    commands = m.commands
    cmd = [
        NAMER.named_exe(m.executables.python_exe, "MainFunestra"),
        "-m",
        m.modules.main_funestra_module,
        "--config",
        str(m.runtime.config_path),
        *_the_main_funestras_channels(commands).to_argv(),
        "--state-dir",
        str(state_dir),
        "--x",
        str(rect.x),
        "--y",
        str(rect.y),
        "--width",
        str(rect.width),
        "--height",
        str(rect.height),
        "--icon",
        _the_session_icon(),
        "--hidden",
        *the_taskbar_identity_a_child_must_be_told(),
        "--genau-command-file",
        str(commands.genau_cmd_file),
        "--genau-paused-file",
        str(commands.genau_paused_file),
        "--genau-status-file",
        str(commands.genau_status_file),
    ]
    if m.media.genau_flat_flicks:
        cmd += ["--genau-folders", m.media.genau_flat_flicks]
    if m.media.genau_vr_flicks:
        cmd += ["--genau-vr-folders", m.media.genau_vr_flicks]
    plays_flat, plays_vr = genau.shapes
    if plays_flat != plays_vr:
        cmd += ["--genau-shapes", *shape_words(plays_vr=plays_vr, plays_flat=plays_flat)]
    if genau.start_flick:
        cmd += ["--genau-start-flick", genau.start_flick]
    if genau.latest:
        cmd.append("--genau-latest")
    if genau.favorites:
        cmd.append("--genau-favorites")
    if genau.enhanced:
        cmd.append("--genau-enhanced")
    if genau.geometries != BOTH:
        cmd += ["--genau-geometries", *geometry_words(genau.geometries)]
    cmd += ["--origenerator-command-file", str(commands.origenerator_cmd_file)]
    cmd += kinos_library_args(m)
    for folder in _the_vr_folders(m):
        cmd += ["--vr-folder", str(folder)]
    return _start_a_funestra(cmd, log_file=log_file,
                             sibling_checkouts=m.runtime.sibling_checkouts)


def _the_vr_folders(m: LaunchManifest) -> tuple[Path, ...]:
    return tuple(source_roots(m.media.vr_library_dirs))


def _the_main_funestras_channels(commands: CommandFiles) -> MainChannels:
    channels = MainChannels.from_manifest(commands)
    return replace(
        channels, notice=channels.notice if commands.main_funestra_notice_file else None,
        osr2_port=int(commands.osr2_slot_port) if commands.osr2_slot_port else None)


def launch_audio_companion(m: LaunchManifest, *, audio_device: str | None = None) -> subprocess.Popen:
    program = child_program(m, m.modules.audio_module)
    cmd = [
        NAMER.named_exe(str(program.python_exe), "AudioCompanion"),
        "-m",
        program.module,
        "--config",
        str(m.runtime.config_path),
        "--audio-folder",
        str(m.media.genau_audio),
    ]
    if audio_device:
        cmd.extend(["--audio-device", audio_device])
    proc = subprocess.Popen(cmd, **no_child_log(),
                            **sibling_checkouts_kwargs(program.sibling_checkouts),
                            **hidden_subprocess_kwargs(creationflags=AHEAD_OF_BACKGROUND_WORK))
    tie_to_fun_time(proc)
    return proc


def _launch_the_dashboard(
    m: LaunchManifest, plan: WindowLayoutPlan, manifest_path: str | Path,
    log_file: str | Path | None,
) -> int:
    cmd = [
        NAMER.named_exe(m.executables.python_exe, "Dashboard"),
        "-m",
        m.modules.dashboard_module,
        str(manifest_path),
        *rect_args("", plan.dashboard),
        *rect_args("core-place-", plan.core_place),
    ]
    kwargs = {**sibling_checkouts_kwargs(m.runtime.sibling_checkouts),
              **hidden_subprocess_kwargs(creationflags=AHEAD_OF_BACKGROUND_WORK)}
    if log_file is None:
        return tie_to_fun_time(subprocess.Popen(cmd, **no_child_log(), **kwargs))
    with open_child_log(log_file, cmd) as log:
        return tie_to_fun_time(subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, **kwargs))


def launch_ui_companions(
    m: LaunchManifest,
    *,
    plan: WindowLayoutPlan,
    manifest_path: str | Path,
    dashboard_log_file: str | Path | None,
    result_file: str | Path,
) -> None:
    dashboard_pid = 0
    if m.dashboard_enabled:
        with timed_step(logger, "launching the dashboard"):
            dashboard_pid = _launch_the_dashboard(m, plan, manifest_path, dashboard_log_file)
    with timed_step(logger, "launching the sound companion"):
        audio_proc = launch_audio_companion(m)
    _write_result_file(
        result_file,
        {
            "dashboard_pid": dashboard_pid,
            "audio_pid": audio_proc.pid,
        },
    )


def launch_core_apps(
    m: LaunchManifest,
    portrait: SatelliteLaunch,
    landscape: SatelliteLaunch,
    result_file: str | Path,
) -> None:
    portrait = for_funestra(portrait, FunTimeFunestra.PORTRAIT)
    landscape = for_funestra(landscape, FunTimeFunestra.LANDSCAPE)
    program = child_program(m, m.modules.satellite_module)

    def _launch(launch: SatelliteLaunch, title: str, role: str, *, tiles: bool) -> int:
        with timed_step(logger, f"launching the {role} satellite"):
            return launch_satellite(
                program,
                channels=replace(launch.channels, dashboard_cmd=m.commands.dashboard_cmd_file),
                placement=WindowPlacement(
                    x=launch.rect.x, y=launch.rect.y,
                    width=launch.rect.width, height=launch.rect.height,
                    title=title,
                    taskbar_identity=the_sessions_taskbar_identity(),
                    icon=Path(_the_session_icon()),
                    tiles=tiles),
                role=role,
                log_file=launch.log_file,
                asked=replace(UNTIL_FUN_TIME_SHOWS_IT, vr_folders=_the_vr_folders(m)),
            )

    portrait_pid = _launch(portrait, SATELLITE_PORTRAIT_TITLE, "Portrait", tiles=True)
    landscape_pid = _launch(landscape, SATELLITE_LANDSCAPE_TITLE, "Landscape", tiles=False)
    _write_result_file(
        result_file,
        {
            "portrait_pid": portrait_pid,
            "landscape_pid": landscape_pid,
        },
    )


UNTIL_FUN_TIME_SHOWS_IT = Asked(hidden=True)


def launch_satellite(
    program: ChildProgram,
    *,
    channels: SatelliteChannels,
    placement: WindowPlacement,
    role: str,
    log_file: str | Path,
    asked: Asked = UNTIL_FUN_TIME_SHOWS_IT,
) -> int:
    cmd = launch_command(NAMER.named_exe(program.python_exe, role), channels, placement,
                         asked, module=program.module)
    return _start_a_funestra(cmd, log_file=log_file, sibling_checkouts=program.sibling_checkouts)
