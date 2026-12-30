from __future__ import annotations

import argparse
import logging
import os
import threading
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from app_support.logging_utils import configure_logging, install_exception_logging
from app_support.pcloud.running import bring_up_pcloud
from app_support.startup_steps import log_the_start_up_to_here, timed_step
from app_support.threading_utils import start_daemon_thread
from app_support.win32 import stamp_pinned_shortcuts

from .branch_session import describe_the_session_on_the_taskbar
from .checkout_overrides import apply_this_checkouts_overrides
from .closing_on_an_error import WatchingLauncher
from .config import DEFAULT_CONFIG_PATH, load_config
from .error_window import show_fun_time_error
from .event_log import open_event_log
from .funestra_deaths import NO_ORIGENERATOR_SET_UP
from .funestra_engine import engine_missing_abort
from .headset_power import put_the_headset_to_sleep, wake_the_headset
from .live_priority import put_this_session_ahead_of_background_work
from .manifest import write_windows_bridge_manifest
from .monitor_needed import refused_over_a_missing_monitor
from .overlay_progress import STARTING_PCLOUD
from .process_identity import prepare_orchestrator_launcher
from .project_paths import HOTKEY_SCRIPT_NAME, PROJECT_DIR
from .raising_the_loading_screen import RaisedLoadingScreen, open_the_loading_screen
from .session_environment import SessionEnvironment
from .session_handoff import (
    DESKTOP,
    forget_a_request_a_crash_left_behind,
    hand_over_if_asked,
    keep_the_transition_screen,
    pending_handoff,
)
from .single_instance import (
    ANOTHER_COPY_IS_RUNNING,
    claim_the_session_or_end_the_other,
    the_one_sessions_mutex,
    watch_the_startup,
)
from .standalone_origenerator import OffTheScreen, off_the_screen_for_this_start
from .unlogged_messages import wake_the_dashboard
from .win32_taskbar import APP_USER_MODEL_ID

if TYPE_CHECKING:
    from collections.abc import Callable

    from shared_ui.startup_watch import StartupWatch

    from .overlay_progress import ProgressReporter
    from .windows_bridge_orchestrator import SessionOver


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Launch the Fun Time Windows bridge stack.")
    ap.add_argument("--config", help="Path to a JSON config file.")
    ap.add_argument("--check", action="store_true", help="Validate config and exit.")
    ap.add_argument("--no-cancel", action="store_true",
                    help="The way back from a crossing Esc called off: offer no Esc.")
    return ap


def require_file(path: Path) -> None:
    if not path.is_file():
        raise FileNotFoundError(f"Missing file: {path}")


def require_dir(path: Path) -> None:
    if not path.is_dir():
        raise FileNotFoundError(f"Missing directory: {path}")


def ensure_runtime_files(config) -> None:
    config.paths.state_dir.mkdir(parents=True, exist_ok=True)


def validate_programs(config) -> None:
    require_file(config.paths.ahk_exe)
    require_file(config.paths.python_exe)
    require_file(config.project_dir / HOTKEY_SCRIPT_NAME)
    require_file(config.project_dir / "fun_time" / "audio_companion_app.py")


def the_library_folders(config) -> list[Path]:
    return [*config.paths.main_funestra_library_dirs, *config.paths.flat_flicks_dirs,
            config.paths.genau_sounds]


def require_the_library_folders(config) -> None:
    for folder in the_library_folders(config):
        require_dir(folder)


def end_unless_the_library_answers(
    config, progress: ProgressReporter, *, log: logging.Logger, uncover: Callable[[], None],
) -> int | None:
    if not bring_up_pcloud(the_library_folders(config), log=log.info,
                           on_starting=lambda: progress.announce(STARTING_PCLOUD.key),
                           canceled=lambda: progress.cancelled):
        log.info("Startup cancelled by user while waiting for pCloud")
        uncover()
        return 0
    try:
        require_the_library_folders(config)
    except FileNotFoundError as missing:
        log.error("%s", missing)
        uncover()
        show_fun_time_error(str(missing))
        return 1
    return None


def no_origenerator_set_up(config, *, log, before_saying=lambda: None) -> bool:
    if config.paths.origenerator_dir is not None:
        return False
    log(NO_ORIGENERATOR_SET_UP)
    before_saying()
    show_fun_time_error(NO_ORIGENERATOR_SET_UP)
    return True


def _load_the_bridges_code() -> None:
    from . import windows_bridge_orchestrator  # noqa: F401, PLC0415


def start_loading_the_bridges_code() -> threading.Thread:
    return start_daemon_thread(target=_load_the_bridges_code, name="loading-the-bridges-code")


def run_windows_bridge(config, logger, env: SessionEnvironment, loading_screen: RaisedLoadingScreen) -> SessionOver:
    with timed_step(logger, "loading the bridge's code"):
        from .windows_bridge_orchestrator import HotkeyScriptLaunch, run_session  # noqa: PLC0415

    with timed_step(logger, "writing the bridge's manifest"):
        manifest_path = write_windows_bridge_manifest(
            config, dashboard_enabled=env.dashboard_enabled)
    hotkey_script = config.project_dir / HOTKEY_SCRIPT_NAME

    logger.info("Launching Python-orchestrated Windows bridge using config %s", config.config_path)

    ended = run_session(
        manifest_path=manifest_path,
        hotkeys=HotkeyScriptLaunch(
            ahk_exe=str(config.paths.ahk_exe),
            script=str(hotkey_script),
            project_dir=config.project_dir),
        state_dir=config.paths.state_dir,
        loading_screen=loading_screen,
        env=env,
    )
    logger.info("Windows bridge exited with code %s", ended.exit_code)
    return ended


def stamp_the_users_pin_outside_every_checkout() -> None:
    _log = logging.getLogger(__name__)
    for pin, refusal in stamp_pinned_shortcuts(APP_USER_MODEL_ID, ["Fun Time"]).items():
        if refusal is None:
            _log.info("Stamped AppUserModelID on %s", pin)
        else:
            _log.warning("Could not stamp AppUserModelID on %s: %s", pin, refusal)


STARTUP_MARKER_NAME = DESKTOP.ready_marker


def startup_marker_path(config, marker_name: str = STARTUP_MARKER_NAME) -> Path:
    return config.paths.state_dir / marker_name


def tell_the_hidden_launcher_startup_resolved(config, marker_name: str = STARTUP_MARKER_NAME) -> bool:
    marker = startup_marker_path(config, marker_name)
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("ready\n", encoding="utf-8")
    except OSError:
        logging.getLogger(__name__).warning(
            "Could not write startup marker %s", marker, exc_info=True
        )
        return False
    return True


def set_up_logging(config) -> logging.Logger:
    logger = configure_logging(
        "fun_time.orchestrator", config.log_file("orchestrator"), console=True)
    install_exception_logging(logger)
    the_headsets_runtime = logging.getLogger("fun_time_vr")
    the_headsets_runtime.setLevel(logging.INFO)
    the_headsets_runtime.propagate = False
    for handler in logger.handlers:
        the_headsets_runtime.addHandler(handler)
    return logger


def _end_before_the_session(config, logger: logging.Logger, loading_screen: RaisedLoadingScreen,
                            launcher: WatchingLauncher) -> int | None:
    loading_screen.progress.announce("engine")
    with timed_step(logger, "checking the video engine"):
        engine_missing = engine_missing_abort(config, log=logger.error,
                                              uncover=loading_screen.take_it_down)
    launcher.stop_watching()
    if engine_missing:
        return 1
    return end_unless_the_library_answers(
        config, loading_screen.progress, log=logger, uncover=loading_screen.take_it_down)


def main(argv: list[str] | None = None) -> int:
    put_this_session_ahead_of_background_work()
    args = build_parser().parse_args(argv)
    env = SessionEnvironment.from_environ(os.environ)
    config = load_config(args.config)
    config = apply_this_checkouts_overrides(config, integration=env.integration)
    logger = set_up_logging(config)
    log_the_start_up_to_here(logger, "Fun Time")
    launcher = WatchingLauncher(partial(tell_the_hidden_launcher_startup_resolved, config))
    return launcher.or_fun_time_says_why(
        partial(_open_the_one_copy, args, env, config, logger, launcher),
        state_dir=config.paths.state_dir, log_file=config.log_file("orchestrator"), log=logger)


def _open_the_one_copy(args: argparse.Namespace, env: SessionEnvironment, config, logger: logging.Logger,
                       launcher: WatchingLauncher) -> int:
    if refused_over_a_missing_monitor(log=logger.info, before_saying=launcher.stop_watching):
        return 1
    open_origenerator = off_the_screen_for_this_start(
        config.paths.origenerator_dir, opens_fun_time=not (args.check or env.integration))

    _mutex_handle = claim_the_session_or_end_the_other(
        the_one_sessions_mutex(config), ANOTHER_COPY_IS_RUNNING, log=logger.info,
        before_asking=launcher.stop_watching)
    if _mutex_handle is None:
        return 1

    startup = watch_the_startup(logger.error)
    try:
        return _open_fun_time(args, env, config, logger, launcher, startup, open_origenerator)
    except Exception:
        startup.reached()
        raise


def _open_fun_time(args: argparse.Namespace, env: SessionEnvironment, config, logger: logging.Logger,
                   launcher: WatchingLauncher, startup: StartupWatch, open_origenerator: OffTheScreen) -> int:
    state_dir = config.paths.state_dir
    logger.info("Loaded config from %s", config.config_path)
    keep_the_transition_screen(state_dir)
    ensure_runtime_files(config)
    forget_a_request_a_crash_left_behind(state_dir)
    validate_programs(config)

    if args.check:
        require_the_library_folders(config)
        logger.info("Config validation succeeded")
        return 0

    if no_origenerator_set_up(config, log=logger.error, before_saying=startup.reached):
        launcher.stop_watching()
        return 1

    open_event_log(state_dir, after_an_announcement=partial(wake_the_dashboard, state_dir))
    start_loading_the_bridges_code()
    with timed_step(logger, "opening the loading screen"):
        loading_screen = open_the_loading_screen(
            state_dir, show_overlays=env.show_overlays,
            sibling_checkouts=config.paths.sibling_checkouts_path, cancelable=not args.no_cancel,
            open_origenerator=open_origenerator,
        )
    startup.reached()
    try:
        if config.config_path == DEFAULT_CONFIG_PATH:
            stamp_the_users_pin_outside_every_checkout()
        describe_the_session_on_the_taskbar(PROJECT_DIR)

        ended = _end_before_the_session(config, logger, loading_screen, launcher)
        if ended is not None:
            return ended
        with timed_step(logger, "naming the orchestrator's process"):
            prepare_orchestrator_launcher()
        wake_the_headset(state_dir, integration=env.integration)
        ended = run_windows_bridge(config, logger, env, loading_screen)
    except BaseException:
        loading_screen.take_it_down()
        put_the_headset_to_sleep(state_dir, crossing=False)
        raise
    put_the_headset_to_sleep(state_dir, crossing=pending_handoff(state_dir) is not None)
    if ended.why:
        show_fun_time_error(ended.why)
    hand_over_if_asked(config, logger)
    return ended.exit_code


if __name__ == "__main__":
    raise SystemExit(main())

