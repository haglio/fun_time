from __future__ import annotations

import argparse
import contextlib
import logging
import os
import subprocess
import threading
import time
from collections.abc import Iterator
from concurrent.futures import Future
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

from app_support.logging_utils import configure_logging, install_exception_logging
from app_support.startup_steps import timed_step
from app_support.subprocess_utils import hidden_subprocess_kwargs
from app_support.win32 import process_started
from funestra.file_channel import append_command
from funestra.genau_settings import GenauSettings

from fun_time.branch_session import describe_the_session_on_the_taskbar
from fun_time.bridge_records import BridgeConfig
from fun_time.checkout_overrides import apply_this_checkouts_overrides, sibling_checkouts_kwargs
from fun_time.child_launch import open_child_log
from fun_time.closing_on_an_error import WatchingLauncher
from fun_time.config import DEFAULT_CONFIG_PATH, load_config
from fun_time.ending_with_fun_time import tie_to_fun_time
from fun_time.error_window import show_fun_time_error
from fun_time.event_log import open_event_log
from fun_time.fun_time_funestras import FunTimeFunestra
from fun_time.fun_time_windows import ChildPids, FunTimeWindows
from fun_time.funestra_deaths import (
    origenerator_never_came_up_message,
    part_closed_message,
)
from fun_time.funestra_engine import engine_missing_abort
from fun_time.funestra_status import read_main_funestra_status
from fun_time.headset_power import put_the_headset_to_sleep
from fun_time.hosted_origenerator import (
    HostedApp,
    bring_up_the_hosted_app,
    what_it_answers_by_voice_in,
)
from fun_time.live_priority import put_this_session_ahead_of_background_work
from fun_time.main_list_commands import genau_flick_shapes
from fun_time.manifest import (
    LaunchManifest,
    build_windows_bridge_manifest,
    write_manifest_data,
)
from fun_time.modes import (
    VideoShapes,
)
from fun_time.monitor_needed import refused_over_a_missing_monitor
from fun_time.orchestrator import (
    end_unless_the_library_answers,
    ensure_runtime_files,
    no_origenerator_set_up,
    require_dir,
    require_the_library_folders,
    stamp_the_users_pin_outside_every_checkout,
    tell_the_hidden_launcher_startup_resolved,
    validate_programs,
)
from fun_time.origenerator_opening import OrigeneratorNeverCameUp
from fun_time.overlay_progress import (
    CANCEL_CLOSING_FUN_TIME_VR,
    CANCEL_FILENAME,
    CANCEL_OPENING_FUN_TIME_VR,
    CANCEL_WORD,
    PROGRESS_FILENAME,
    SHUTDOWN_PROGRESS_FILENAME,
    NullProgress,
    PhaseProgress,
    ProgressReporter,
    StartupCancelled,
    what_the_flag_asks,
)
from fun_time.project_paths import HOTKEY_SCRIPT_NAME, PROJECT_DIR
from fun_time.satellite_launch import satellite_feed
from fun_time.session_end import (
    A_PART,
    ASKED,
    SessionEnd,
    describe_session_end,
    wait_for_the_session_to_end,
)
from fun_time.session_ending import (
    SessionEnding,
    TheControls,
    closing_screen,
    end_the_session,
    esc_called_the_quit_off,
    turn_back,
)
from fun_time.session_environment import SessionEnvironment
from fun_time.session_handoff import (
    DESKTOP,
    VR,
    HandoffTarget,
    drop_transition_screen,
    forget_a_request_a_crash_left_behind,
    hand_over_if_asked,
    headset_is_held,
    hold_the_headset,
    keep_the_transition_screen,
    launch_transition_screen,
    release_the_headset,
    request_handoff,
    say_the_crossing_is_cancelled,
    what_esc_offers,
)
from fun_time.shared_state import BridgeState, shared_state_path
from fun_time.single_instance import (
    claim_the_session_or_end_the_other,
    the_one_sessions_mutex,
)
from fun_time.standalone_origenerator import (
    NO_OPEN_ORIGENERATOR,
    OffTheScreen,
    off_the_screen_for_this_start,
)
from fun_time.state_file_names import take_up_the_retired_state_file_names
from fun_time.unlogged_messages import wake_the_dashboard
from fun_time.vr_videos import shapes_verb
from fun_time.watched_start import StartupStalled, in_the_background, watched
from fun_time.window_waits import THE_LOOPS_THREAD
from fun_time.windows_bridge_dispatch_loop import (
    DispatchLoopRunner,
    Publishing,
    SessionFiles,
    SessionStart,
    build_bridge_config_from_manifest,
)
from fun_time.windows_bridge_orchestrator import (
    ChildProcess,
    PreparedVoice,
    clear_last_sessions_leftovers,
    finish_under_the_loading_screen,
    hud_publisher_for,
    kill_recorded_child,
    launch_hotkey_script,
    let_go_of_a_kept_origenerator,
    log_into_the_hotkey_scripts_log,
    prepare_voice_control,
    see_the_hosted_app_out,
    start_voice_control,
    stop_hotkey_script,
    write_pids_file,
)
from fun_time.windows_bridge_sequencer import release_the_funestras
from fun_time.windows_bridge_startup import (
    carry_the_last_session_in,
    launch_audio_companion,
    reap_orphaned_satellites,
)

from . import vr_runtime
from .loading_screen import (
    VR_SHUTDOWN_PHASES,
    VR_STARTUP_PHASES,
    scene_ready_file,
)

VR_STARTUP_MARKER_NAME = VR.ready_marker
VR_FUNESTRAS_MODULE = "fun_time_vr.app"

FUNESTRA_READY_TIMEOUT_S = 120.0

SCENE_READY_TIMEOUT_S = 35.0

logger = logging.getLogger("fun_time_vr.orchestrator")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Launch the Fun Time VR session.")
    parser.add_argument("--config", help="Path to a JSON config file.")
    parser.add_argument("--check", action="store_true", help="Validate config and exit.")
    parser.add_argument("--no-cancel", action="store_true",
                        help="The way back from a crossing Esc called off: offer no Esc.")
    return parser


def build_vr_manifest(config, *, dashboard_enabled: bool = True) -> dict[str, dict[str, str]]:
    manifest = build_windows_bridge_manifest(config, dashboard_enabled=dashboard_enabled)
    media = manifest["media"]
    manifest["vr"] = {
        "funestra_module": VR_FUNESTRAS_MODULE,
        "library_dirs": media["vr_library_dirs"],
        "audio_device": config.vr.audio_device or "",
        "compositor_layers": "1" if config.vr.compositor_layers else "0",
        "flat_flicks_folders": media["genau_flat_flicks"],
        "vr_flicks_folders": media["genau_vr_flicks"],
        "notify_host": config.audio_companion.host,
        "notify_port": str(config.audio_companion.port),
        **GenauSettings.read(config.config_path).manifest_fields(),
    }
    return manifest


def validate_vr_config(config) -> None:
    for library_dir in config.vr.library_dirs:
        require_dir(library_dir)


def launch_vr_funestras(
    *, python_exe: str | Path, manifest_path: Path, log_file: Path,
    sibling_checkouts: str | None = None,
) -> subprocess.Popen:
    command = [str(python_exe), "-m", VR_FUNESTRAS_MODULE, "--manifest", str(manifest_path)]
    with open_child_log(log_file, command) as log:
        funestras = subprocess.Popen(command, stdout=log, stderr=log,
                                     **sibling_checkouts_kwargs(sibling_checkouts),
                                     **hidden_subprocess_kwargs())
    tie_to_fun_time(funestras)
    return funestras


def _wait_for_funestra(
    status_file: Path, funestra: subprocess.Popen, progress: ProgressReporter | None = None,
) -> bool:
    deadline = time.monotonic() + FUNESTRA_READY_TIMEOUT_S
    while time.monotonic() < deadline:
        if progress is not None and progress.cancelled:
            raise StartupCancelled()
        if read_main_funestra_status(status_file).video:
            return True
        if funestra.poll() is not None:
            logger.error("headset exited during startup (code %s)", funestra.returncode)
            return False
        time.sleep(0.25)
    logger.error("headset published no status within %.0fs", FUNESTRA_READY_TIMEOUT_S)
    return False


def _wait_for_the_room(
    marker_file: Path, funestra: subprocess.Popen, progress: ProgressReporter | None = None,
) -> bool:
    deadline = time.monotonic() + SCENE_READY_TIMEOUT_S
    while time.monotonic() < deadline:
        if progress is not None and progress.cancelled:
            raise StartupCancelled()
        if marker_file.exists():
            return True
        if funestra.poll() is not None:
            return False
        time.sleep(0.1)
    logger.warning("The room was not reported up within %.0fs; revealing anyway",
                   SCENE_READY_TIMEOUT_S)
    return False


def resume_genau_shapes(genau_cmd_file: Path, shapes: VideoShapes) -> None:
    if shapes.narrows and (shapes.plays_vr or shapes.plays_flat):
        append_command(genau_cmd_file,
                       shapes_verb(plays_vr=shapes.plays_vr, plays_flat=shapes.plays_flat))


HEADSET_CLOSES_ITS_CHANNELS_TIMEOUT_S = 15.0


class _LoadingScreen:
    def __init__(self, state_dir: Path, *, cancelable: bool = True,
                 open_origenerator: OffTheScreen = NO_OPEN_ORIGENERATOR) -> None:
        self._open_origenerator = open_origenerator
        offer = what_esc_offers(state_dir, cancelable=cancelable, arriving_in=VR,
                                came_from=DESKTOP, opening=CANCEL_OPENING_FUN_TIME_VR)
        esc_cancels = offer.hint
        self.turns_back_to = offer.turns_back_to
        self.progress_file = state_dir / PROGRESS_FILENAME
        self.cancel_file = state_dir / CANCEL_FILENAME
        if self.turns_back_to is None:
            self.cancel_file.unlink(missing_ok=True)
        self.progress: ProgressReporter = PhaseProgress(
            self.progress_file, phases=VR_STARTUP_PHASES, cancel_file=self.cancel_file,
            hint=esc_cancels,
        )

    def where_esc_hands_back_to(self):
        return (self.turns_back_to
                if what_the_flag_asks(self.cancel_file) == CANCEL_WORD else None)

    def clear(self) -> None:
        self.progress_file.unlink(missing_ok=True)
        self.cancel_file.unlink(missing_ok=True)
        self._open_origenerator.let_it_back()


def _take_down_the_launch(
    launch: _Launch, launched: _Launched, ahk_proc: subprocess.Popen,
) -> None:
    say_the_crossing_is_cancelled(launch.state_dir)
    stop_hotkey_script(ahk_proc, launch.ahk_cmd_file)
    funestra_showing_the_loading_screen = launched.children.get("vr_funestras_pid")
    with launch.progress.loading_screen_kept_up():
        for key, child in launched.children.items():
            if key != "vr_funestras_pid":
                kill_recorded_child(child)
        if funestra_showing_the_loading_screen is not None:
            kill_recorded_child(funestra_showing_the_loading_screen)
    _release_vr_runtime(launched.runtime_was_up, launch.state_dir)
    launch.loading_screen.clear()


def _cancel_vr_startup(
    launch: _Launch, launched: _Launched, ahk_proc: subprocess.Popen,
) -> int:
    logger.info("Startup cancelled by user; tearing down %d launched child(ren)",
                len(launched.children))
    back_to = launch.loading_screen.where_esc_hands_back_to()
    if (app := launched.children.get("origenerator_pid")) is not None and see_the_hosted_app_out(
            launch.state_dir, app, Path(launch.commands.origenerator_cmd_file),
            keep=back_to is not None, taken_over=launched.hosted_taken_over):
        launched.children.pop("origenerator_pid")
    _take_down_the_launch(launch, launched, ahk_proc)
    if back_to is not None:
        logger.info("Canceled; handing back to %s", back_to.app_name)
        request_handoff(launch.state_dir, back_to, cancelable=False)
    else:
        logger.info("Canceled; closing")
        drop_transition_screen(launch.state_dir)
        let_go_of_a_kept_origenerator(
            launch.state_dir, Path(launch.commands.origenerator_cmd_file))
    return 0


class _TheHeadsetPaintsIt:
    def __init__(self, funestra: subprocess.Popen) -> None:
        self._funestra = funestra

    def raise_it(self) -> None:
        pass

    def still_up(self) -> bool:
        return self._funestra.poll() is None

    def take_it_down(self, progress: PhaseProgress) -> None:
        pass


def _closing_screen_in_the_headset(
    state_dir: Path, funestra: subprocess.Popen, *, enabled: bool, esc_cancels: str = "",
) -> contextlib.AbstractContextManager[ProgressReporter]:
    if not enabled:
        return contextlib.nullcontext(NullProgress())
    return closing_screen(
        state_dir / SHUTDOWN_PROGRESS_FILENAME, phases=VR_SHUTDOWN_PHASES, hint=esc_cancels,
        painter=_TheHeadsetPaintsIt(funestra))


@dataclass(frozen=True)
class _Launch:
    state_dir: Path
    manifest_path: Path
    manifest: LaunchManifest
    bridge_config: BridgeConfig
    pids_file: Path
    ahk_cmd_file: Path
    preparing_voice: Future[PreparedVoice | None]
    loading_screen: _LoadingScreen

    @property
    def commands(self):
        return self.manifest.commands

    @property
    def progress(self) -> ProgressReporter:
        return self.loading_screen.progress

    @property
    def dashboard_cmd_file(self) -> Path:
        return Path(self.commands.dashboard_cmd_file)

    @property
    def main_funestra_status_file(self) -> Path:
        return Path(self.commands.main_funestra_status_file)

    @property
    def room_ready_file(self) -> Path:
        return scene_ready_file(self.state_dir)


def _prepare_the_launch(config, env: SessionEnvironment, *, cancelable: bool,
                        open_origenerator: OffTheScreen) -> _Launch:
    state_dir = config.paths.state_dir
    manifest_path = write_manifest_data(
        build_vr_manifest(config, dashboard_enabled=env.dashboard_enabled),
        state_dir / "windows_bridge_launch.ini",
    )
    take_up_the_retired_state_file_names(state_dir)
    open_event_log(state_dir, after_an_announcement=partial(wake_the_dashboard, state_dir))
    manifest = LaunchManifest.read(manifest_path)
    log_into_the_hotkey_scripts_log(Path(manifest.runtime.windows_bridge_log_file))
    bridge_config = build_bridge_config_from_manifest(manifest, vr_main_funestra=True)
    pids_file = state_dir / "bridge_pids.ini"
    ahk_cmd_file = state_dir / "ahk_cmd.txt"
    dashboard_cmd_file = Path(manifest.commands.dashboard_cmd_file)
    clear_last_sessions_leftovers(
        state_dir, manifest.commands, pids_file=pids_file, ahk_cmd_file=ahk_cmd_file)
    preparing_voice = in_the_background(partial(
        prepare_voice_control,
        manifest.runtime.config_path, dashboard_cmd_file=dashboard_cmd_file,
        hosted_cmd_file=bridge_config.origenerator.cmd_file,
        hosted_when_said=bridge_config.origenerator_when_said,
        ask_the_hosted_app=partial(what_it_answers_by_voice_in, manifest), state_dir=state_dir),
        thread_name="prepare-voice-control")
    return _Launch(
        state_dir=state_dir, manifest_path=manifest_path, manifest=manifest,
        bridge_config=bridge_config, pids_file=pids_file, ahk_cmd_file=ahk_cmd_file,
        preparing_voice=preparing_voice,
        loading_screen=_LoadingScreen(
            state_dir, cancelable=cancelable, open_origenerator=open_origenerator),
    )


@dataclass
class _Launched:
    children: dict[str, ChildProcess] = field(default_factory=dict)
    hosted: HostedApp | None = None
    funestra: subprocess.Popen | None = None
    runtime_was_up: bool = True

    @property
    def hosted_taken_over(self) -> bool:
        return self.hosted is not None and self.hosted.taken_over

    def record(self, name: str, pid: int) -> None:
        self.children[name] = ChildProcess(
            pid=pid, created_at=process_started(pid) or 0)


def run_vr_bridge(config, env: SessionEnvironment, *, cancelable: bool = True,
                  open_origenerator: OffTheScreen = NO_OPEN_ORIGENERATOR) -> int:
    launch = _prepare_the_launch(
        config, env, cancelable=cancelable, open_origenerator=open_origenerator)
    launched = _Launched()
    progress = launch.progress

    ahk_proc = launch_hotkey_script(
        ahk_exe=config.paths.ahk_exe, script=config.project_dir / HOTKEY_SCRIPT_NAME,
        manifest_path=launch.manifest_path, pids_file=launch.pids_file,
        project_dir=config.project_dir)

    try:
        carried = watched(lambda: _resume_the_room_and_launch(launch, config, launched), progress)
        with progress.loading_screen_kept_up():
            joined = _wait_for_funestra(
                launch.main_funestra_status_file, launched.funestra, progress)
            if joined:
                _wait_for_the_room(launch.room_ready_file, launched.funestra, progress)
        if not joined:
            return _end_a_launch_the_headset_never_joined(launch, launched, ahk_proc)
        hud_publisher = hud_publisher_for(launch.manifest, dashboard_enabled=True)
        if progress.cancelled:
            raise StartupCancelled()
    except StartupCancelled:
        return _cancel_vr_startup(launch, launched, ahk_proc)
    except StartupStalled as stalled:
        return _end_a_failed_launch(launch, launched, ahk_proc, why=stalled.why)

    try:
        controls = _open_the_room(launch, launched, carried, hud_publisher)
    except StartupCancelled:
        return _cancel_vr_startup(launch, launched, ahk_proc)
    except OrigeneratorNeverCameUp as never:
        return _end_a_failed_launch(launch, launched, ahk_proc,
                                    why=origenerator_never_came_up_message(never.said))
    except BaseException:
        logger.info("The session failed while opening; tearing down %d launched child(ren)",
                    len(launched.children))
        _take_down_the_launch(launch, launched, ahk_proc)
        drop_transition_screen(launch.state_dir)
        raise
    return _hold_the_session(launch, launched, controls, ahk_proc)


def _end_a_failed_launch(
    launch: _Launch, launched: _Launched, ahk_proc: subprocess.Popen, *, why: str,
) -> int:
    logger.error("%s Tearing down %d launched child(ren)", why, len(launched.children))
    _take_down_the_launch(launch, launched, ahk_proc)
    drop_transition_screen(launch.state_dir)
    show_fun_time_error(why)
    return 1


def _resume_the_room_and_launch(launch: _Launch, config, launched: _Launched) -> BridgeState:
    carried = _resume_the_room(launch)
    _launch_the_children(launch, config, launched)
    return carried


def _resume_the_room(launch: _Launch) -> BridgeState:
    manifest, commands, state_dir = launch.manifest, launch.commands, launch.state_dir
    launch.progress.advance("services")
    _end_a_funestra_left_holding_the_headset(launch)
    carried = carry_the_last_session_in(
        manifest, [satellite_feed(manifest, funestra, state_dir)
                   for funestra in FunTimeFunestra.SATELLITES],
        state_dir=state_dir)
    resume_genau_shapes(Path(commands.genau_cmd_file),
                        genau_flick_shapes(carried, launch.bridge_config))
    return carried


def _end_a_funestra_left_holding_the_headset(launch: _Launch) -> None:
    reap_orphaned_satellites(VR_FUNESTRAS_MODULE, [str(launch.manifest_path)])
    release_the_headset(launch.state_dir)


def _launch_the_children(launch: _Launch, config, launched: _Launched) -> None:
    manifest, state_dir, progress = launch.manifest, launch.state_dir, launch.progress
    progress.advance("companions")
    hosted = bring_up_the_hosted_app(
        manifest, sibling_checkouts=manifest.runtime.sibling_checkouts,
        in_a_headset=True)
    launched.hosted = hosted
    launched.record("origenerator_pid", hosted.pid)
    audio = launch_audio_companion(manifest, audio_device=config.vr.audio_device)
    logger.info("Audio companion launched (pid=%d)", audio.pid)
    launched.record("audio_pid", audio.pid)

    progress.advance("funestras")
    launched.runtime_was_up = vr_runtime.runtime_was_running()
    if not launched.runtime_was_up:
        vr_runtime.remember_the_sound_devices(state_dir)
    launch.main_funestra_status_file.unlink(missing_ok=True)
    launch.room_ready_file.unlink(missing_ok=True)
    launched.funestra = launch_vr_funestras(
        python_exe=manifest.executables.python_exe,
        manifest_path=launch.manifest_path,
        log_file=state_dir / "vr_funestras.log",
        sibling_checkouts=manifest.runtime.sibling_checkouts,
    )
    logger.info("headset launched (pid=%d)", launched.funestra.pid)
    launched.record("vr_funestras_pid", launched.funestra.pid)


def _end_a_launch_the_headset_never_joined(
    launch: _Launch, launched: _Launched, ahk_proc: subprocess.Popen,
) -> int:
    stop_hotkey_script(ahk_proc, launch.ahk_cmd_file)
    with launch.progress.loading_screen_kept_up():
        for child in launched.children.values():
            kill_recorded_child(child)
    _release_vr_runtime(launched.runtime_was_up, launch.state_dir)
    launch.loading_screen.clear()
    return 1


def _no_windows_on_the_desktop() -> FunTimeWindows:
    return FunTimeWindows(pids=ChildPids())


def _open_the_room(
    launch: _Launch, launched: _Launched, carried: BridgeState, hud_publisher,
) -> TheControls:
    manifest, state_dir, progress = launch.manifest, launch.state_dir, launch.progress
    publishing_to_the_dashboard_in_the_room = Publishing(
        dashboard_enabled=True, hud_publisher=hud_publisher)
    dispatch_runner = DispatchLoopRunner(
        launch.bridge_config,
        SessionFiles(
            dashboard_cmd=launch.dashboard_cmd_file,
            shared_state=shared_state_path(state_dir),
            ahk_cmd=launch.ahk_cmd_file),
        SessionStart(
            windows=_no_windows_on_the_desktop()),
        publishing_to_the_dashboard_in_the_room,
    )
    voice_controller, voice_thread = start_voice_control(
        launch.preparing_voice.result(), dispatch_runner=dispatch_runner)
    finish_under_the_loading_screen(dispatch_runner, voice_controller, progress=progress)
    progress.advance("finalizing")

    progress.finish()
    release_the_funestras(manifest, carried.main_mode)
    drop_transition_screen(state_dir)
    write_pids_file(launch.pids_file, launched.children)
    launch.loading_screen.clear()
    launch.room_ready_file.unlink(missing_ok=True)

    dispatch_thread = threading.Thread(
        target=dispatch_runner.run, daemon=True, name=THE_LOOPS_THREAD)
    dispatch_thread.start()
    return TheControls(dispatch_runner, dispatch_thread, voice_controller, voice_thread)


def _hold_the_session(
    launch: _Launch, launched: _Launched, controls: TheControls, ahk_proc: subprocess.Popen,
) -> int:
    state_dir, funestra = launch.state_dir, launched.funestra
    parts = {key: child for key, child in launched.children.items() if key != "vr_funestras_pid"}
    asked = False
    closed = None
    try:
        ended = wait_for_the_session_to_end(ahk_proc, state_dir, parts=parts,
                                            ending_it={"funestras": funestra})
        asked = ended.by == ASKED
        exit_code, closed = _the_sessions_end(ended, ahk_proc, funestra, state_dir)
    except KeyboardInterrupt:
        logger.info("Interrupted -- shutting down")
        exit_code = 1
    finally:
        _close_the_session(launch, launched, controls, ahk_proc, asked=asked)
    if closed is not None:
        show_fun_time_error(part_closed_message(closed))
    return exit_code


def _the_sessions_end(
    ended: SessionEnd, ahk_proc: subprocess.Popen, funestra: subprocess.Popen, state_dir: Path,
) -> tuple[int, str | None]:
    if ended.by == "funestras":
        logger.info("headset exited with code %s -- ending the session", funestra.returncode)
        ahk_proc.terminate()
        ahk_proc.wait()
        return 0, None
    if ended.by == A_PART:
        logger.error("The session ended because %s closed itself", ended.closed)
        return 1, ended.closed
    logger.info("The session ended with code %s (%s)", ended.exit_code,
                describe_session_end(state_dir, ended.exit_code))
    return ended.exit_code, None


def _close_the_session(
    launch: _Launch, launched: _Launched, controls: TheControls, ahk_proc: subprocess.Popen, *,
    asked: bool,
) -> None:
    end_the_session(
        SessionEnding(
            state_dir=launch.state_dir, manifest=launch.manifest, controls=controls,
            quit_hint=CANCEL_CLOSING_FUN_TIME_VR, esc_over_a_crossing=True,
            closed_app="Fun Time VR"),
        _TheHeadsetsEnding(launch, launched, ahk_proc),
        asked=asked)


@dataclass
class _TheHeadsetsEnding:
    launch: _Launch
    launched: _Launched
    ahk_proc: subprocess.Popen
    held: bool = False
    turned_back: bool = False

    @contextlib.contextmanager
    def closing_screen(self, crossing: HandoffTarget | None, hint: str,
                       ) -> Iterator[ProgressReporter]:
        state_dir, funestra = self.launch.state_dir, self.launched.funestra
        if crossing is not None:
            launch_transition_screen(
                state_dir, crossing,
                sibling_checkouts=self.launch.manifest.runtime.sibling_checkouts)
        with _closing_screen_in_the_headset(
            state_dir, funestra, enabled=funestra.poll() is None, esc_cancels=hint,
        ) as shutdown:
            if crossing is not None:
                hold_the_headset(state_dir, stop_runtime=not self.launched.runtime_was_up)
            yield shutdown

    def end_the_children(self, shutdown: ProgressReporter, crossing: HandoffTarget | None,
                         hint: str) -> None:
        state_dir, children = self.launch.state_dir, self.launched.children
        shutdown.advance("companions")
        with shutdown.loading_screen_kept_up():
            kill_recorded_child(children["audio_pid"])
        shutdown.advance("funestras")
        self.turned_back = esc_called_the_quit_off(state_dir, crossing, hint)
        if self.turned_back:
            turn_back(state_dir, VR, sibling_checkouts=self.launch.manifest.runtime.sibling_checkouts,
                      wait_for_it=False)
            hold_the_headset(state_dir, stop_runtime=False)
        staying = crossing is not None or self.turned_back
        hosted_app = children.get("origenerator_pid")
        if hosted_app is not None and not see_the_hosted_app_out(
                state_dir, hosted_app, Path(self.launch.commands.origenerator_cmd_file),
                keep=staying, taken_over=self.launched.hosted_taken_over):
            with shutdown.loading_screen_kept_up():
                kill_recorded_child(hosted_app)
        self.held = staying and _wait_for_the_headset_hold(state_dir, self.launched.funestra)
        if not self.held:
            with shutdown.loading_screen_kept_up():
                kill_recorded_child(children["vr_funestras_pid"])

    def stop_the_keys(self) -> None:
        stop_hotkey_script(self.ahk_proc, self.launch.ahk_cmd_file)

    def last_of_all(self, crossing: HandoffTarget | None, hint: str) -> None:
        if not self.held and not self.turned_back:
            _release_vr_runtime(self.launched.runtime_was_up, self.launch.state_dir)

    def origenerator_stays_open(self) -> bool:
        return self.launched.hosted_taken_over


def _wait_for_the_headset_hold(state_dir: Path, funestra: subprocess.Popen) -> bool:
    deadline = time.monotonic() + HEADSET_CLOSES_ITS_CHANNELS_TIMEOUT_S
    while time.monotonic() < deadline:
        if headset_is_held(state_dir):
            logger.info("The headset is holding the headset covered")
            return True
        if funestra.poll() is not None:
            release_the_headset(state_dir)
            logger.warning("The headset exited without taking the headset hold")
            return False
        time.sleep(0.1)
    release_the_headset(state_dir)
    logger.warning("The headset did not take the headset hold; closing it")
    return False


def _release_vr_runtime(was_up: bool, state_dir: Path) -> None:
    if put_the_headset_to_sleep(state_dir, crossing=False):
        logger.info("Stopped the VR runtime Fun Time woke as it opened")
        return
    if was_up:
        return
    logger.info("Stopping the VR runtime this session started")
    vr_runtime.stop_the_runtime_a_session_started(state_dir)


def set_up_logging(config) -> logging.Logger:
    session_log = configure_logging(
        __package__, config.log_file("vr_orchestrator"), console=True)
    install_exception_logging(logger)
    return session_log


def _lacks_origenerator_or_the_engine(config) -> bool:
    if no_origenerator_set_up(config, log=logger.error):
        return True
    with timed_step(logger, "checking the video engine"):
        return engine_missing_abort(config, log=logger.error)


def main(argv: list[str] | None = None) -> int:
    put_this_session_ahead_of_background_work()
    args = build_parser().parse_args(argv)
    env = SessionEnvironment.from_environ(os.environ)
    config = apply_this_checkouts_overrides(load_config(args.config), integration=env.integration)
    set_up_logging(config)
    launcher = WatchingLauncher(
        partial(tell_the_hidden_launcher_startup_resolved, config, VR_STARTUP_MARKER_NAME))
    return launcher.or_fun_time_says_why(
        partial(_open_fun_time_vr, args, env, config, launcher),
        state_dir=config.paths.state_dir, log_file=config.log_file("vr_orchestrator"), log=logger)


def _open_fun_time_vr(args: argparse.Namespace, env: SessionEnvironment, config,
                      launcher: WatchingLauncher) -> int:
    if refused_over_a_missing_monitor(log=logger.info, before_saying=launcher.stop_watching):
        return 1
    open_origenerator = off_the_screen_for_this_start(
        config.paths.origenerator_dir, opens_fun_time=not (args.check or env.integration))

    _mutex_handle = claim_the_session_or_end_the_other(
        the_one_sessions_mutex(config), "Another copy of Fun Time (desktop or VR) is already running.", log=logger.info,
        before_asking=launcher.stop_watching)
    if _mutex_handle is None:
        return 1

    logger.info("Loaded config from %s", config.config_path)
    keep_the_transition_screen(config.paths.state_dir)
    ensure_runtime_files(config)
    forget_a_request_a_crash_left_behind(config.paths.state_dir)
    validate_programs(config)
    validate_vr_config(config)
    if config.config_path == DEFAULT_CONFIG_PATH:
        stamp_the_users_pin_outside_every_checkout()
    describe_the_session_on_the_taskbar(PROJECT_DIR)

    if args.check:
        require_the_library_folders(config)
        logger.info("Config validation succeeded")
        return 0

    lacks_what_it_runs_on = _lacks_origenerator_or_the_engine(config)
    launcher.stop_watching()
    if lacks_what_it_runs_on:
        return 1
    ended = end_unless_the_library_answers(config, NullProgress(), log=logger, uncover=lambda: None)
    if ended is not None:
        return ended
    try:
        exit_code = run_vr_bridge(config, env, cancelable=not args.no_cancel,
                                  open_origenerator=open_origenerator)
    except BaseException:
        put_the_headset_to_sleep(config.paths.state_dir, crossing=False)
        raise
    hand_over_if_asked(config, logger)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
