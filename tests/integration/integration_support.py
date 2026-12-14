from __future__ import annotations

import configparser
import contextlib
import dataclasses
import functools
import json
import logging
import os
import queue
import random
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from datetime import datetime
from pathlib import Path
from unittest import mock

import pytest
from app_support import haglio_settings, kino_folder, library_layout, library_plays
from app_support.flick_folder import flat_flicks_in, flicks_folder_in, vr_flicks_in
from app_support.osr2_device import Osr2Mode
from app_support.osr2_slot import Osr2Slot
from app_support.processes import kill_process_tree
from app_support.siblings import primary_checkout_of
from app_support.subprocess_utils import hidden_subprocess_kwargs
from app_support.testing import a_broker_says
from app_support.threading_utils import start_daemon_thread
from funestra.flick_folder import SUPPORTED_VIDEO_EXTS
from funestra.genau_settings import GenauSettings
from funestra.playlist import PlaylistItem

from fun_time.branch_session import _apply_sibling_checkouts_override, as_a_filename
from fun_time.checkout_overrides import STATE_DIRNAME
from fun_time.config import (
    DEFAULT_CONFIG_PATH,
    PROJECT_DIR,
    SIBLING_CHECKOUTS_KEY,
    PathsConfig,
    load_config,
)
from fun_time.dashboard_app import write_dashboard_command as press_as_the_dashboard_does
from fun_time.event_log import EventRecord, event_log_path, is_announcement, read_events
from fun_time.fun_time_funestras import FunTimeFunestra
from fun_time.funestra_status import (
    MainFunestraStatus,
    read_main_funestra_status,
)
from fun_time.loopback_server import LOOPBACK_PORT
from fun_time.media_metadata import is_favorite, mark_favorite
from fun_time.modes import (
    build_mirrored_funscript_path,
    matching_funscript,
)
from fun_time.monitors import MonitorRect
from fun_time.process_identity import NAMER
from fun_time.process_sweep import Running, processes_matching
from fun_time.win32 import find_window_by_title
from fun_time.win32_process import (
    command_line_of,
    get_process_image_name,
    is_process_alive,
)
from fun_time.windows_bridge_orchestrator import ChildProcess, kill_recorded_child
from main_funestra.library import collapse_playlist_versions
from tests.made_up_genau import (
    SETTINGS_NAME,
    genau_audio_beside,
    made_up_genau,
    settings_of_a_reorganized_library,
    write_settings_naming_genau,
)
from tests.scratch import remove_scratch

from . import run_clock
from .hidden_desktop import (
    HIDDEN_DESKTOP_NAME,
    current_desktop_name,
    pids_with_window_on_current_desktop,
)
from .kept_copies import KEPT_AT_MOST, STALL_S, DriveStoppedAnswering, KeptCopies
from .line_record import KEPT_FOR, forget_what_was_kept_before, this_run
from .run_clock import Budget, finished_within
from .stand_in_origenerator import host_the_stand_in, write_stand_in_checkout


def read_recorded_children(state_dir: Path) -> dict[str, ChildProcess]:
    pids_file = state_dir / "bridge_pids.ini"
    parser = configparser.ConfigParser()
    parser.optionxform = str
    parser.read(str(pids_file), encoding="utf-8")
    if "pids" not in parser or "created_at" not in parser:
        return {}
    created_at = parser["created_at"]
    return {
        role: ChildProcess(pid=int(pid), created_at=int(created_at[role]))
        for role, pid in parser["pids"].items()
    }


_GAP_THAT_LETS_THE_FUNESTRAS_REPLACE_LAND_S = 0.01


def _is_the_empty_record_a_read_inside_the_replace_gets(status) -> bool:
    return status == type(status)()


def published_status(read, path: Path, *, budget_s: float = 2.0,
                     now=run_clock.now, sleep=time.sleep):
    deadline = now() + budget_s
    status = read(path)
    while _is_the_empty_record_a_read_inside_the_replace_gets(status) and now() < deadline:
        sleep(_GAP_THAT_LETS_THE_FUNESTRAS_REPLACE_LAND_S)
        status = read(path)
    return status

class _PositionHeldStill:
    def __init__(self, read, path: Path) -> None:
        self._read, self._path = read, path
        self._last: int | None = None

    def __call__(self) -> tuple[int] | None:
        position = published_status(self._read, self._path).position_ms
        held, self._last = position == self._last, position
        return (position,) if held else None


def paused_position(read, path: Path, *, watch=None) -> int:
    held = (watch or seen_within)(_PositionHeldStill(read, path), seconds=_A_PLAYING_VIDEO_HAS_SHOWN_IT_BY_S,
                                  every_s=_LONGER_THAN_MPV_TAKES_TO_SHOW_ITS_LAST_FRAME_AFTER_A_PAUSE_S)
    if not held:
        raise AssertionError(f"paused satellite kept playing (never held still for "
                             f"{_LONGER_THAN_MPV_TAKES_TO_SHOW_ITS_LAST_FRAME_AFTER_A_PAUSE_S}s)")
    return held[0]


_LONGER_THAN_MPV_TAKES_TO_SHOW_ITS_LAST_FRAME_AFTER_A_PAUSE_S = 0.5
_A_PLAYING_VIDEO_HAS_SHOWN_IT_BY_S = 10.0


INTEGRATION_CONFIG_NAME = "fun_time_integration_config.json"
MACHINES_SETTINGS_ENV = "FUN_TIME_THE_MACHINES_HAGLIO_SETTINGS"
_MACHINES_OWN_PORTS = frozenset({50555, 50556, 50558, LOOPBACK_PORT})


# The images the apps a session leaves actually run as: the two
# satellites, the Main Funestra/Genau/the audio companion/the dashboard (each under its own
# ``FunTime-*`` copy of pythonw, or under plain pythonw where that copy could not
# be made), and the AHK hotkey shell.  python.exe is deliberately absent — pytest
# and the orchestrator both run as python.exe, and a reap that kills a pytest
# takes down a whole integration run (this one, or one queued after it) with no
# output at all.  The set is an allow-list on purpose: an image a run never launches is
# never swept, so a third-party app of the user's is never at risk — and the
# ``FunTime-`` prefix widens it only to images this repo creates by name, which
# is a narrower promise than "pythonw" already was.
_APP_IMAGE_NAMES = frozenset({"pythonw.exe", "autohotkey64.exe"})


def _is_leftover_app(pid: int) -> bool:
    image = get_process_image_name(pid)
    if image is None:
        return False
    name = Path(image).name
    return name.lower() in _APP_IMAGE_NAMES or NAMER.owns_exe_name(name)


def _kill_every_app_left_on_the_desktop_all_runs_share() -> None:
    if current_desktop_name() != HIDDEN_DESKTOP_NAME:
        return
    for orchestrator in _orchestrators_of_integration_runs():
        kill_process_tree(orchestrator.pid)
    window_pids = pids_with_window_on_current_desktop()
    for pid in window_pids:
        if _is_leftover_app(pid):
            kill_process_tree(pid)
    _kill_leftover_hosted_apps(window_pids)


def _orchestrators_of_integration_runs() -> list[Running]:
    return processes_matching(
        r"^pythonw?\.exe$", rf"fun_time\.orchestrator .*{re.escape(INTEGRATION_CONFIG_NAME)}")


def _kill_leftover_hosted_apps(window_pids) -> None:
    for pid in sorted(set(window_pids)):
        if re.search(r"-m +origenerator", command_line_of(pid) or "", re.IGNORECASE):
            kill_process_tree(pid)


QUIT_BUDGET_S = 60.0
START_BUDGET_S = 120.0
WITH_THE_DASHBOARD = {"FUN_TIME_DISABLE_DASHBOARD": "0"}

STARTUP_FINISHED = "Session up; startup hold released"
STARTUP_STOPPED = "Fun Time stopped starting up"

CHILDREN_GONE_TIMEOUT_S = 20.0

COMMAND_BUDGET_S = 120.0

# Windows leaves a monitor that is asleep out of the ones it lists.
SESSION_MONITORS = (MonitorRect(0, 0, 2280, 720), MonitorRect(2280, 0, 720, 1440))


def seen_within(look, *, seconds: float, every_s: float = 0.2):
    return seen_before(look, Budget(seconds), every_s=every_s)


def seen_before(look, budget: Budget, *, every_s: float = 0.2):
    while not (seen := look()) and not budget.expired():
        time.sleep(every_s)
    return seen


def let_seconds_pass(seconds: float) -> None:
    seen_within(lambda: None, seconds=seconds, every_s=0.05)


def wait_for(predicate, *, desc: str, timeout: float = COMMAND_BUDGET_S,
             explain: Callable[[], str] | None = None):
    if last := seen_within(predicate, seconds=timeout):
        return last
    raise AssertionError(f"Timed out waiting for {desc} (last={last!r})"
                         + ("" if explain is None else f"\n{explain()}"))


def await_window(title: str, timeout: float, *, exact: bool = False) -> int:
    return seen_within(lambda: find_window_by_title(title, exact=exact), seconds=timeout)


def ended_within(process: subprocess.Popen, seconds: float) -> bool:
    return seen_within(lambda: process.poll() is not None, seconds=seconds)


def joined_within(thread: threading.Thread, seconds: float) -> bool:
    return seen_within(lambda: not thread.is_alive(), seconds=seconds)


def run_within(argv: list[str], seconds: float, *, check: bool = False,
               capture_output: bool = False, **popen) -> subprocess.CompletedProcess:
    if capture_output:
        popen.update(stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    process = subprocess.Popen(argv, **popen)
    budget = Budget(seconds)
    while True:
        try:
            out, err = process.communicate(timeout=min(1.0, budget.left()))
            break
        except subprocess.TimeoutExpired:
            if budget.expired():
                process.kill()
                process.communicate()
                raise subprocess.TimeoutExpired(argv, seconds) from None
    done = subprocess.CompletedProcess(argv, process.returncode, out, err)
    if check:
        done.check_returncode()
    return done


def video_of_a_test_pattern(video: Path, *, size: str, seconds: float, rate: int = 30) -> Path:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.fail("ffmpeg is what makes this test's clips, and it is not on PATH")
    run_within([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size={size}:rate={rate}",
                "-t", str(seconds), "-c:v", "h264_mf", "-pix_fmt", "yuv420p", str(video)],
               60.0, check=True, **hidden_subprocess_kwargs())
    return video


def _holding(needle: str, text: str) -> str:
    return text if needle in text else ""


def published_ago(status_file: Path, now: float) -> str:
    try:
        return f"{now - status_file.stat().st_mtime:.0f}s ago"
    except OSError:
        return "never"


def settings_of_the_run_at(config_path: Path) -> Path:
    return config_path.parent / SETTINGS_NAME


@contextlib.contextmanager
def on_the_runs_settings(config_path: Path) -> Iterator[None]:
    with mock.patch.dict(os.environ, {haglio_settings.SETTINGS_ENV: str(settings_of_the_run_at(config_path))}):
        yield


def load_integration_config(config_path: Path):
    with on_the_runs_settings(config_path):
        return load_config(config_path)


class FunTimeIntegrationSession:
    def __init__(self, config_path: Path):
        self.config = load_integration_config(config_path)
        self._proc: subprocess.Popen[str] | None = None
        self._log_pos = 0

    @property
    def windows_bridge_log(self) -> Path:
        return self.config.log_file("windows_bridge")

    @property
    def orchestrator_log(self) -> Path:
        return self.config.log_file("orchestrator")

    @property
    def dashboard_cmd_file(self) -> Path:
        return self.config.paths.state_dir / "dashboard_cmd.txt"

    @property
    def broker_mode_file(self) -> Path:
        return self.config.broker_mode_file


    @property
    def kinos_trash(self) -> Path:
        with on_the_runs_settings(self.config.config_path):
            return kino_folder.trash_folder_in(kino_folder.kino_dir())

    def read_main_funestra_status(self) -> MainFunestraStatus:
        return published_status(read_main_funestra_status, self.config.main_funestra.status_file)

    def read_child_pids(self) -> dict[str, int]:
        return {key: child.pid for key, child in self.read_child_processes().items()}

    def read_child_processes(self) -> dict[str, ChildProcess]:
        return read_recorded_children(self.config.paths.state_dir)

    def quit_gracefully(self, timeout: float = QUIT_BUDGET_S) -> int:
        if not self._proc or self._proc.poll() is not None:
            raise RuntimeError("Orchestrator is not running")
        ahk_cmd = self.config.paths.state_dir / "ahk_cmd.txt"
        budget = Budget(timeout)
        while True:
            ahk_cmd.write_text("exit", encoding="utf-8")
            try:
                exit_code = self._proc.wait(timeout=min(1.0, budget.left()))
                break
            except subprocess.TimeoutExpired:
                if budget.expired():
                    raise AssertionError(
                        f"Orchestrator did not exit within {timeout:g}s after it was told to quit"
                        f"\n{self._log_tail()}"
                    ) from None
        if hasattr(self, "_stderr_fh") and self._stderr_fh:
            self._stderr_fh.close()
        return exit_code

    def start(self, wait_seconds: float = START_BUDGET_S, project_dir: Path | None = None,
              env_overrides: dict[str, str] | None = None) -> None:
        already_logged = self._launch(project_dir=project_dir, env_overrides=env_overrides)
        self._wait_for_own_log(STARTUP_FINISHED, after=already_logged, timeout=wait_seconds)
        let_seconds_pass(1.0)
        self._log_pos = self.windows_bridge_log.stat().st_size if self.windows_bridge_log.exists() else 0

    def start_one_that_stops_starting_up(self, wait_seconds: float = START_BUDGET_S,
                                         env_overrides: dict[str, str] | None = None) -> str:
        already_logged = self._launch(project_dir=None, env_overrides=env_overrides)
        self._wait_for_own_log(STARTUP_STOPPED, after=already_logged, timeout=wait_seconds)
        return self._read_windows_bridge_log()[already_logged:]

    def _launch(self, *, project_dir: Path | None, env_overrides: dict[str, str] | None) -> int:
        self._reap_leftover_runtime_processes()
        env = os.environ.copy()
        env["FUN_TIME_DISABLE_DASHBOARD"] = "1"
        env["FUN_TIME_MUTE_AUDIO"] = "1"
        env["FUN_TIME_RUN_INTEGRATION"] = "1"
        env["FUN_TIME_FAKE_MONITORS"] = ";".join(
            f"{m.x},{m.y},{m.width},{m.height}" for m in SESSION_MONITORS)
        env[haglio_settings.SETTINGS_ENV] = str(settings_of_the_run_at(self.config.config_path))
        env.update(env_overrides or {})
        self._stderr_file = self.config.paths.state_dir / "orchestrator_stderr.log"
        self._stderr_file.parent.mkdir(parents=True, exist_ok=True)
        self._stderr_fh = self._stderr_file.open("w", encoding="utf-8")
        already_logged = len(self._read_windows_bridge_log())
        self._proc = subprocess.Popen(
            [sys.executable, "-m", "fun_time.orchestrator", "--config", str(self.config.config_path)],
            cwd=project_dir or self.config.project_dir,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=self._stderr_fh,
            text=True,
        )
        return already_logged

    def _wait_for_own_log(self, needle: str, *, after: int, timeout: float) -> None:
        budget = Budget(timeout)
        if seen_before(lambda: needle in self._read_windows_bridge_log()[after:], budget):
            return
        raise AssertionError(
            f"Did not find log line containing {needle!r} from this session\n"
            f"--- waited {budget.spent()} ---\n{self._log_tail()}"
        )

    def stop(self) -> None:
        if os.environ.get("COVERAGE_PROCESS_START") and self._proc and self._proc.poll() is None:
            with contextlib.suppress(AssertionError, RuntimeError):
                self.quit_gracefully()
        self.end_as_a_crash_does()

    def end_the_orchestrator_alone(self) -> None:
        if self._proc and self._proc.poll() is None:
            self._proc.kill()
            ended_within(self._proc, 5)

    def end_as_a_crash_does(self) -> None:
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
            if not ended_within(self._proc, 5):
                self._proc.kill()
        if hasattr(self, "_stderr_fh") and self._stderr_fh:
            self._stderr_fh.close()
        self._kill_the_children_the_terminated_orchestrator_orphaned()
        self._reap_leftover_runtime_processes()

    def write_dashboard_command(self, action: str) -> None:
        press_as_the_dashboard_does(self.dashboard_cmd_file, action)

    def is_favorite(self, path: Path) -> bool:
        return is_favorite(path, self.config.regen.metadata_root)

    def messages_flashed_from_the_log(self) -> list[EventRecord]:
        records, _offset = read_events(event_log_path(self.config.paths.state_dir))
        return [record for record in records if is_announcement(record)]

    def wait_until(self, predicate, *, timeout: float = COMMAND_BUDGET_S,
                   description: str | Callable[[], str] = "condition") -> None:
        if seen_within(predicate, seconds=timeout):
            return
        described = description() if callable(description) else description
        raise AssertionError(
            f"Timed out waiting for {described}\n{self._log_tail()}"
        )

    def wait_for_log(self, needle: str, timeout: float = COMMAND_BUDGET_S) -> str:
        if text := seen_within(lambda: _holding(needle, self._read_windows_bridge_log()),
                               seconds=timeout):
            return text
        raise AssertionError(
            f"Did not find log line containing {needle!r}\n{self._log_tail()}"
        )

    def wait_for_new_log(self, needle: str, timeout: float = COMMAND_BUDGET_S) -> str:
        if chunk := seen_within(lambda: _holding(needle, self._read_windows_bridge_log_chunk()),
                                seconds=timeout):
            return chunk
        raise AssertionError(
            f"Did not find new log line containing {needle!r}\n{self._log_tail()}"
        )

    def wait_for_any_log(self, needles: list[str], timeout: float = COMMAND_BUDGET_S) -> str:
        def found() -> str:
            text = self._read_windows_bridge_log()
            return next((needle for needle in needles if needle in text), "")

        if needle := seen_within(found, seconds=timeout):
            return needle
        raise AssertionError(
            f"Did not find any log line containing one of {needles!r}\n{self._log_tail()}"
        )

    def _log_tail(self, lines: int = 30) -> str:
        parts: list[str] = [f"--- last published: {self._last_published()} ---"]
        text = self._read_windows_bridge_log()
        if text:
            tail = "\n".join(text.splitlines()[-lines:])
            parts.append(f"--- windows bridge log (last {lines}) ---\n{tail}\n--- end ---")
        else:
            parts.append("[windows bridge log is empty or missing]")
        orch_text = self._read_log_file(self.orchestrator_log)
        if orch_text:
            tail = "\n".join(orch_text.splitlines()[-lines:])
            parts.append(f"--- orchestrator log (last {lines}) ---\n{tail}\n--- end ---")
        stderr_text = self._read_log_file(getattr(self, "_stderr_file", None))
        if stderr_text:
            tail = "\n".join(stderr_text.splitlines()[-lines:])
            parts.append(f"--- stderr (last {lines}) ---\n{tail}\n--- end ---")
        return "\n".join(parts)

    def _last_published(self) -> str:
        now = time.time()
        return "; ".join(
            f"{name} {published_ago(status_file, now)}"
            for name, status_file in (
                ("Main Funestra", self.config.main_funestra.status_file),
                ("portrait", self.config.satellite(FunTimeFunestra.PORTRAIT).status_file),
                ("landscape", self.config.satellite(FunTimeFunestra.LANDSCAPE).status_file)))

    def _read_log_file(self, path: Path | None) -> str:
        if path is None or not path.exists():
            return ""
        try:
            return path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return ""

    def _read_windows_bridge_log(self) -> str:
        if not self.windows_bridge_log.exists():
            return ""
        try:
            return self.windows_bridge_log.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return ""

    def _read_windows_bridge_log_chunk(self) -> str:
        if not self.windows_bridge_log.exists():
            return ""
        try:
            with self.windows_bridge_log.open("r", encoding="utf-8", errors="ignore") as fh:
                fh.seek(self._log_pos)
                chunk = fh.read()
                self._log_pos = fh.tell()
            return chunk
        except OSError:
            return ""

    def _kill_the_children_the_terminated_orchestrator_orphaned(self) -> None:
        try:
            children = self.read_child_processes()
        except (KeyError, OSError, ValueError):
            return
        for child in children.values():
            kill_recorded_child(child)
        self._wait_for_the_children_to_be_gone(children.values())

    def _wait_for_the_children_to_be_gone(
        self, children, timeout_s: float = CHILDREN_GONE_TIMEOUT_S,
    ) -> None:
        budget = Budget(timeout_s)
        for child in children:
            if not child.pid:
                continue
            while not budget.expired() and is_process_alive(child.pid):
                time.sleep(0.2)

    def _reap_leftover_runtime_processes(self) -> None:
        _kill_every_app_left_on_the_desktop_all_runs_share()
        self._wait_for_orchestrators_to_exit()

    def _wait_for_orchestrators_to_exit(self, timeout: float = 15.0) -> None:
        budget = Budget(timeout)
        while not budget.expired():
            if not _orchestrators_of_integration_runs():
                return
            time.sleep(0.5)


def _free_port(socket_kind: int) -> int:
    while True:
        with socket.socket(socket.AF_INET, socket_kind) as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        if port not in _MACHINES_OWN_PORTS:
            return port


def _free_udp_port() -> int:
    return _free_port(socket.SOCK_DGRAM)


def _free_tcp_port() -> int:
    return _free_port(socket.SOCK_STREAM)


class TheRunsOsr2:
    def __init__(self) -> None:
        self._heard: queue.Queue[tuple[float, float, str, str]] = queue.Queue()
        self._wall: Callable[[], float] = run_clock.now
        self._timing = threading.Lock()
        self._slot = Osr2Slot(port=0, logger=logging.getLogger(__name__),
                              start_thread=start_daemon_thread)
        self._slot.write_through(self._hear)
        self._slot.start()
        self.port = self._slot.address[1]

    def reports_switched_on_to(self, session_state_dir: Path) -> None:
        a_broker_says(session_state_dir, Osr2Mode.CONTROLLED)

    def take(self) -> list[tuple[float, str, str]]:
        return [(at, sender, line) for at, _wall, sender, line in self._take_all()]

    def _hear(self, sender: str, line: str) -> None:
        with self._timing:
            self._heard.put((run_clock.now(), self._wall(), sender, line))

    def time_lines_on(self, wall: Callable[[], float]) -> None:
        with self._timing:
            self._wall = wall
            self._take_all()

    def take_on_the_wall(self) -> list[tuple[float, str, str]]:
        return [(wall, sender, line) for _at, wall, sender, line in self._take_all()]

    def _take_all(self) -> list[tuple[float, float, str, str]]:
        lines = []
        while True:
            try:
                lines.append(self._heard.get_nowait())
            except queue.Empty:
                return lines

    def close(self) -> None:
        self._slot.close()


_the_runs_osr2s: dict[int, TheRunsOsr2] = {}


def _a_slot_of_the_runs_own() -> int:
    osr2 = TheRunsOsr2()
    while osr2.port in _MACHINES_OWN_PORTS:
        osr2.close()
        osr2 = TheRunsOsr2()
    _the_runs_osr2s[osr2.port] = osr2
    return osr2.port


def the_runs_osr2(port: int) -> TheRunsOsr2:
    return _the_runs_osr2s[port]


def tcode_heard(port: int, *, seconds: float) -> list[tuple[float, str, float]]:
    osr2 = the_runs_osr2(port)
    osr2.take()
    heard: list[tuple[float, str, float]] = []
    budget = Budget(seconds)
    started = run_clock.now()
    while not budget.expired():
        lines = osr2.take()
        if not lines:
            time.sleep(0.02)
        heard += [(round(at - started, 2), sender, int(digits) / (10 ** len(digits) - 1))
                  for at, sender, line in lines for digits in re.findall(r"L0(\d+)", line)]
    return heard


def senders(heard: list[tuple[float, str, float]]) -> dict[str, tuple]:
    return {sender: (len(moves), min(at for at, _h in moves), max(at for at, _h in moves),
                     round(min(h for _at, h in moves), 2), round(max(h for _at, h in moves), 2))
            for sender in {sender for _at, sender, _h in heard}
            for moves in [[(at, h) for at, s, h in heard if s == sender]]}


def close_the_runs_osr2s() -> None:
    while _the_runs_osr2s:
        _port, osr2 = _the_runs_osr2s.popitem()
        osr2.close()


def _leave_his_audio_companion_its_port(config: dict) -> None:
    config["audio_companion"]["port"] = _free_udp_port()


def _keep_only_what_genau_reads(config: dict) -> None:
    genaus_own = {field.name for field in dataclasses.fields(GenauSettings)}
    config["genau"] = {key: value for key, value in config.get("genau", {}).items()
                       if key in genaus_own}


def _never_drive_the_osr2_he_is_using(config: dict) -> None:
    config["osr2_slot_port"] = _a_slot_of_the_runs_own()


def _leave_his_userscript_and_tab_pages_their_loopback_port(config: dict) -> None:
    config["loopback_port"] = _free_tcp_port()


def _start_and_stop_no_broker_by_naming_no_launcher(config: dict) -> None:
    config["paths"]["broker_tray_launcher"] = ""


def _never_command_the_broker_he_is_using_through_a_copied_pin(config: dict) -> None:
    config["paths"].pop("broker_state_dir", None)


def the_machines_config_path() -> Path:
    if DEFAULT_CONFIG_PATH.exists():
        return DEFAULT_CONFIG_PATH
    return primary_checkout_of(PROJECT_DIR) / DEFAULT_CONFIG_PATH.name


def load_the_machines_config():
    machines = os.environ.get(MACHINES_SETTINGS_ENV)
    with mock.patch.dict(os.environ, {haglio_settings.SETTINGS_ENV: machines} if machines else {}):
        return load_config(the_machines_config_path())


def strip_what_the_desktop_does_not_isolate(config: dict) -> None:
    _leave_his_audio_companion_its_port(config)
    _keep_only_what_genau_reads(config)
    _never_drive_the_osr2_he_is_using(config)
    _leave_his_userscript_and_tab_pages_their_loopback_port(config)
    _start_and_stop_no_broker_by_naming_no_launcher(config)
    _never_command_the_broker_he_is_using_through_a_copied_pin(config)

    # There is one microphone.  Windows shares an input device between listeners
    # rather than refusing the second, so a run that opened it would not fail —
    # it would listen in on the user and act on what they said to their own
    # session.
    config["voice_control"]["enabled"] = False

    # The hosted Origenerator brings a second app with machine ends of its own:
    # the one ComfyUI server on its fixed port (which it would START if absent),
    # the GPU that server generates on, and the app's one database.  None has a
    # per-desktop or per-directory version, so a run never hosts his: the keys
    # go here, and host_the_stand_in names the stand-in Origenerator instead.
    config["paths"].pop("origenerator_dir", None)
    config["paths"].pop("origenerator_python_exe", None)


def the_runs_own_pythonw() -> Path:
    return Path(sys.executable).with_name("pythonw.exe")


def run_from_this_installation(config: dict) -> None:
    config["paths"]["python_exe"] = str(the_runs_own_pythonw())


def apply_this_checkouts_siblings(config: dict) -> None:
    _apply_sibling_checkouts_override(config, PROJECT_DIR / STATE_DIRNAME)


def this_checkouts_siblings() -> str:
    raw: dict = {}
    apply_this_checkouts_siblings(raw)
    return os.pathsep.join(raw.get("paths", {}).get(SIBLING_CHECKOUTS_KEY, []))


def environment_with_this_checkouts_siblings() -> dict[str, str]:
    return {**os.environ, "PYTHONPATH": this_checkouts_siblings()}


def state_dir_of(root: Path) -> Path:
    return root.resolve() / "integration_runtime" / "state"


def build_integration_config(tmp_path: Path) -> Path:
    real = load_the_machines_config()
    state_dir = state_dir_of(tmp_path)
    integration_root = state_dir.parent
    library = integration_root / "videos"
    kino = library / "videos" / "kino"
    trash_dir = kino_folder.trash_folder_in(kino)
    portrait_dir = kino_folder.upscales_in(kino) / "portrait"
    landscape_dir = kino_folder.upscales_in(kino) / "landscape"
    primary_dir = library / "videos" / "primary"
    metadata_root = library / "metadata"
    for path in (state_dir, trash_dir, portrait_dir, landscape_dir, primary_dir):
        path.mkdir(parents=True, exist_ok=True)

    _link_primary_samples(real, primary_dir, metadata_root=metadata_root, kept=_kept_copies_of_this_machine())
    portrait_paths = _link_sample_files(real.paths.portrait_dirs, portrait_dir, count=2,
                                        kept=_kept_samples_of_this_machine("portrait"))
    landscape_paths = _link_sample_files(real.paths.landscape_dirs, landscape_dir, count=2,
                                         kept=_kept_samples_of_this_machine("landscape"))

    _every_satellite_sample_starts_as_a_favorite([*portrait_paths, *landscape_paths], metadata_root)

    config = json.loads(real.config_path.read_text(encoding="utf-8"))
    config["paths"]["main_player_library_dirs"] = [str(primary_dir)]
    config["paths"]["state_dir"] = str(state_dir)
    config["paths"].pop("genau_dir", None)
    run_from_this_installation(config)
    apply_this_checkouts_siblings(config)
    config.setdefault("regen", {})["metadata_root"] = str(metadata_root)
    strip_what_the_desktop_does_not_isolate(config)
    host_the_stand_in(config, write_stand_in_checkout(
        integration_root / "origenerator_stand_in",
        {"portrait": [str(path) for path in portrait_paths],
         "landscape": [str(path) for path in landscape_paths]}))
    the_runs_osr2(config["osr2_slot_port"]).reports_switched_on_to(state_dir)

    config_path = integration_root / INTEGRATION_CONFIG_NAME
    config_path.write_text(json.dumps(config), encoding="utf-8")
    settings_of_the_run_at(config_path).write_text(
        json.dumps({**haglio_settings.load(), "kino_dir": str(kino)}), encoding="utf-8")
    return config_path


RUN_ROOTS: list[Path] = []


def build_integration_temp_root() -> Path:
    root = Path(tempfile.mkdtemp(prefix="fun_time_integration_")).resolve()
    RUN_ROOTS.append(root)
    return root


@contextlib.contextmanager
def on_the_settings_this_machine_has() -> Iterator[None]:
    with mock.patch.dict(os.environ):
        os.environ.pop(haglio_settings.SETTINGS_ENV, None)
        yield


@contextlib.contextmanager
def genau_where_this_machine_keeps_it() -> Iterator[None]:
    with on_the_settings_this_machine_has():
        machines = haglio_settings.load()
        reorganized = haglio_settings.library_is_reorganized()
    root = build_integration_temp_root()
    the_machines = (_settings_of_a_reorganized_machine(root, machines) if reorganized
                    else _settings_of_this_machine_in_todays_layout(root, machines))
    with mock.patch.dict(os.environ, {haglio_settings.SETTINGS_ENV: str(the_machines)}):
        genau = _a_genau_laid_out_as_before_holding_samples_of(
            load_config(the_machines_config_path()).paths, root)
    the_runs = write_settings_naming_genau(
        root, genau, genau_audio_beside(genau),
        kino=None if reorganized else Path(machines["kino_dir"]))
    with mock.patch.dict(os.environ, {haglio_settings.SETTINGS_ENV: str(the_runs),
                                      MACHINES_SETTINGS_ENV: str(the_machines)}):
        yield


def _settings_of_this_machine_in_todays_layout(folder: Path, machines: dict) -> Path:
    machines_folder = folder / "the_machine"
    machines_folder.mkdir()
    return write_settings_naming_genau(
        machines_folder, Path(machines["genau_dir"]), Path(machines["genau_audio_dir"]),
        kino=Path(machines["kino_dir"]))


def _settings_of_a_reorganized_machine(folder: Path, machines: dict) -> Path:
    settings = folder / "the_machines_settings.json"
    settings.write_text(json.dumps(settings_of_a_reorganized_library(
        machines["library_root"], genau_flick_words=machines["genau_flick_words"])), encoding="utf-8")
    return settings


FLAT_FLICKS_A_RUN_SAMPLES = 12
VR_FLICKS_A_RUN_SAMPLES = 4


def _a_genau_laid_out_as_before_holding_samples_of(machines: PathsConfig, root: Path) -> Path:
    genau = made_up_genau(root)
    flicks = flicks_folder_in(genau)
    for played_from, home, count, kind in (
            (machines.flat_flicks_dirs, flat_flicks_in(flicks), FLAT_FLICKS_A_RUN_SAMPLES, "2D"),
            (machines.vr_flicks_dirs, vr_flicks_in(flicks), VR_FLICKS_A_RUN_SAMPLES, "VR")):
        home.mkdir(parents=True, exist_ok=True)
        linked = _link_a_draw_through_kept_copies(
            played_from, _kept_flicks_of_this_machine(kind, count), count, desc=f"{kind} flicks",
            keep_only=library_plays.played, link_to=functools.partial(_filed_under, home, played_from))
        for flick, _linked in linked:
            sound = library_layout.sound_of(flick)
            if sound is not None and sound.exists():
                _safe_link(sound, genau_audio_beside(genau) / sound.name)
    return genau


def _filed_under(home: Path, played_from, flick: Path) -> Path:
    return home / next(flick.relative_to(folder) for folder in played_from if flick.is_relative_to(folder))


def _link_a_draw_through_kept_copies(played_from, kept: KeptCopies, count: int, *, desc: str,
                                     link_to: Callable[[Path], Path],
                                     keep_only: Callable[[list[Path]], list[Path]] = list,
                                     ) -> list[tuple[Path, Path]]:
    all_of_them = Path(os.path.commonpath(played_from)) if played_from else Path()
    candidates = [(video, all_of_them) for video in keep_only(
        library_videos(played_from, kept=kept, kept_relative_to=all_of_them))]
    linked = []
    for video, _all_of_them in _draw_kept_first(candidates, min(count, len(candidates)), kept, desc=desc):
        dest = link_to(video)
        dest.parent.mkdir(parents=True, exist_ok=True)
        _safe_link(_kept_copy_of(kept, video, video.relative_to(all_of_them)), dest)
        linked.append((video, dest))
    kept.forget_all_but_the_newest()
    return linked


def where_failed_runs_are_kept(checkout: Path) -> Path:
    return primary_checkout_of(checkout) / STATE_DIRNAME / "integration_failures"


def keep_what_the_run_logged(keep_in: Path) -> Path | None:
    if not RUN_ROOTS:
        return None
    now = datetime.now().astimezone()
    forget_what_was_kept_before(keep_in.glob("*"), now - KEPT_FOR)
    name = f"{now:%Y%m%d-%H%M%S}"
    if run := this_run():
        name = "_".join([name, run.checkout, as_a_filename(run.branch)])
    kept = keep_in / name
    suffix = 1
    while kept.exists():
        suffix += 1
        kept = keep_in / f"{name}.{suffix}"
    for number, root in enumerate(RUN_ROOTS, 1):
        state = state_dir_of(root)
        if state.is_dir():
            shutil.copytree(state, kept / f"{number:02d}-{root.name}")
    return kept


class RootsLeftBehind(OSError):
    pass


RELEASE_BUDGET_S = 180.0


def clear_run_roots(*, budget_s: float = RELEASE_BUDGET_S, sleep=time.sleep) -> None:
    refused = _refused_until_the_budget_ran_out(
        RUN_ROOTS, budget_s=budget_s, sleep=sleep)
    RUN_ROOTS.clear()
    if refused:
        raise RootsLeftBehind(
            "this run's temp roots are still in the system temp dir:\n"
            + "\n".join(f"{root}: {refusal}" for root, refusal in refused))


def remove_once_windows_releases_it(folder: Path) -> None:
    if not folder.exists():
        return
    for _folder, refusal in _refused_until_the_budget_ran_out(
            [folder], budget_s=RELEASE_BUDGET_S, sleep=time.sleep):
        raise refusal


def _refused_until_the_budget_ran_out(
        roots, *, budget_s: float, sleep) -> list[tuple[Path, OSError]]:
    budget = Budget(budget_s)
    refused = _remove_each(roots)
    while refused and not budget.expired():
        sleep(0.5)
        refused = _remove_each(root for root, _refusal in refused)
    return refused


def _remove_each(roots) -> list[tuple[Path, OSError]]:
    refused = []
    for root in roots:
        try:
            remove_scratch(root)
        except OSError as refusal:
            refused.append((root, refusal))
    return refused


# How long a draw may spend probing what it drew before it gives up.  Every
# skipped video costs a real wait, so a slow library could otherwise outlast
# pytest's own per-test timeout -- and that timeout runs on a thread, which
# cannot interrupt a blocked read.
PROBE_BUDGET_S = 90.0
LIBRARY_BUDGET_S = 60.0


LISTED_THIS_RUN: dict[str, tuple[Path, ...]] = {}


def library_videos(roots, *, walk=os.walk, stall_s: float = STALL_S,
                   now: Callable[[], float] = run_clock.now,
                   listed: dict[str, tuple[Path, ...]] = LISTED_THIS_RUN,
                   kept: KeptCopies | None = None, kept_relative_to: Path | None = None) -> list[Path]:
    for root in roots:
        if str(root) not in listed:
            listed[str(root)] = _videos_under_or_kept_from(
                Path(root), kept, Path(root) if kept_relative_to is None else kept_relative_to,
                walk=walk, stall_s=stall_s, now=now)
    return [video for root in roots for video in listed[str(root)]]


def _videos_under_or_kept_from(root: Path, kept: KeptCopies | None, kept_relative_to: Path, *, walk,
                               stall_s: float, now: Callable[[], float]) -> tuple[Path, ...]:
    already_kept = [] if kept is None else [
        kept_relative_to / relative for relative in kept.everything_kept()
        if (kept_relative_to / relative).is_relative_to(root)]
    found, stalled = _videos_under(root, walk=walk, stall_s=stall_s, now=now)
    if found:
        return found
    if already_kept:
        print(f"[integration] the library did not list; drawing from the {len(already_kept)} copies kept from it")
        return tuple(already_kept)
    if stalled:
        _the_drive_did_not_answer(stalled)
    return found


def _videos_under(root, *, walk, stall_s: float, now: Callable[[], float]) -> tuple[tuple[Path, ...], str]:
    found: list[Path] = []
    folders_walked = [0]

    def list_however_long_the_drive_takes() -> None:
        for dirpath, _dirs, filenames in walk(root):
            folders_walked[0] += 1
            found.extend(Path(dirpath) / name for name in filenames
                         if Path(name).suffix.lower() in SUPPORTED_VIDEO_EXTS)

    if finished_within(list_however_long_the_drive_takes, stall_s, now=now, progress=lambda: folders_walked[0]):
        return tuple(found), ""
    return (), (f"listing the library's videos found no new folder for {stall_s:g}s "
                f"after {folders_walked[0]} folders")


def _the_drive_did_not_answer(what_happened: str) -> None:
    pytest.fail(f"{what_happened} -- the drive the library is on is not answering, "
                "so the session this run builds would have nothing to play")


@dataclasses.dataclass(frozen=True)
class ReadProbe:
    readable: Callable
    budget_s: float = PROBE_BUDGET_S
    now: Callable = run_clock.now


def sample_library_videos(candidates, count: int, *, desc: str, probe: ReadProbe | None = None) -> list:
    candidates = sorted(candidates, key=str)
    assert len(candidates) >= count, (
        f"need {count} {desc}, found {len(candidates)}"
    )
    seed = os.environ.get("FUN_TIME_INTEGRATION_SEED") or str(random.randrange(10 ** 8))
    rng = random.Random(seed)
    print(f"[integration] sample seed {seed} for {count} of {len(candidates)} {desc}")
    if probe is None:
        chosen = rng.sample(candidates, count)
    else:
        chosen = []
        stop_at = probe.now() + probe.budget_s
        for video in rng.sample(candidates, len(candidates)):
            if len(chosen) == count or probe.now() >= stop_at:
                break
            if probe.readable(video):
                chosen.append(video)
            else:
                print("[integration]   skipped one not readable at speed")
        assert len(chosen) == count, (
            f"need {count} {desc} that read at speed, found {len(chosen)} "
            f"within {probe.budget_s:g}s -- the library is cold on this machine"
        )
    return chosen


def one_video_per_video(videos, version_index) -> list[Path]:
    return [item.path for item in collapse_playlist_versions(
        [PlaylistItem(video) for video in videos], version_index)]


def readable_at_speed(path, *, budget_s: float = 2.0, size: int = 16 << 20, read=None,
                      now: Callable[[], float] = run_clock.now) -> bool:
    read = _read_head if read is None else read
    try:
        return finished_within(lambda: read(path, size), budget_s, now=now)
    except OSError:
        return False


def _read_head(path, size: int) -> None:
    with open(path, "rb") as fh:
        fh.read(size)


def _every_satellite_sample_starts_as_a_favorite(samples: list[Path], metadata_root: Path) -> None:
    for path in samples:
        mark_favorite(path.resolve(), metadata_root, True)


def _kept_copies_of_this_machine() -> KeptCopies:
    return _kept_copies_in(the_machines_config_path().parent / STATE_DIRNAME / "integration_kept_videos")


def _kept_samples_of_this_machine(side: str) -> KeptCopies:
    return _kept_copies_in(the_machines_config_path().parent / STATE_DIRNAME / "integration_kept_samples" / side)


def _kept_flicks_of_this_machine(kind: str, a_runs_draw: int) -> KeptCopies:
    return _kept_copies_in(the_machines_config_path().parent / STATE_DIRNAME / "integration_kept_flicks" / kind,
                           kept_at_most=max(KEPT_AT_MOST, a_runs_draw))


@functools.cache
def _kept_copies_in(folder: Path, *, kept_at_most: int = KEPT_AT_MOST) -> KeptCopies:
    return KeptCopies(folder, kept_at_most=kept_at_most)


def _link_primary_samples(real_config, dest_dir: Path, *, metadata_root: Path, kept: KeptCopies,
                          count: int = 5) -> list[Path]:
    machines_metadata_root = real_config.regen.metadata_root
    candidates = [(candidate, source_root)
                  for source_root in real_config.paths.main_funestra_library_dirs
                  for candidate in kinos_flat_videos(library_videos([source_root], kept=kept))
                  if matching_funscript(str(candidate), machines_metadata_root) is not None]
    if not candidates:
        raise FileNotFoundError(
            "Could not find a funscripted main-library video for integration config "
            "-- a session built without one would come up empty"
        )
    chosen = _draw_kept_first(candidates, min(count, len(candidates)), kept,
                              desc="funscripted main-library clips")
    targets: list[Path] = []
    seen_names: set[str] = set()
    for candidate, source_root in chosen:
        relative_video = candidate.relative_to(Path(source_root))
        if relative_video.name in seen_names:
            continue
        seen_names.add(relative_video.name)
        target = dest_dir / relative_video
        target.parent.mkdir(parents=True, exist_ok=True)
        _safe_link(_kept_copy_of(kept, candidate, relative_video), target)
        kept.forget_all_but_the_newest()
        script = matching_funscript(str(candidate), machines_metadata_root)
        if script:
            copied = Path(build_mirrored_funscript_path(str(target), metadata_root))
            copied.parent.mkdir(parents=True, exist_ok=True)
            _safe_link(Path(script), copied)
        targets.append(target)
    return targets


def _draw_kept_first(candidates: list[tuple[Path, Path]], count: int, kept: KeptCopies, *,
                     desc: str) -> list[tuple[Path, Path]]:
    already_kept, not_yet = [], []
    for candidate, source_root in candidates:
        held = kept.holds(candidate.relative_to(Path(source_root)))
        (already_kept if held else not_yet).append((candidate, source_root))
    new_count = min(len(not_yet), max(count - len(already_kept), int(not kept.took_one_this_run)))
    new = sample_library_videos(not_yet, new_count, desc=f"{desc} not yet kept") if new_count else []
    return new + sample_library_videos(already_kept, count - len(new), desc=f"{desc} already kept")


def _kept_copy_of(kept: KeptCopies, candidate: Path, relative_video: Path) -> Path:
    try:
        return kept.copy_of(candidate, relative_video)
    except DriveStoppedAnswering:
        _the_drive_did_not_answer(
            f"copying a sample video out of the library moved nothing for {kept.stall_s:g}s")


def kinos_flat_videos(videos: list[Path]) -> list[Path]:
    return [video for video in library_plays.played(videos)
            if not _is_filed_for_the_headset(video) and not kino_folder.is_ai_video(video)]


def _is_filed_for_the_headset(video: Path) -> bool:
    filed = library_layout.place_filed_at(video)
    return filed is not None and filed.presentation == library_layout.VR


def _link_sample_files(source_dirs: tuple[Path, ...], dest_dir: Path, *, count: int,
                       kept: KeptCopies) -> list[Path]:
    return [dest for _video, dest in _link_a_draw_through_kept_copies(
        source_dirs, kept, count, desc="sample media files", link_to=lambda video: dest_dir / video.name)]


def _safe_link(src: Path, dest: Path, *, copy=shutil.copy2, budget_s: float = LIBRARY_BUDGET_S,
               now: Callable[[], float] = run_clock.now) -> None:
    try:
        os.link(src, dest)
    except OSError:
        if not finished_within(lambda: copy(src, dest), budget_s, now=now):
            _the_drive_did_not_answer(f"copying a sample video out of the library took over {budget_s:g}s")


def window_is_quiet(frame_ms, *, budget_ms: float) -> bool:
    return _the_frame_nine_in_ten_come_in_under(frame_ms) < budget_ms


def _the_frame_nine_in_ten_come_in_under(frame_ms) -> float:
    ordered = sorted(frame_ms)
    return ordered[len(ordered) * 9 // 10]


def stall_per_transition(passes) -> float:
    the_worst_frame_of_each_pass = sorted(max(one) for one in passes)
    return the_worst_frame_of_each_pass[len(the_worst_frame_of_each_pass) // 2]
