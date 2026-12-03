from __future__ import annotations

import configparser
import contextlib
import datetime
import logging
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import Future
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path

from app_support import copyable_alert
from app_support.subprocess_utils import tie_to_this_process
from app_support.threading_utils import start_daemon_thread, wait_until
from app_support.win32 import process_started
from funestra.file_channel import append_command
from voice_core.listener import why_unavailable
from voice_core.whisper_reader import WhisperReader

from . import preview_marker
from .append_only import append_line
from .browser_placeholder import BrowserPlaceholder, stand_unseen_over
from .calls_in_turn import AtOnce
from .checkout_overrides import sibling_checkouts_kwargs
from .child_launch import no_child_log, no_console_window
from .chrome_tabs import StartupTabCloser
from .command_bell import ring as ring_the_bell
from .config import load_config
from .crown import majority_now
from .dashboard_actions import REFERENCE_OPEN_FILENAME
from .desktop_session import (
    NO_FAREWELL,
    HostedAppFarewell,
    HotkeyScript,
    HotkeyScriptLaunch,
    LaunchedSoFar,
    RunningSession,
    SessionLaunch,
    StartupEnd,
    taken_over_origenerator,
)
from .ending_with_fun_time import free_from_fun_time
from .event_log import (
    EVERYTHING_THE_DIAL_CAN_SHOW,
    LOGGERS_THE_LISTENER_KEEPS_UNDER_ITS_OWN_NAME,
)
from .fun_time_funestras import FunTimeFunestra
from .fun_time_windows import ChildPids, FunTimeWindows, find_origenerators_window
from .funestra_deaths import (
    FunestraDied,
    funestra_died_message,
    origenerator_never_came_up_message,
    part_closed_message,
)
from .funestra_status import origenerator_start_failure
from .headset_power import put_the_headset_to_sleep
from .hosted_contract import (
    ASKING_BUDGET_S,
    CLOSE_SLIDESHOWS,
    NO_HOSTED_VOCABULARY,
    NOT_TOLD_WHEN,
    HostedVocabulary,
    WhenSaid,
    publish_actions_heard_as,
)
from .hosted_origenerator import what_it_answers_by_voice_in
from .hud_transport import HudPublisher
from .live_priority import AHEAD_OF_BACKGROUND_WORK
from .loopback_inbox import PRESS_PORT_FILENAME
from .loopback_server import ThreadingHTTPServer, serve_loopback
from .manifest import CommandFiles, LaunchManifest
from .origenerator_opening import OrigeneratorNeverCameUp
from .osr2_section import DASHBOARD_OSR2_PART, osr2_part_path
from .overlay_progress import (
    ACTIVATING_ORIGENERATOR,
    CANCEL_CLOSING_FUN_TIME,
    CANCEL_WORD,
    SHUTDOWN_PHASES,
    SHUTDOWN_PROGRESS_FILENAME,
    STARTING_VOICE_COMMANDS,
    NullProgress,
    PhaseProgress,
    ProgressReporter,
    StartupCancelled,
    ready_file_for,
    what_the_flag_asks,
)
from .process_identity import NAMER
from .process_tree import kill_process_tree
from .raising_the_loading_screen import OFF_THE_MONITORS_WAIT_S, RaisedLoadingScreen
from .rfb_modes import RfbMode
from .rfb_slideshow import rfb_slideshow_on
from .session_end import (
    describe_session_end,
    force_quit_asked,
    force_quit_marker_path,
    session_end_marker_path,
    wait_for_the_session_to_end,
)
from .session_ending import (
    SessionEnding,
    TheControls,
    closing_screen,
    end_the_session,
    esc_called_the_quit_off,
    turn_back,
    wait_for_the_closing_screen,
)
from .session_environment import ORDINARY_SESSION, SessionEnvironment
from .session_handoff import (
    DESKTOP,
    HandoffTarget,
    crossing_progress_path,
    drop_transition_screen,
    forget_the_kept_origenerator,
    keep_the_origenerator,
    kept_origenerator,
    launch_transition_screen,
    release_the_headset,
)
from .shared_state import read_shared_state, shared_state_path
from .shortcuts import Shortcut, resolve_shortcut
from .standalone_origenerator import RELEASE
from .state_file_names import take_up_the_retired_state_file_names
from .unlogged_messages import UNLOGGED_MESSAGE_PORT_FILENAME
from .voice_control import HostedVoice, VoiceController
from .win32 import (
    close_window,
    describe_windows,
    find_window_by_pid,
    hide_window,
    iter_zorder,
    restore_window,
    set_always_on_top,
    wait_for_window_by_title,
    windows_obscuring,
    windows_of_process,
)
from .win32_events import ForegroundPicks, PressAndCaretWatch
from .win32_process import is_process_alive
from .window_layout import SecondaryMonitorRects, screen_layout, secondary_monitor_rects
from .window_names import window_is_topmost
from .window_waits import THE_LOOPS_THREAD
from .windows_bridge_dispatch_loop import (
    DispatchLoopRunner,
    Publishing,
    SessionFiles,
    SessionStart,
    build_bridge_config_from_manifest,
)
from .windows_bridge_sequencer import (
    SATELLITE_PLAY_TIMEOUT_S,
    StartupResult,
    StartupWindows,
    apply_startup_window_state,
    apply_topmost_bands,
    open_the_browser,
    release_the_funestras,
    run_startup_sequence,
    wait_for_the_satellites_drawing,
)
from .windows_bridge_startup import (
    SATELLITE_LANDSCAPE_TITLE,
    SATELLITE_PORTRAIT_TITLE,
)

logger = logging.getLogger(__name__)


_CHILD_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("funestras", ("main_funestra_pid", "portrait_pid", "landscape_pid")),
    ("companions", ("dashboard_pid", "audio_pid", "origenerator_pid")),
)

_CHILD_PID_KEYS = tuple(key for _, keys in _CHILD_GROUPS for key in keys)


@dataclass(frozen=True)
class ChildProcess:
    # Windows hands a freed PID back out within seconds, so every deferred kill compares creation
    # times first.

    pid: int
    created_at: int


def identify_children(result: StartupResult) -> dict[str, ChildProcess]:
    children: dict[str, ChildProcess] = {}
    for key in _CHILD_PID_KEYS:
        pid = getattr(result, key)
        children[key] = ChildProcess(pid=pid, created_at=process_started(pid) or 0)
    return children


def write_pids_file(path: Path, children: dict[str, ChildProcess]) -> None:
    parser = configparser.ConfigParser()
    parser.optionxform = str
    parser["pids"] = {key: str(child.pid) for key, child in children.items()}
    parser["created_at"] = {key: str(child.created_at) for key, child in children.items()}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fp:
        parser.write(fp)


def kill_recorded_child(child: ChildProcess) -> None:
    if not child.pid:
        return
    created_at = process_started(child.pid)
    if created_at is None:
        logger.info("Not killing PID %d: process already exited", child.pid)
        return
    if created_at != child.created_at:
        logger.warning(
            "Not killing PID %d: Windows recycled it to a process created at %d, "
            "not the child we launched at %d",
            child.pid, created_at, child.created_at,
        )
        return
    told_at = time.monotonic()
    still_running = kill_process_tree(child.pid)
    held_the_quit_for_s = time.monotonic() - told_at
    if still_running:
        logger.warning("Gave up waiting for PID %d to end after %.1fs; still running: %s",
                       child.pid, held_the_quit_for_s, ", ".join(map(str, still_running)))
    else:
        logger.info("Ended PID %d in %.1fs", child.pid, held_the_quit_for_s)


def _let_origenerator_save_and_close(child: ChildProcess | None) -> None:
    if child is None or not child.pid:
        return
    hwnd = find_origenerators_window(child.pid)
    if not hwnd:
        return
    close_window(hwnd)
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        if process_started(child.pid) != child.created_at:
            return
        time.sleep(0.2)
    logger.warning("Origenerator did not close within 5s; the kill sweep takes it")


def _take_it_out_of_alt_tab(hwnd: int) -> None:
    hide_window(hwnd)


def _park_it_sparing_the_next_startup_its_boot(
    state_dir: Path, child: ChildProcess | None, command_file: Path, *, taken_over: bool,
) -> bool:
    if child is None or not child.pid:
        return False
    window_to_adopt = find_origenerators_window(child.pid)
    if not window_to_adopt:
        return False
    append_command(command_file, CLOSE_SLIDESHOWS)
    _take_it_out_of_alt_tab(window_to_adopt)
    free_from_fun_time(child.pid)
    keep_the_origenerator(state_dir, pid=child.pid, created_at=child.created_at,
                          taken_over=taken_over)
    logger.info("Leaving the hosted Origenerator running (pid=%d)", child.pid)
    return True


def see_the_hosted_app_out(
    state_dir: Path,
    child: ChildProcess | None,
    command_file: Path | None,
    *,
    keep: bool,
    taken_over: bool,
) -> bool:
    if keep and command_file is not None and _park_it_sparing_the_next_startup_its_boot(
            state_dir, child, command_file, taken_over=taken_over):
        return True
    forget_the_kept_origenerator(state_dir)
    if taken_over and command_file is not None and not force_quit_asked(state_dir):
        append_command(command_file, RELEASE)
        return True
    _let_origenerator_save_and_close(child)
    return False


def let_go_of_a_kept_origenerator(state_dir: Path, command_file: Path) -> None:
    kept = kept_origenerator(state_dir)
    forget_the_kept_origenerator(state_dir)
    if kept is None:
        return
    if process_started(kept.pid) != kept.created_at:
        return
    if kept.taken_over and not force_quit_asked(state_dir):
        append_command(command_file, RELEASE)
        return
    child = ChildProcess(pid=kept.pid, created_at=kept.created_at)
    _let_origenerator_save_and_close(child)
    kill_recorded_child(child)


def _shutdown_children(
    children: dict[str, ChildProcess],
    progress: ProgressReporter,
    *,
    state_dir: Path,
    farewell: HostedAppFarewell = NO_FAREWELL,
) -> None:
    spared = see_the_hosted_app_out(
        state_dir, children.get("origenerator_pid"), farewell.command_file,
        keep=farewell.keep, taken_over=farewell.taken_over)
    for phase, keys in _CHILD_GROUPS:
        progress.advance(phase)
        with progress.loading_screen_kept_up():
            for key in keys:
                if spared and key == "origenerator_pid":
                    continue
                kill_recorded_child(children[key])


class _AClosingScreenOfItsOwn:
    def __init__(self, progress_file: Path, *, sibling_checkouts: str,
                 now: Callable[[], float]) -> None:
        self._progress_file = progress_file
        self._sibling_checkouts = sibling_checkouts
        self._now = now
        self._proc: subprocess.Popen | None = None

    def raise_it(self) -> None:
        self._proc = subprocess.Popen([
            NAMER.named_exe(sys.executable, "ClosingScreen"),
            "-m", "fun_time.closing_screen", str(self._progress_file),
        ], **no_child_log(), **no_console_window(),
            **sibling_checkouts_kwargs(self._sibling_checkouts))
        tie_to_this_process(self._proc)
        logger.info("Teardown loading screen launched (pid=%d)", self._proc.pid)

    def still_up(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def take_it_down(self, progress: PhaseProgress) -> None:
        progress.finish()
        proc = self._proc
        try:
            wait_until(lambda: proc.poll() is not None, timeout=OFF_THE_MONITORS_WAIT_S,
                       now=self._now)
        except TimeoutError:
            proc.kill()
            logger.warning("Closing screen did not exit, killed")


@contextlib.contextmanager
def _the_transition_screen_left_standing(
    state_dir: Path, crossing: HandoffTarget, *, sibling_checkouts: str,
    now: Callable[[], float],
) -> Iterator[ProgressReporter]:
    ready_file = ready_file_for(crossing_progress_path(state_dir))
    ready_file.unlink(missing_ok=True)
    proc = launch_transition_screen(state_dir, crossing, sibling_checkouts=sibling_checkouts)
    logger.info("Teardown loading screen launched (pid=%d)", proc.pid)
    wait_for_the_closing_screen(ready_file, lambda: proc.poll() is None, now=now)
    yield NullProgress()
    logger.info("Leaving the loading screen up for %s", crossing.app_name)


def closing_screen_on_the_monitors(
    state_dir: Path, *, sibling_checkouts: str,
    crossing: HandoffTarget | None = None, esc_cancels: str = "",
    now: Callable[[], float] = time.monotonic,
) -> contextlib.AbstractContextManager[ProgressReporter]:
    if crossing is not None:
        return _the_transition_screen_left_standing(
            state_dir, crossing, sibling_checkouts=sibling_checkouts, now=now)
    progress_file = state_dir / SHUTDOWN_PROGRESS_FILENAME
    return closing_screen(
        progress_file, phases=SHUTDOWN_PHASES, hint=esc_cancels, now=now,
        painter=_AClosingScreenOfItsOwn(
            progress_file, sibling_checkouts=sibling_checkouts, now=now))


_CANCELLED_EXIT_CODE = 0


COPYABLE_ALERT_COMMAND = "HAGLIO_ALERT_COMMAND"


def launch_hotkey_script(*, ahk_exe: str | Path, script: str | Path, manifest_path: Path,
                         pids_file: Path, project_dir: Path) -> subprocess.Popen:
    command = [str(ahk_exe), str(script), str(manifest_path), str(pids_file), str(os.getpid())]
    logger.info("Launching AHK hotkey script: %s", " ".join(command))
    told = {**os.environ, COPYABLE_ALERT_COMMAND: subprocess.list2cmdline(copyable_alert.COMMAND)}
    return subprocess.Popen(command, cwd=project_dir, env=told, **no_child_log(),
                            **no_console_window(creationflags=AHEAD_OF_BACKGROUND_WORK))


HOTKEY_SCRIPT_EXIT_WAIT_S = 3.0


def stop_hotkey_script(proc: subprocess.Popen, ahk_cmd_file: Path) -> None:
    _ask_the_script_to_release_the_keyboard(ahk_cmd_file)
    _kill_a_script_still_swallowing_the_keys(proc)


def _ask_the_script_to_release_the_keyboard(ahk_cmd_file: Path) -> None:
    try:
        ahk_cmd_file.write_text("exit", encoding="utf-8")
    except OSError:
        logger.warning("Could not ask the hotkey script to exit", exc_info=True)
        return
    ring_the_bell(ahk_cmd_file)


def _kill_a_script_still_swallowing_the_keys(proc: subprocess.Popen) -> None:
    try:
        proc.wait(timeout=HOTKEY_SCRIPT_EXIT_WAIT_S)
    except subprocess.TimeoutExpired:
        proc.kill()
        logger.warning("Hotkey script did not exit after cancel, killed")


def _kill_while_their_pids_are_still_theirs(launched_seconds_ago: Sequence[int]) -> None:
    for pid in launched_seconds_ago:
        kill_process_tree(pid)


def _take_down_the_startup(
    end: StartupEnd,
    launched: LaunchedSoFar,
    launch: SessionLaunch,
    loading_screen: RaisedLoadingScreen,
    hotkeys: HotkeyScript,
) -> SessionOver:
    state_dir = loading_screen.progress_file.parent
    back_to = loading_screen.turns_back_to if (
        end.canceled and what_the_flag_asks(loading_screen.cancel_file) == CANCEL_WORD) else None
    logger.info("%s; tearing down %d launched child(ren)", end.reason, len(launched.pids))
    stop_hotkey_script(hotkeys.proc, hotkeys.cmd_file)
    with loading_screen.progress.loading_screen_kept_up():
        _kill_while_their_pids_are_still_theirs(launched.pids)
    if (taken := launched.taken_over_origenerator) is not None:
        child = ChildProcess(pid=taken.pid, created_at=process_started(taken.pid) or 0)
        if not see_the_hosted_app_out(state_dir, child, taken.command_file,
                                      keep=False, taken_over=True):
            kill_recorded_child(child)
    close_window(launched.rfb_hwnd)
    if back_to is not None:
        turn_back(state_dir, back_to, sibling_checkouts=launch.manifest.runtime.sibling_checkouts,
                  wait_for_it=True)
    loading_screen.take_it_down()
    loading_screen.cancel_file.unlink(missing_ok=True)
    if back_to is None:
        drop_transition_screen(state_dir)
        release_the_headset(state_dir)
    return SessionOver(_CANCELLED_EXIT_CODE)


class _AppendOnWriteHandler(logging.Handler):
    def __init__(self, log_path: Path):
        super().__init__()
        self.log_path = log_path

    def emit(self, record: logging.LogRecord) -> None:
        try:
            ts = datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
            lines = [f"{ts} {record.getMessage()}"]
            if record.exc_info:
                lines += logging.Formatter().formatException(record.exc_info).splitlines()
            append_line(self.log_path, "".join(f"{line}\r\n" for line in lines))
        except Exception:
            pass


def log_into_the_hotkey_scripts_log(log_path: Path) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    handler = _AppendOnWriteHandler(log_path)
    for name in ("fun_time", "fun_time_vr", *LOGGERS_THE_LISTENER_KEEPS_UNDER_ITS_OWN_NAME):
        lg = logging.getLogger(name)
        lg.setLevel(EVERYTHING_THE_DIAL_CAN_SHOW)
        lg.addHandler(handler)


POST_LOADING_RESOLVE_TIMEOUT_S = 3.0
SETTLE_PASSES = 8
SETTLE_WAIT_S = 1.5


def _log_window_obstruction(name: str, hwnd: int, *, covers_it_by_design: int = 0) -> None:
    if not hwnd:
        logger.warning("%s window unresolved after loading; cannot check z-order", name)
        return
    covering = [
        w for w in windows_obscuring(hwnd, iter_zorder())
        if w.hwnd != covers_it_by_design
    ]
    if covering:
        logger.warning("%s (hwnd=%d) is covered at startup by: %s",
                       name, hwnd, describe_windows(covering))
    else:
        logger.info("%s (hwnd=%d) is frontmost over its rect at startup", name, hwnd)


def _a_funestra_not_yet_shown(pid: int, title: str) -> int:
    return find_window_by_pid(pid, include_hidden=True) or wait_for_window_by_title(
        title, timeout_s=POST_LOADING_RESOLVE_TIMEOUT_S, exact=True, include_hidden=True)


def _show_them_at_once(hwnds: Sequence[int]) -> None:
    for hwnd in hwnds:
        if hwnd:
            restore_window(hwnd, activate=False)


def hide_them_at_once(hwnds: Sequence[int]) -> None:
    for hwnd in hwnds:
        if hwnd:
            hide_window(hwnd)


_NO_PLACEHOLDER = BrowserPlaceholder(None, 0)


def _fix_post_loading_windows(result: StartupResult, *, overlay_hwnd: int = 0,
                              rfb_mode: RfbMode = RfbMode.RFB,
                              placeholder: BrowserPlaceholder = _NO_PLACEHOLDER) -> dict[str, int]:
    dash_hwnd = 0
    if result.dashboard_pid:
        dash_hwnd = find_window_by_pid(result.dashboard_pid)
        if not dash_hwnd:
            dash_hwnd = wait_for_window_by_title(
                preview_marker.app_title(preview_marker.shown_as()),
                timeout_s=POST_LOADING_RESOLVE_TIMEOUT_S, exact=True)

    main_funestra_hwnd = _a_funestra_not_yet_shown(result.main_funestra_pid, "Main Funestra")
    portrait_hwnd = _a_funestra_not_yet_shown(result.portrait_pid, SATELLITE_PORTRAIT_TITLE)
    landscape_hwnd = _a_funestra_not_yet_shown(result.landscape_pid, SATELLITE_LANDSCAPE_TITLE)
    hwnds_by_window = apply_startup_window_state(
        StartupWindows(
            rfb_hwnd=result.rfb_hwnd,
            portrait_hwnd=portrait_hwnd,
            landscape_hwnd=landscape_hwnd,
            main_funestra_hwnd=main_funestra_hwnd,
            dashboard_hwnd=dash_hwnd),
        beneath=overlay_hwnd,
        rfb_mode=rfb_mode,
    )
    logger.info("Post-loading window state corrected")
    _show_them_at_once((main_funestra_hwnd, portrait_hwnd, landscape_hwnd, placeholder.hwnd))
    _settle_the_funestras(
        _funestras_to_settle(
            portrait_hwnd=portrait_hwnd, landscape_hwnd=landscape_hwnd,
            main_funestra_hwnd=main_funestra_hwnd,
        ),
        overlay_hwnd=overlay_hwnd,
    )
    _log_window_obstruction("Main Funestra", main_funestra_hwnd, covers_it_by_design=overlay_hwnd)
    _log_window_obstruction("Portrait satellite", portrait_hwnd, covers_it_by_design=overlay_hwnd)
    _log_window_obstruction("Landscape satellite", landscape_hwnd, covers_it_by_design=overlay_hwnd)
    return hwnds_by_window


def _funestras_to_settle(*, portrait_hwnd: int, landscape_hwnd: int,
                       main_funestra_hwnd: int) -> list[tuple[str, int, int]]:
    return [("portrait", portrait_hwnd, 0), ("landscape", landscape_hwnd, 0),
            ("main", main_funestra_hwnd, 0)]


def _settle_the_funestras(funestras: Sequence[tuple[str, int, int]], *,
                        overlay_hwnd: int = 0, passes: int = SETTLE_PASSES,
                        wait_s: float = SETTLE_WAIT_S) -> None:
    # Windows' SetWindowPos waits on the target's own thread, so a promotion can time out and land only when
    # that thread next pumps.
    for _ in range(passes):
        stack = iter_zorder()
        buried = [
            (name, hwnd) for name, hwnd, allowed_above in funestras
            if hwnd and _covering(hwnd, stack, covers_it_by_design=(overlay_hwnd, allowed_above))
        ]
        if not buried:
            break
        for name, hwnd in buried:
            logger.info("The %s Funestra is still buried; re-asserting its band", name)
            set_always_on_top(hwnd, True, under=overlay_hwnd)
        time.sleep(wait_s)


def _covering(hwnd: int, stack, *, covers_it_by_design: tuple[int, ...] = ()) -> list:
    return [w for w in windows_obscuring(hwnd, stack) if w.hwnd not in covers_it_by_design]


def hud_publisher_for(manifest, *, dashboard_enabled: bool) -> HudPublisher | None:
    if not dashboard_enabled:
        return None
    return HudPublisher({
        **{funestra.label: manifest.satellite(funestra).hud_file
           for funestra in FunTimeFunestra.SATELLITES},
        "main_funestra": Path(manifest.commands.main_funestra_console_file),
        DASHBOARD_OSR2_PART: osr2_part_path(Path(manifest.commands.state_dir)),
    })


def clear_last_sessions_leftovers(
    state_dir: Path, commands: CommandFiles, *, pids_file: Path, ahk_cmd_file: Path,
) -> None:
    dashboard_cmd_file = Path(commands.dashboard_cmd_file)
    for stale in (ahk_cmd_file, pids_file, dashboard_cmd_file,
                  dashboard_cmd_file.with_suffix(".processing"), state_dir / PRESS_PORT_FILENAME,
                  state_dir / UNLOGGED_MESSAGE_PORT_FILENAME,
                  Path(commands.dashboard_state_file), session_end_marker_path(state_dir),
                  force_quit_marker_path(state_dir), state_dir / REFERENCE_OPEN_FILENAME):
        stale.unlink(missing_ok=True)


def secondary_rects(manifest: LaunchManifest) -> Callable[..., SecondaryMonitorRects] | None:
    try:
        layout = screen_layout(manifest.layout)
    except (ValueError, OSError):
        return None
    return partial(secondary_monitor_rects, layout.secondary_monitor, layout.config)


def seat_the_secondary_monitor(manifest: LaunchManifest, hwnds_by_window: dict[str, int]) -> None:
    state = read_shared_state(shared_state_path(Path(manifest.commands.state_dir)))
    rects = secondary_rects(manifest)
    if state is None or rects is None:
        return
    most = majority_now(state, Path(manifest.commands.main_funestra_status_file),
                        Path(manifest.commands.genau_status_file))
    FunTimeWindows(pids=ChildPids(), hwnds_seen_while_visible=hwnds_by_window,
                   calls=AtOnce()).seat(rects(majority=most))


@dataclass(frozen=True)
class OpenedBrowser:
    hwnd: int = 0
    tab_closer: StartupTabCloser | None = None


def _reveal_the_app(
    result: StartupResult,
    *,
    manifest: LaunchManifest,
    loading_screen: RaisedLoadingScreen,
    before_the_loading_screen_goes: Callable[[], RfbMode] = lambda: RfbMode.RFB,
    env: SessionEnvironment = ORDINARY_SESSION,
) -> OpenedBrowser:
    rfb_mode = before_the_loading_screen_goes()
    plan = screen_layout(manifest.layout).plan
    placeholder = (stand_unseen_over(plan.random_faves_browser,
                                     sibling_checkouts=manifest.runtime.sibling_checkouts)
                   if manifest.random_faves_browser.enabled else _NO_PLACEHOLDER)
    loading_screen.progress.advance("finalizing")

    hwnds_by_window = _fix_post_loading_windows(
        result, overlay_hwnd=loading_screen.visible_window(), rfb_mode=rfb_mode,
        placeholder=placeholder)
    seat_the_secondary_monitor(manifest, hwnds_by_window)

    loading_screen.take_it_down()

    release_the_funestras(manifest, result.main_mode)
    release_the_headset(loading_screen.progress_file.parent)
    _band_again_after_the_overlay_hands_activation_on(hwnds_by_window, rfb_mode)
    try:
        rfb_hwnd, tab_closer = open_the_browser(manifest, plan, env=env)
        if rfb_hwnd:
            set_always_on_top(rfb_hwnd, window_is_topmost("rfb", rfb_mode), under=placeholder.hwnd)
    finally:
        placeholder.take_it_down()
    return OpenedBrowser(rfb_hwnd, tab_closer)


def _band_again_after_the_overlay_hands_activation_on(
        hwnds_by_window: dict[str, int], rfb_mode: RfbMode) -> None:
    apply_topmost_bands(hwnds_by_window, rfb_mode=rfb_mode)
    _settle_the_funestras(
        _funestras_to_settle(
            portrait_hwnd=hwnds_by_window.get("portrait", 0),
            landscape_hwnd=hwnds_by_window.get("landscape", 0),
            main_funestra_hwnd=hwnds_by_window.get("main_funestra", 0),
        ),
        passes=3, wait_s=0.4,
    )


def _serve_loopback(port: int, dispatch_runner: DispatchLoopRunner) -> ThreadingHTTPServer | None:
    try:
        server = serve_loopback(port=port, omni_paused=lambda: dispatch_runner.answering.state.omni_paused)
    except OSError:
        logger.warning("Loopback server not started (port %d busy)", port, exc_info=True)
        return None
    logger.info("Loopback server started on 127.0.0.1:%d", port)
    return server


@dataclass(frozen=True)
class PreparedVoice:
    controller: Future[VoiceController]
    thread: threading.Thread


def _what_it_answers(answer: Future[HostedVocabulary]) -> HostedVocabulary:
    try:
        return answer.result(timeout=ASKING_BUDGET_S)
    except Exception:
        logger.exception("The hosted Origenerator was not heard saying what it answers "
                         "by voice")
        return NO_HOSTED_VOCABULARY


def in_the_background(work: Callable[[], object], *, thread_name: str) -> Future:
    done: Future = Future()

    def do_it() -> None:
        try:
            done.set_result(work())
        except Exception as error:
            done.set_exception(error)

    threading.Thread(target=do_it, daemon=True, name=thread_name).start()
    return done


def prepare_voice_control(
    config_path: str, *, dashboard_cmd_file: Path, hosted_cmd_file: str | Path | None,
    hosted_when_said: WhenSaid = NOT_TOLD_WHEN,
    ask_the_hosted_app: Callable[[], HostedVocabulary] = lambda: NO_HOSTED_VOCABULARY,
    state_dir: Path,
) -> PreparedVoice | None:
    try:
        cfg = load_config(config_path)
        if not cfg.voice_control.enabled:
            logger.info("Voice control disabled in config")
            return None
        unavailable = why_unavailable()
        logger.info("Voice control check: available=%s, model=%s, device_name=%s",
                    not unavailable, cfg.voice_control.model_path, cfg.voice_control.device_name)
        if unavailable:
            logger.error("Voice control enabled but import failed: %s", unavailable)
            return None
        settings = cfg.voice_control
        verifying_listener = WhisperReader()
        verifying_listener.load_ahead()
        answer = in_the_background(ask_the_hosted_app, thread_name="ask-the-hosted-app")
        controller: Future[VoiceController] = Future()

        def listen() -> None:
            try:
                vocabulary = _what_it_answers(answer)
                publish_actions_heard_as(state_dir, vocabulary)
                voice_controller = VoiceController(
                    cmd_file=dashboard_cmd_file,
                    settings=settings,
                    verifying_listener=verifying_listener,
                    hosted=HostedVoice(vocabulary, hosted_cmd_file, hosted_when_said),
                )
                voice_controller.mute()
            except Exception as error:
                logger.exception("Voice control setup failed")
                controller.set_exception(error)
                return
            controller.set_result(voice_controller)
            voice_controller.run()

        voice_thread = threading.Thread(target=listen, daemon=True, name="voice-control")
        voice_thread.start()
        logger.info("Voice control thread launched")
        return PreparedVoice(controller, voice_thread)
    except Exception:
        logger.exception("Voice control setup failed")
        return None


def start_voice_control(
    prepared: PreparedVoice | None, *, dispatch_runner: DispatchLoopRunner,
) -> tuple[VoiceController | None, threading.Thread | None]:
    if prepared is None:
        return None, None
    try:
        voice_controller = prepared.controller.result(timeout=ASKING_BUDGET_S)
    except Exception:
        return None, None
    dispatch_runner.answering.voice.controller = voice_controller
    dispatch_runner.answering.hear_as_a_lock(voice_controller.hosted.lock_phrases)
    voice_controller.active_funestra = lambda: dispatch_runner.answering.state.active_funestra
    if not dispatch_runner.answering.state.mic_muted:
        voice_controller.unmute()
    return voice_controller, prepared.thread


VOICE_START_BUDGET_S = 30.0


def wait_for_voice_under_the_loading_screen(
    voice_controller: VoiceController | None, *, progress: ProgressReporter,
) -> None:
    if voice_controller is None:
        return
    progress.announce(STARTING_VOICE_COMMANDS.key)
    with progress.loading_screen_kept_up():
        if not voice_controller.done_starting.wait(VOICE_START_BUDGET_S):
            logger.warning("Voice commands were not listening after %.0fs; opening Fun Time "
                           "without them", VOICE_START_BUDGET_S)


ORIGENERATOR_BOOT_BUDGET_S = 120.0
ORIGENERATOR_BOOT_POLL_S = 0.5


def activate_origenerator_under_the_loading_screen(
    runner: DispatchLoopRunner,
    *,
    progress: ProgressReporter,
) -> RfbMode:
    if not runner.opening.activates:
        return runner.answering.state.rfb_mode
    started = time.monotonic()
    pid = runner.window_work.windows.pids.origenerator
    status_file = runner.answering.config.origenerator.status_file

    def wait_for_the_app(has_answered: Callable[[], bool]) -> bool:
        while not has_answered():
            said = origenerator_start_failure(status_file)
            if said:
                logger.error("Origenerator said its start failed: %s", said)
                raise OrigeneratorNeverCameUp(said)
            if pid and not is_process_alive(pid):
                logger.error("Origenerator (pid %d) closed itself while Fun Time waited for it", pid)
                return False
            waited = time.monotonic() - started
            if waited >= ORIGENERATOR_BOOT_BUDGET_S:
                return False
            progress.announce(ACTIVATING_ORIGENERATOR.key)
            time.sleep(ORIGENERATOR_BOOT_POLL_S)
        return True

    progress.announce(ACTIVATING_ORIGENERATOR.key)
    runner.activate_origenerator(wait_for_the_app=wait_for_the_app)
    return runner.answering.state.rfb_mode


def finish_under_the_loading_screen(
    runner: DispatchLoopRunner,
    voice_controller: VoiceController | None,
    *,
    progress: ProgressReporter,
) -> RfbMode:
    rfb_mode = activate_origenerator_under_the_loading_screen(runner, progress=progress)
    wait_for_the_satellites_origenerator_took(runner, progress=progress)
    wait_for_voice_under_the_loading_screen(voice_controller, progress=progress)
    return rfb_mode


def wait_for_the_satellites_origenerator_took(
    runner: DispatchLoopRunner, *, progress: ProgressReporter,
) -> None:
    with progress.loading_screen_kept_up():
        if not wait_for_the_satellites_drawing(
                runner.satellites_status_files(), SATELLITE_PLAY_TIMEOUT_S):
            logger.warning("A Satellite drew nothing within %.0fs of Origenerator taking it; "
                           "opening Fun Time anyway", SATELLITE_PLAY_TIMEOUT_S)


def _build_the_dispatch_loop(
    result: StartupResult,
    launch: SessionLaunch,
    *,
    ahk_cmd_file: Path,
    hud_publisher,
    env: SessionEnvironment,
) -> tuple[DispatchLoopRunner, threading.Thread]:
    manifest = launch.manifest
    rfb_shortcut = Shortcut()
    if manifest.random_faves_browser.enabled:
        rfb_shortcut = resolve_shortcut(manifest.random_faves_browser.shortcut_path)

    return DispatchLoopRunner(
        launch.bridge_config,
        SessionFiles(
            dashboard_cmd=Path(manifest.commands.dashboard_cmd_file),
            shared_state=shared_state_path(launch.state_dir),
            ahk_cmd=ahk_cmd_file,
            manifest=launch.manifest_path),
        SessionStart(
            windows=FunTimeWindows(
                pids=ChildPids(
                    main_funestra=result.main_funestra_pid,
                    portrait=result.portrait_pid,
                    landscape=result.landscape_pid,
                    dashboard=result.dashboard_pid,
                    origenerator=result.origenerator_pid,
                ),
                rfb_hwnd=result.rfb_hwnd,
                hwnds_seen_while_visible=result.hwnds_by_window,
            ),
            rfb_shortcut=rfb_shortcut,
            rfb_slideshow=rfb_slideshow_on(result.rfb_hwnd) if result.rfb_hwnd else None,
            press_and_caret_watch=PressAndCaretWatch(),
            foreground_picks=ForegroundPicks(),
            origenerator_already_open=result.origenerator_already_open,
            origenerator_showing_a_slideshow=result.origenerator_showing_a_slideshow),
        Publishing(
            dashboard_enabled=manifest.dashboard_enabled,
            hud_publisher=hud_publisher,
            secondary_rects=secondary_rects(manifest)),
        env=env,
    )


def _start_the_dispatch_loop(dispatch_runner: DispatchLoopRunner) -> threading.Thread:
    dispatch_thread = threading.Thread(target=dispatch_runner.run, daemon=True, name=THE_LOOPS_THREAD)
    dispatch_thread.start()
    logger.info("Background dispatch loop started")
    return dispatch_thread


@dataclass(frozen=True)
class SessionOver:
    exit_code: int
    why: str = ""


def _run_until_the_hotkeys_exit(
    launch: SessionLaunch,
    hotkeys: HotkeyScript,
    result: StartupResult,
    running: RunningSession,
    *,
    show_overlays: bool,
) -> SessionOver:
    state_dir = launch.state_dir
    asked = False
    closed = None
    try:
        ended = wait_for_the_session_to_end(hotkeys.proc, state_dir, parts=running.children)
        exit_code, closed = ended.exit_code, ended.closed
        asked = session_end_marker_path(state_dir).exists()
        if closed is not None:
            logger.error("The session ended because %s closed itself", closed)
        else:
            logger.info("The session ended with code %s (%s)", exit_code,
                        describe_session_end(state_dir, exit_code))
    except KeyboardInterrupt:
        logger.info("Interrupted — shutting down")
        exit_code = 1
    finally:
        _take_the_session_down(launch, hotkeys, result, running,
                               asked=asked, show_overlays=show_overlays)

    return SessionOver(exit_code, why="" if closed is None else part_closed_message(closed))


def _take_the_session_down(
    launch: SessionLaunch,
    hotkeys: HotkeyScript,
    result: StartupResult,
    running: RunningSession,
    *,
    asked: bool,
    show_overlays: bool,
) -> None:
    end_the_session(
        SessionEnding(
            state_dir=launch.state_dir, manifest=launch.manifest, controls=running.controls,
            quit_hint=CANCEL_CLOSING_FUN_TIME if show_overlays else "",
            esc_over_a_crossing=False),
        _TheDesktopsEnding(launch, hotkeys, result, running.children,
                           show_overlays=show_overlays),
        asked=asked)


_THE_WINDOWS_SHOWN_TOGETHER = (
    ("main_funestra", "main_funestra_pid"),
    ("portrait", "portrait_pid"),
    ("landscape", "landscape_pid"),
    ("dashboard", "dashboard_pid"),
)


@dataclass(frozen=True)
class _TheDesktopsEnding:
    launch: SessionLaunch
    hotkeys: HotkeyScript
    result: StartupResult
    children: dict[str, ChildProcess]
    show_overlays: bool

    @property
    def _state_dir(self) -> Path:
        return self.launch.state_dir

    @property
    def _sibling_checkouts(self) -> str:
        return self.launch.manifest.runtime.sibling_checkouts

    @contextlib.contextmanager
    def closing_screen(self, crossing: HandoffTarget | None, hint: str,
                       ) -> Iterator[ProgressReporter]:
        placeholder = self._the_browser_goes_first()
        try:
            if not self.show_overlays:
                yield NullProgress()
                return
            with closing_screen_on_the_monitors(
                    self._state_dir, sibling_checkouts=self._sibling_checkouts,
                    crossing=crossing, esc_cancels=hint) as shutdown:
                hide_them_at_once(
                    (*self._every_window_of_the_session(), placeholder.hwnd))
                yield shutdown
        finally:
            placeholder.take_it_down()

    def _the_browser_goes_first(self) -> BrowserPlaceholder:
        rfb_hwnd = self.result.rfb_hwnd
        if not rfb_hwnd:
            return _NO_PLACEHOLDER
        placeholder = (stand_unseen_over(
            screen_layout(self.launch.manifest.layout).plan.random_faves_browser,
            sibling_checkouts=self._sibling_checkouts) if self.show_overlays else _NO_PLACEHOLDER)
        _show_them_at_once((placeholder.hwnd,))
        close_window(rfb_hwnd)
        return placeholder

    def _every_window_of_the_session(self) -> tuple[int, ...]:
        hwnds = self.result.hwnds_by_window
        known = [hwnds.get(window, 0) for window, _ in _THE_WINDOWS_SHOWN_TOGETHER]
        opened_beside_them = {
            hwnd
            for _, pid_key in _THE_WINDOWS_SHOWN_TOGETHER
            if (child := self.children.get(pid_key)) is not None
            for hwnd in windows_of_process(child.pid)}
        return (*known, *sorted(opened_beside_them.difference(known)))

    def end_the_children(self, shutdown: ProgressReporter, crossing: HandoffTarget | None,
                         hint: str) -> None:
        logger.info("The session is over — shutting down child processes")
        parking = crossing is not None or esc_called_the_quit_off(self._state_dir, crossing, hint)
        sleeping = None if parking else start_daemon_thread(
            target=put_the_headset_to_sleep, args=(self._state_dir,),
            kwargs={"crossing": False}, name="headset-sleep")
        taken_over = self.result.origenerator_taken_over
        _shutdown_children(
            self.children, shutdown, state_dir=self._state_dir,
            farewell=HostedAppFarewell(
                command_file=(self.launch.bridge_config.origenerator.cmd_file
                              if parking or taken_over else None),
                keep=parking, taken_over=taken_over),
        )
        if sleeping is not None:
            sleeping.join()

    def stop_the_keys(self) -> None:
        stop_hotkey_script(self.hotkeys.proc, self.hotkeys.cmd_file)

    def last_of_all(self, crossing: HandoffTarget | None, hint: str) -> None:
        if esc_called_the_quit_off(self._state_dir, crossing, hint):
            turn_back(self._state_dir, DESKTOP, sibling_checkouts=self._sibling_checkouts,
                      wait_for_it=True)
        elif crossing is None:
            let_go_of_a_kept_origenerator(
                self._state_dir, self.launch.bridge_config.origenerator.cmd_file)

    def origenerator_stays_open(self) -> bool:
        return self.result.origenerator_taken_over


def _open_the_session(
    result: StartupResult,
    launch: SessionLaunch,
    loading_screen: RaisedLoadingScreen,
    hud_publisher: HudPublisher | None,
    preparing_voice: Future[PreparedVoice | None],
    *,
    ahk_cmd_file: Path,
    pids_file: Path,
    env: SessionEnvironment,
) -> tuple[StartupResult, RunningSession]:
    manifest = launch.manifest
    dispatch_runner = _build_the_dispatch_loop(
        result, launch, ahk_cmd_file=ahk_cmd_file, hud_publisher=hud_publisher, env=env)
    voice_controller, voice_thread = start_voice_control(
        preparing_voice.result(), dispatch_runner=dispatch_runner)

    finish = partial(finish_under_the_loading_screen, dispatch_runner, voice_controller,
                     progress=loading_screen.progress)

    if env.show_overlays:
        browser = _reveal_the_app(result, manifest=manifest, loading_screen=loading_screen,
                                  before_the_loading_screen_goes=finish, env=env)
        if browser.hwnd:
            dispatch_runner.the_browser_opened(
                browser.hwnd, slideshow=rfb_slideshow_on(browser.hwnd), tab_closer=browser.tab_closer)
            result = replace(result, rfb_hwnd=browser.hwnd)
    else:
        finish()

    children = identify_children(result)
    write_pids_file(pids_file, children)

    dispatch_thread = _start_the_dispatch_loop(dispatch_runner)
    loopback_server = _serve_loopback(manifest.loopback_port, dispatch_runner)
    return result, RunningSession(children, TheControls(
        dispatch_runner, dispatch_thread, voice_controller, voice_thread, loopback_server))


def run_session(
    *,
    manifest_path: str | Path,
    hotkeys: HotkeyScriptLaunch,
    state_dir: str | Path,
    loading_screen: RaisedLoadingScreen,
    env: SessionEnvironment = ORDINARY_SESSION,
) -> SessionOver:
    manifest_path = Path(manifest_path)
    state_dir = Path(state_dir)

    take_up_the_retired_state_file_names(state_dir)

    manifest = LaunchManifest.read(manifest_path)
    bridge_config = build_bridge_config_from_manifest(manifest)
    dashboard_enabled = manifest.dashboard_enabled
    launch = SessionLaunch(manifest_path, manifest, bridge_config, state_dir)

    log_into_the_hotkey_scripts_log(Path(manifest.runtime.windows_bridge_log_file))

    dashboard_cmd_file = Path(manifest.commands.dashboard_cmd_file)
    ahk_cmd_file = state_dir / "ahk_cmd.txt"
    pids_file = state_dir / "bridge_pids.ini"
    clear_last_sessions_leftovers(state_dir, manifest.commands,
                                  pids_file=pids_file, ahk_cmd_file=ahk_cmd_file)
    preparing_voice = in_the_background(partial(
        prepare_voice_control,
        manifest.runtime.config_path, dashboard_cmd_file=dashboard_cmd_file,
        hosted_cmd_file=bridge_config.origenerator.cmd_file,
        hosted_when_said=bridge_config.origenerator_when_said,
        ask_the_hosted_app=partial(what_it_answers_by_voice_in, manifest), state_dir=state_dir),
        thread_name="prepare-voice-control")

    progress = loading_screen.progress

    if env.integration:
        ahk_cmd_file.write_text("suspend_hotkeys", encoding="utf-8")
        logger.info("Pre-wrote suspend_hotkeys for integration test run")

    hotkey_script = HotkeyScript(
        launch_hotkey_script(ahk_exe=hotkeys.ahk_exe, script=hotkeys.script,
                             manifest_path=manifest_path, pids_file=pids_file,
                             project_dir=hotkeys.project_dir),
        ahk_cmd_file)

    hud_publisher = hud_publisher_for(manifest, dashboard_enabled=dashboard_enabled)

    logger.info("Running startup sequence")
    try:
        result = run_startup_sequence(
            manifest_path=manifest_path,
            state_dir=state_dir,
            progress=progress,
            hide_windows=env.show_overlays,
            env=env,
        )
    except StartupCancelled as cancelled:
        return _take_down_the_startup(
            StartupEnd("Startup cancelled by user", canceled=True),
            LaunchedSoFar(cancelled.launched_pids, cancelled.rfb_hwnd,
                          taken_over_origenerator(
                              launch, pid=cancelled.origenerator_pid,
                              taken_over=cancelled.origenerator_taken_over)),
            launch, loading_screen, hotkey_script)
    except FunestraDied as died:
        _take_down_the_startup(
            StartupEnd(str(died)),
            LaunchedSoFar(died.launched_pids, died.rfb_hwnd,
                          taken_over_origenerator(
                              launch, pid=died.origenerator_pid,
                              taken_over=died.origenerator_taken_over)),
            launch, loading_screen, hotkey_script)
        said = funestra_died_message(died.funestra, died.said)
        logger.error(said)
        return SessionOver(1, why=said)

    launched = [getattr(result, key) for key in _CHILD_PID_KEYS
                if not (key == "origenerator_pid" and result.origenerator_taken_over)]
    started = LaunchedSoFar(launched, result.rfb_hwnd, taken_over_origenerator(
        launch, pid=result.origenerator_pid, taken_over=result.origenerator_taken_over))

    esc_landed_after_the_last_checkpoint = progress.cancelled
    if esc_landed_after_the_last_checkpoint:
        return _take_down_the_startup(
            StartupEnd("Startup cancelled by user", canceled=True),
            started, launch, loading_screen, hotkey_script)

    logger.info(
        "Startup complete: main_funestra=%d portrait=%d landscape=%d dashboard=%d audio=%d "
        "origenerator=%d",
        result.main_funestra_pid, result.portrait_pid, result.landscape_pid,
        result.dashboard_pid, result.audio_pid, result.origenerator_pid,
    )

    try:
        result, running = _open_the_session(
            result, launch, loading_screen, hud_publisher, preparing_voice,
            ahk_cmd_file=ahk_cmd_file, pids_file=pids_file, env=env)
    except OrigeneratorNeverCameUp as never:
        _take_down_the_startup(
            StartupEnd("Origenerator never finished starting"),
            started, launch, loading_screen, hotkey_script)
        said = origenerator_never_came_up_message(never.said)
        logger.error(said)
        return SessionOver(1, why=said)
    except BaseException:
        _take_down_the_startup(
            StartupEnd("The session failed while opening"),
            started, launch, loading_screen, hotkey_script)
        raise

    return _run_until_the_hotkeys_exit(
        launch, hotkey_script, result, running, show_overlays=env.show_overlays)
