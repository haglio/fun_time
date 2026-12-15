from __future__ import annotations

import configparser
import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

from app_support.startup_steps import timed_step
from funestra.main_hud import kino_shows
from funestra.modes import MainMode

from . import preview_marker
from .fun_time_funestras import FunTimeFunestra
from .funestra_deaths import (
    LaunchedFunestra,
    logs_as_they_stand,
    raise_if_a_funestra_died,
)
from .funestra_status import (
    read_genau_status,
    read_main_funestra_status,
)
from .hosted_origenerator import HostedApp, bring_up_the_hosted_app
from .loading_screen import WINDOW_TITLE as LOADING_SCREEN_TITLE
from .manifest import LaunchManifest
from .mode_plan import STARTUP_MAIN_MODE
from .origenerator_loading import the_loading_feed
from .overlay_progress import NullProgress, ProgressReporter, StartupCancelled, StartupStopped
from .runtime_flow import write_flag_file
from .satellite_control import SatelliteStatus, read_satellite_status
from .satellite_launch import SatelliteLaunch, satellite_feed
from .session_environment import ORDINARY_SESSION, SessionEnvironment
from .session_resume import drop_what_the_last_session_drew
from .shared_state import BridgeState, read_shared_state, shared_state_path
from .sound_wake import tell_the_sound
from .watched_start import watched
from .win32 import (
    find_window_by_title,
    move_window,
    place_window,
    restore_window,
    set_always_on_top,
    wait_for_window_by_title,
)
from .window_layout import (
    ScreenLayout,
    WindowLayoutPlan,
    WindowRect,
    compute_main_media_rect,
    screen_layout,
)
from .window_names import MANAGED_WINDOWS, name_in_the_record, window_is_topmost
from .windows_bridge_startup import (
    SATELLITE_LANDSCAPE_TITLE,
    SATELLITE_PORTRAIT_TITLE,
    GenauStart,
    launch_main_funestra,
    launch_ui_companions,
    start_core_session,
)

logger = logging.getLogger(__name__)

WINDOW_RESOLVE_CEILING_UNDER_LOAD_S = 15.0

MAIN_FUNESTRA_LOAD_TIMEOUT_S = 40.0


@dataclass(frozen=True)
class StartupResult:
    main_funestra_pid: int
    portrait_pid: int
    landscape_pid: int
    dashboard_pid: int
    audio_pid: int
    origenerator_pid: int = 0
    origenerator_taken_over: bool = False
    origenerator_already_open: bool = False
    main_mode: MainMode = STARTUP_MAIN_MODE
    hwnds_by_window: dict[str, int] = field(default_factory=dict)


def _read_result_pids(result_file: str | Path) -> dict[str, int]:
    parser = configparser.ConfigParser()
    parser.optionxform = str
    parser.read(str(result_file), encoding="utf-8")
    return {key: int(value) for key, value in parser["result"].items()}


def _build_unique_result_path(state_dir: Path, prefix: str) -> Path:
    return state_dir / f"{prefix}_{int(time.monotonic() * 1000)}.ini"


@dataclass(frozen=True)
class StartupWindows:
    portrait_hwnd: int
    landscape_hwnd: int
    main_funestra_hwnd: int
    dashboard_hwnd: int = 0

    def by_name(self) -> dict[str, int]:
        return {
            "portrait": self.portrait_hwnd,
            "landscape": self.landscape_hwnd,
            "main_funestra": self.main_funestra_hwnd,
            "dashboard": self.dashboard_hwnd,
        }


def apply_topmost_bands(hwnds_by_window: dict[str, int], *, beneath: int = 0,
                        core_shows: bool = False) -> None:
    for window_name in MANAGED_WINDOWS:
        hwnd = hwnds_by_window.get(window_name, 0)
        if hwnd:
            name_in_the_record(window_name, hwnd)
            set_always_on_top(hwnd, window_is_topmost(window_name, core_shows=core_shows),
                              under=beneath)


def apply_startup_window_state(
    windows: StartupWindows,
    *,
    beneath: int = 0,
) -> dict[str, int]:
    hwnds_by_window = windows.by_name()
    apply_topmost_bands(hwnds_by_window, beneath=beneath)
    return hwnds_by_window


@dataclass
class _LaunchedChildren:
    pids: list[int] = field(default_factory=list)
    funestras: list[LaunchedFunestra] = field(default_factory=list)
    dashboard_pid: int = 0
    origenerator_pid: int = 0
    origenerator_taken_over: bool = False
    origenerator_already_open: bool = False

    def hosts(self, app: HostedApp) -> int:
        self.origenerator_pid = app.pid
        self.origenerator_already_open = app.already_open
        self.origenerator_taken_over = app.taken_over
        if not app.taken_over:
            self.pids.append(app.pid)
        return app.pid


def release_the_funestras(m: LaunchManifest, main_mode: MainMode) -> None:
    kinos_video_stays_held_under_genau = not kino_shows(main_mode)
    write_flag_file(m.commands.main_funestra_paused_file, kinos_video_stays_held_under_genau)
    for flag_file in (m.commands.genau_paused_file, m.commands.audio_paused_file):
        write_flag_file(flag_file, False)
    tell_the_sound(m.commands.state_dir)


def run_startup_sequence(
    *,
    manifest_path: str | Path,
    state_dir: str | Path,
    progress: ProgressReporter | None = None,
    hide_windows: bool = False,
    env: SessionEnvironment = ORDINARY_SESSION,
) -> StartupResult:
    if progress is None:
        progress = NullProgress()

    launched = _LaunchedChildren()
    try:
        return watched(partial(
            _run_startup_phases,
            _StartupRequest(Path(manifest_path), Path(state_dir), hide_windows, env),
            progress, launched), progress)
    except StartupStopped as stopped:
        stopped.launched_pids = launched.pids
        stopped.origenerator_taken_over = launched.origenerator_taken_over
        stopped.origenerator_pid = launched.origenerator_pid
        raise


@dataclass(frozen=True)
class _StartupRequest:
    manifest_path: Path
    state_dir: Path
    hide_windows: bool
    env: SessionEnvironment


@dataclass(frozen=True)
class _CoreSession:
    main_mode: MainMode
    portrait_pid: int
    landscape_pid: int
    main_funestra_pid: int
    origenerator_pid: int
    origenerator_taken_over: bool
    origenerator_already_open: bool
    main_funestra_status_file: Path


def _log_for_a_funestra_pythonw_gives_no_console(state_dir: Path, funestra: str) -> Path:
    return state_dir / f"{funestra}.log"


def _plan_the_layout(m: LaunchManifest) -> ScreenLayout:
    return screen_layout(m.layout)


def _launch_the_satellites(
    m: LaunchManifest,
    *,
    plan: WindowLayoutPlan,
    state_dir: Path,
    launched: _LaunchedChildren,
) -> tuple[str, int, int]:
    core_result_file = _build_unique_result_path(state_dir, "core_session")

    def _launch(funestra: FunTimeFunestra, rect):
        feed = satellite_feed(m, funestra, state_dir)
        return SatelliteLaunch(
            funestra=funestra,
            channels=feed.channels,
            log_file=_log_for_a_funestra_pythonw_gives_no_console(
                state_dir, f"{funestra.label}_satellite"),
            rect=rect,
        )

    portrait_launch = _launch(FunTimeFunestra.PORTRAIT, plan.portrait)
    landscape_launch = _launch(FunTimeFunestra.LANDSCAPE, plan.landscape)
    portrait_logs = logs_as_they_stand(portrait_launch.log_file)
    landscape_logs = logs_as_they_stand(landscape_launch.log_file)
    main_mode = start_core_session(
        m,
        portrait=portrait_launch,
        landscape=landscape_launch,
        state_dir=state_dir,
        result_file=str(core_result_file),
    )
    core_pids = _read_result_pids(core_result_file)
    portrait_pid = core_pids["portrait_pid"]
    landscape_pid = core_pids["landscape_pid"]
    launched.pids.extend([portrait_pid, landscape_pid])
    launched.funestras.extend([
        LaunchedFunestra("the Portrait Funestra", portrait_pid, portrait_logs),
        LaunchedFunestra("the Landscape Funestra", landscape_pid, landscape_logs),
    ])
    logger.info(
        "Core session launched: portrait=%d landscape=%d",
        portrait_pid, landscape_pid,
    )
    return main_mode, portrait_pid, landscape_pid


def _launch_the_main_funestra(
    m: LaunchManifest,
    *,
    layout: ScreenLayout,
    state_dir: Path,
    launched: _LaunchedChildren,
) -> tuple[int, Path]:
    main_media_rect = compute_main_media_rect(
        secondary_monitor=layout.secondary_monitor, layout_config=layout.config,
    )
    genau_flick = read_genau_status(Path(m.commands.genau_status_file)).flick
    state = read_shared_state(shared_state_path(state_dir)) or BridgeState()
    main_funestra_status_file = Path(m.commands.main_funestra_status_file)
    drop_what_the_last_session_drew([main_funestra_status_file])
    main_funestra_log = _log_for_a_funestra_pythonw_gives_no_console(state_dir, "main_funestra")
    main_funestra_logs = logs_as_they_stand(main_funestra_log)
    main_funestra_pid = launch_main_funestra(
        m,
        state_dir=state_dir,
        log_file=main_funestra_log,
        rect=main_media_rect,
        genau=GenauStart(
            start_flick=genau_flick,
            latest=state.genau_latest,
            favorites=state.genau_favorites_filter,
            enhanced=state.genau_enhanced_filter,
            geometries=(state.genau_plays_portrait, state.genau_plays_landscape),
            shapes=(state.genau_plays_flat, state.genau_plays_vr),
        ),
    )
    launched.pids.append(main_funestra_pid)
    launched.funestras.append(LaunchedFunestra("the Main Funestra", main_funestra_pid, main_funestra_logs))
    return main_funestra_pid, main_funestra_status_file


def _start_the_hosted_apps_long_boot(
    m: LaunchManifest,
    *,
    plan: WindowLayoutPlan,
    sibling_checkouts: str,
    launched: _LaunchedChildren,
) -> int:
    app = bring_up_the_hosted_app(m, plan=plan, sibling_checkouts=sibling_checkouts,
                                  loading_port=the_loading_feed().port)
    return launched.hosts(app)


def _launch_core_media(
    m: LaunchManifest,
    *,
    layout: ScreenLayout,
    state_dir: Path,
    launched: _LaunchedChildren,
) -> _CoreSession:
    with timed_step(logger, "starting Origenerator"):
        origenerator_pid = _start_the_hosted_apps_long_boot(
            m, plan=layout.plan, sibling_checkouts=m.runtime.sibling_checkouts, launched=launched)
    with timed_step(logger, "launching the satellites"):
        main_mode, portrait_pid, landscape_pid = _launch_the_satellites(
            m, plan=layout.plan, state_dir=state_dir, launched=launched)
    with timed_step(logger, "launching the Main Funestra"):
        main_funestra_pid, main_funestra_status_file = _launch_the_main_funestra(
            m, layout=layout, state_dir=state_dir, launched=launched)

    return _CoreSession(
        main_mode=main_mode,
        portrait_pid=portrait_pid,
        landscape_pid=landscape_pid,
        main_funestra_pid=main_funestra_pid,
        origenerator_pid=origenerator_pid,
        origenerator_taken_over=launched.origenerator_taken_over,
        origenerator_already_open=launched.origenerator_already_open,
        main_funestra_status_file=main_funestra_status_file,
    )


_UNPROVEN_BANDING_DELAY_S = 1.2


def _the_dashboard_hidden_under_the_loading_screen(dashboard_pid: int) -> int:
    if not dashboard_pid:
        return 0
    return wait_for_window_by_title(
        preview_marker.app_title(preview_marker.shown_as()),
        timeout_s=WINDOW_RESOLVE_CEILING_UNDER_LOAD_S, exact=True, include_hidden=True,
        opened_by=dashboard_pid,
    )


def _position_windows_now(
    plan: WindowLayoutPlan, *, core: _CoreSession, env: SessionEnvironment,
) -> dict[str, int]:
    activate = not env.integration
    portrait_hwnd, landscape_hwnd = _resolve_satellite_hwnds(core.portrait_pid, core.landscape_pid)
    _move_window_to(portrait_hwnd, plan.portrait, "portrait satellite", activate=activate)
    _move_window_to(landscape_hwnd, plan.landscape, "landscape satellite", activate=activate)
    logger.info("Core windows positioned")

    hwnds_by_window = apply_startup_window_state(StartupWindows(
        portrait_hwnd=portrait_hwnd,
        landscape_hwnd=landscape_hwnd,
        main_funestra_hwnd=_the_main_funestras_window(core.main_funestra_pid),
    ))
    show_once_ready(hwnds_by_window.get("main_funestra", 0))
    logger.info("Startup window state applied")
    return hwnds_by_window


def _launch_the_companions(
    m: LaunchManifest,
    *,
    plan: WindowLayoutPlan,
    state_dir: Path,
    manifest_path: Path,
    launched: _LaunchedChildren,
) -> dict[str, int]:
    time.sleep(_UNPROVEN_BANDING_DELAY_S)
    ui_result_file = _build_unique_result_path(state_dir, "ui_companions")
    launch_ui_companions(
        m,
        plan=plan,
        manifest_path=manifest_path,
        dashboard_log_file=state_dir / "dashboard.log",
        result_file=str(ui_result_file),
    )
    ui_pids = _read_result_pids(ui_result_file)
    launched.pids.extend([ui_pids["dashboard_pid"], ui_pids["audio_pid"]])
    launched.dashboard_pid = ui_pids["dashboard_pid"]
    return ui_pids


def _wait_for_the_main_funestra_to_be_drawing(
    *,
    main_funestra_status_file: Path,
    progress: ProgressReporter,
    funestras: list[LaunchedFunestra] = (),
) -> None:
    if not _wait_for_main_funestra_loaded(main_funestra_status_file, progress, funestras=funestras):
        logger.warning(
            "the Main Funestra reported no video within %.0fs; revealing over whatever it "
            "still has on screen", MAIN_FUNESTRA_LOAD_TIMEOUT_S,
        )


def _place_the_windows_under_the_loading_screen(
    *,
    plan: WindowLayoutPlan,
    portrait_hwnd: int,
    landscape_hwnd: int,
    main_funestra_pid: int,
    dashboard_pid: int,
) -> dict[str, int]:
    _place_unseen(portrait_hwnd, plan.portrait, "portrait satellite")
    _place_unseen(landscape_hwnd, plan.landscape, "landscape satellite")
    logger.info("Core windows positioned, each to show once it draws")

    hwnds_by_window = StartupWindows(
        portrait_hwnd=portrait_hwnd,
        landscape_hwnd=landscape_hwnd,
        main_funestra_hwnd=_the_main_funestras_window(main_funestra_pid),
        dashboard_hwnd=_the_dashboard_hidden_under_the_loading_screen(dashboard_pid),
    ).by_name()
    logger.info("Startup windows resolved (bands deferred past the overlay)")
    return hwnds_by_window


def _settle_the_app_under_the_loading_screen(
    *,
    core: _CoreSession,
    plan: WindowLayoutPlan,
    launched: _LaunchedChildren,
    progress: ProgressReporter,
) -> dict[str, int]:
    progress.advance("funestras")
    portrait_hwnd, landscape_hwnd = _resolve_satellite_hwnds(
        core.portrait_pid, core.landscape_pid)
    _wait_for_the_main_funestra_to_be_drawing(
        main_funestra_status_file=core.main_funestra_status_file, progress=progress,
        funestras=launched.funestras)

    progress.advance("windows")
    return _place_the_windows_under_the_loading_screen(
        plan=plan,
        portrait_hwnd=portrait_hwnd,
        landscape_hwnd=landscape_hwnd,
        main_funestra_pid=core.main_funestra_pid,
        dashboard_pid=launched.dashboard_pid,
    )


def _run_startup_phases(
    request: _StartupRequest,
    progress: ProgressReporter,
    launched: _LaunchedChildren,
) -> StartupResult:
    manifest_path, state_dir = request.manifest_path, request.state_dir
    hide_windows, env = request.hide_windows, request.env
    state_dir.mkdir(parents=True, exist_ok=True)
    m = LaunchManifest.read(manifest_path)
    layout = _plan_the_layout(m)
    plan = layout.plan

    progress.advance("services")
    core = _launch_core_media(m, layout=layout, state_dir=state_dir, launched=launched)

    raise_if_a_funestra_died(launched.funestras)

    hwnds_by_window: dict[str, int] = {}
    if not hide_windows:
        with timed_step(logger, "placing the windows"):
            hwnds_by_window = _position_windows_now(plan, core=core, env=env)

    progress.advance("companions")
    with timed_step(logger, "launching the dashboard and the sound companion"):
        ui_pids = _launch_the_companions(
            m, plan=plan, state_dir=state_dir, manifest_path=manifest_path, launched=launched)

    raise_if_a_funestra_died(launched.funestras)

    if hide_windows:
        with timed_step(logger, "waiting for the windows under the loading screen"):
            hwnds_by_window = _settle_the_app_under_the_loading_screen(
                core=core, plan=plan, launched=launched, progress=progress)

    raise_if_a_funestra_died(launched.funestras)

    no_loading_screen_hides_the_videos_opening_seconds = not hide_windows
    if no_loading_screen_hides_the_videos_opening_seconds:
        release_the_funestras(m, core.main_mode)

    return StartupResult(
        main_funestra_pid=core.main_funestra_pid,
        portrait_pid=core.portrait_pid,
        landscape_pid=core.landscape_pid,
        dashboard_pid=ui_pids["dashboard_pid"],
        audio_pid=ui_pids["audio_pid"],
        origenerator_pid=core.origenerator_pid,
        origenerator_taken_over=core.origenerator_taken_over,
        origenerator_already_open=core.origenerator_already_open,
        main_mode=core.main_mode,
        hwnds_by_window=hwnds_by_window,
    )


def _move_window_to(hwnd: int, rect: WindowRect, label: str, *, activate: bool = True) -> None:
    if hwnd:
        move_window(hwnd, rect, activate=activate)
        logger.info("Positioned %s (hwnd=%d) at %d,%d %dx%d",
                     label, hwnd, rect.x, rect.y, rect.width, rect.height)
    else:
        logger.warning("Could not find window for %s", label)


def _place_unseen(hwnd: int, rect: WindowRect, label: str) -> None:
    if hwnd:
        place_window(hwnd, *rect)
        logger.info("Placed %s (hwnd=%d) at %d,%d %dx%d", label, hwnd, *rect)
    else:
        logger.warning("Could not find window for %s", label)


def show_once_ready(hwnd: int) -> None:
    if not hwnd:
        return
    set_always_on_top(hwnd, True, under=find_window_by_title(LOADING_SCREEN_TITLE, exact=True))
    restore_window(hwnd, activate=False)


def _a_window_not_yet_shown(title: str, *, opened_by: int) -> int:
    return wait_for_window_by_title(title, timeout_s=WINDOW_RESOLVE_CEILING_UNDER_LOAD_S, exact=True,
                                    include_hidden=True, opened_by=opened_by)


def _the_main_funestras_window(pid: int) -> int:
    return _a_window_not_yet_shown("Main Funestra", opened_by=pid)


def _resolve_satellite_hwnds(portrait_pid: int, landscape_pid: int) -> tuple[int, int]:
    return (_a_window_not_yet_shown(SATELLITE_PORTRAIT_TITLE, opened_by=portrait_pid),
            _a_window_not_yet_shown(SATELLITE_LANDSCAPE_TITLE, opened_by=landscape_pid))


SATELLITE_PLAY_TIMEOUT_S = 25.0
_PLAY_POLL_S = 0.1


def wait_for_the_satellites_drawing(status_files: Sequence[Path], timeout_s: float) -> bool:
    files = [Path(path) for path in status_files]
    for _ in _polls_counted_rather_than_clocked(timeout_s):
        if all(_is_drawing(read_satellite_status(path)) for path in files):
            return True
        time.sleep(_PLAY_POLL_S)
    return False


def _is_drawing(status: SatelliteStatus) -> bool:
    return status.image or status.position_ms > 0


def _polls_counted_rather_than_clocked(timeout_s: float) -> range:
    return range(max(1, int(timeout_s / _PLAY_POLL_S)))


def _wait_for_main_funestra_loaded(
    status_file: Path,
    progress: ProgressReporter,
    timeout_s: float = MAIN_FUNESTRA_LOAD_TIMEOUT_S,
    *,
    funestras: list[LaunchedFunestra] = (),
) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if progress.cancelled:
            raise StartupCancelled()
        raise_if_a_funestra_died(funestras)
        if _is_past_the_loading_screen_its_window_opens_on(status_file):
            return True
        time.sleep(0.1)
    return False


def _is_past_the_loading_screen_its_window_opens_on(status_file: Path) -> bool:
    return bool(read_main_funestra_status(status_file).video)
