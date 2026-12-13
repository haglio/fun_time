from __future__ import annotations

import ast
import itertools
import json
import logging
import os
import shutil
import socket
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from app_support import broker_state, haglio_settings
from app_support.flick_folder import flat_flicks_in
from app_support.osr2_device import Osr2Mode
from app_support.threading_utils import wait_until
from funestra.broker_feed import BrokerFeed, UdpListener, udp_reader
from funestra.flick_folder import SUPPORTED_VIDEO_EXTS
from funestra.genau_settings import GenauSettings
from funestra.playlist import read_playlist

from fun_time import status_values, windows_bridge_orchestrator
from fun_time.branch_session import build_branch_config
from fun_time.funestra_status import MainFunestraStatus
from fun_time.loopback_server import LOOPBACK_PORT
from fun_time.main_list import MainListSettings
from fun_time.manifest import LaunchManifest, write_windows_bridge_manifest
from fun_time.monitors import enumerate_monitors
from fun_time.windows_bridge_dispatch_loop import build_bridge_config_from_manifest
from fun_time.windows_bridge_orchestrator import ChildProcess
from main_funestra.cli import build_parser
from main_funestra.library import LibraryEntry, group_versions, version_index_from_groups
from tests.held_files import held_by_another_program, let_go_soon, the_words_in
from tests.integration import integration_support, run_clock
from tests.integration.hidden_desktop import HIDDEN_DESKTOP_NAME
from tests.integration.integration_support import (
    COMMAND_BUDGET_S,
    INTEGRATION_CONFIG_NAME,
    SESSION_MONITORS,
    FunTimeIntegrationSession,
    ReadProbe,
    TheRunsOsr2,
    await_window,
    build_integration_config,
    close_the_runs_osr2s,
    ended_within,
    genau_where_this_machine_keeps_it,
    joined_within,
    let_seconds_pass,
    library_videos,
    load_integration_config,
    one_video_per_video,
    paused_position,
    published_status,
    readable_at_speed,
    run_within,
    sample_library_videos,
    stall_per_transition,
    strip_what_the_desktop_does_not_isolate,
    tcode_heard,
    wait_for,
    window_is_quiet,
)
from tests.integration.kept_copies import KeptCopies
from tests.integration.run_clock import keep_time_by
from tests.made_up_clocks import SleepDrivenClock, StarvedRun, a_ticking_clock
from tests.made_up_genau import (
    genau_audio_beside,
    kino_upscales_at,
    made_up_genau,
    point_the_shared_settings_at,
    settings_of_a_reorganized_library,
)
from tests.made_up_machine import running

OSR2_SLOT_PORT = 50558
GENAU_INBOUND_PORT = 50555
AUDIO_COMPANION_PORT = 50556

A_KEY_OLD_CONFIGS_KEEP_FROM_GENAUS_OWN_PROGRAM = "notify_port"

EXAMPLE_CONFIG = Path(__file__).resolve().parent.parent / "fun_time_config.example.json"


def _the_users_config() -> dict:
    config = json.loads(EXAMPLE_CONFIG.read_text(encoding="utf-8"))
    config["paths"]["broker_state_dir"] = "C:/Users/Example/workspace/fun_time/state"
    config["voice_control"]["enabled"] = True
    config["loopback_port"] = LOOPBACK_PORT
    config["genau"][A_KEY_OLD_CONFIGS_KEEP_FROM_GENAUS_OWN_PROGRAM] = AUDIO_COMPANION_PORT
    return config


@pytest.fixture
def isolated_ports():
    config = _the_users_config()
    strip_what_the_desktop_does_not_isolate(config)
    try:
        yield config
    finally:
        close_the_runs_osr2s()


LIVE_ORCHESTRATOR = (
    61, "python.exe", r"python.exe -m fun_time.orchestrator --config C:\Fun Time\fun_time_config.json", 0.0)
A_RUNS_ORCHESTRATOR = (
    62, "python.exe", rf"python.exe -m fun_time.orchestrator --config C:\Temp\run\{INTEGRATION_CONFIG_NAME}", 0.0)


@pytest.fixture
def session(cfg_path):
    return FunTimeIntegrationSession(cfg_path)


def _write_bridge_pids(session: FunTimeIntegrationSession, children: dict[str, ChildProcess]) -> None:
    pids_file = session.config.paths.state_dir / "bridge_pids.ini"
    pids_file.parent.mkdir(parents=True, exist_ok=True)
    body = "\n".join(
        [
            "[pids]",
            *(f"{key}={child.pid}" for key, child in children.items()),
            "[created_at]",
            *(f"{key}={child.created_at}" for key, child in children.items()),
        ]
    )
    pids_file.write_text(body + "\n", encoding="utf-8")


@pytest.fixture(autouse=True)
def _hermetic_stop(session, monkeypatch):
    monkeypatch.setattr(session, "_reap_leftover_runtime_processes", lambda: None)


def test_stop_kills_every_child_the_terminated_orchestrator_orphaned(session):
    _write_bridge_pids(
        session,
        {
            "main_funestra_pid": ChildProcess(201, 2010),
            "portrait_pid": ChildProcess(202, 2020),
            "landscape_pid": ChildProcess(203, 2030),
            "dashboard_pid": ChildProcess(0, 0),
            "origenerator_pid": ChildProcess(205, 2050),
            "audio_pid": ChildProcess(206, 2060),
        },
    )
    killed: list[int] = []
    with patch.object(windows_bridge_orchestrator, "process_started", side_effect=lambda pid: pid * 10), \
         patch.object(windows_bridge_orchestrator, "kill_process_tree", killed.append):
        session.stop()

    assert sorted(killed) == [201, 202, 203, 205, 206]


def test_stop_leaves_no_dying_child_holding_its_status_file_against_the_next_session(session):
    _write_bridge_pids(session, {"main_funestra_pid": ChildProcess(201, 2010)})
    alive = [True, True, False]
    asked: list[int] = []

    def is_alive(pid: int) -> bool:
        asked.append(pid)
        return alive.pop(0)

    with patch.object(windows_bridge_orchestrator, "process_started",
                      side_effect=lambda pid: pid * 10), \
         patch.object(windows_bridge_orchestrator, "kill_process_tree", lambda _pid: None), \
         patch.object(integration_support, "is_process_alive", side_effect=is_alive), \
         patch.object(integration_support.time, "sleep", lambda _s: None):
        session.stop()

    assert asked == [201, 201, 201], "stop returned with a killed child still alive"


def test_stop_gives_up_on_a_child_that_never_goes(session):
    _write_bridge_pids(session, {"main_funestra_pid": ChildProcess(201, 2010)})

    with patch.object(windows_bridge_orchestrator, "process_started",
                      side_effect=lambda pid: pid * 10), \
         patch.object(windows_bridge_orchestrator, "kill_process_tree", lambda _pid: None), \
         patch.object(integration_support, "is_process_alive", return_value=True), \
         patch.object(integration_support.time, "sleep", lambda _s: None):
        session.stop()


def test_stop_does_not_kill_a_recorded_pid_windows_recycled(session):
    _write_bridge_pids(session, {"audio_pid": ChildProcess(205, 2050)})
    killed: list[int] = []
    with patch.object(windows_bridge_orchestrator, "process_started", return_value=9999), \
         patch.object(windows_bridge_orchestrator, "kill_process_tree", killed.append):
        session.stop()

    assert killed == []


class RunningOrchestrator:
    def __init__(self, steps):
        self.steps = steps

    def poll(self):
        return 1 if "terminate" in self.steps else None

    def terminate(self):
        self.steps.append("terminate")

    def wait(self, timeout=None):
        return 1

    def kill(self):
        self.steps.append("kill")


def test_a_session_measured_for_coverage_quits_the_way_he_quits_before_anything_is_ended(session, monkeypatch):
    steps: list[str] = []
    monkeypatch.setenv("COVERAGE_PROCESS_START", "coveragerc")
    session._proc = RunningOrchestrator(steps)
    monkeypatch.setattr(session, "quit_gracefully", lambda timeout=None: steps.append("quit"))

    session.stop()

    assert steps[:1] == ["quit"]


def test_a_session_nobody_measures_is_ended_at_once(session, monkeypatch):
    steps: list[str] = []
    monkeypatch.delenv("COVERAGE_PROCESS_START", raising=False)
    session._proc = RunningOrchestrator(steps)
    monkeypatch.setattr(session, "quit_gracefully", lambda timeout=None: steps.append("quit"))

    session.stop()

    assert steps == ["terminate"]


def test_every_session_lays_its_room_out_on_the_same_two_monitors_whatever_the_machine_lists(
        session, monkeypatch):
    launched = {}
    monkeypatch.setattr(integration_support.subprocess, "Popen",
                        lambda argv, **kwargs: launched.update(kwargs))
    session._launch(project_dir=None, env_overrides=None)
    session._stderr_fh.close()
    monkeypatch.setenv("FUN_TIME_FAKE_MONITORS", launched["env"].get("FUN_TIME_FAKE_MONITORS", ""))

    assert enumerate_monitors() == list(SESSION_MONITORS)


def test_stop_survives_missing_bridge_pids(session):
    killed: list[int] = []
    with patch.object(windows_bridge_orchestrator, "kill_process_tree", killed.append):
        session.stop()

    assert killed == []


def test_a_timed_out_wait_says_when_each_funestra_last_published(session):
    main_funestra_status = session.config.main_funestra.status_file
    main_funestra_status.parent.mkdir(parents=True, exist_ok=True)
    main_funestra_status.write_text("paused=0\n", encoding="utf-8")
    now = time.time()
    two_minutes_ago = now - 120
    os.utime(main_funestra_status, (two_minutes_ago, two_minutes_ago))

    with (pytest.raises(AssertionError) as timed_out,
          patch.object(integration_support.time, "time", return_value=now)):
        session.wait_until(lambda: False, timeout=0, description="the Main Funestra to hold still")

    assert "Main Funestra 120s ago; portrait never; landscape never" in str(timed_out.value)


@pytest.fixture
def run_time():
    yield keep_time_by
    keep_time_by(run_clock.WALL)


@pytest.fixture
def clock(monkeypatch, run_time):
    fake = SleepDrivenClock()
    monkeypatch.setattr(integration_support, "time", fake)
    run_time(fake)
    return fake


def test_a_start_that_timed_out_says_how_long_it_waited_on_the_runs_clock_and_on_the_wall(
        session, clock):
    with pytest.raises(AssertionError) as timed_out:
        session._wait_for_own_log("Session up", after=0, timeout=5.0)

    assert "waited 5s on the run's clock and 0s on the wall clock" in str(timed_out.value)


@pytest.mark.parametrize("wait", [
    lambda session: session.wait_until(lambda: False),
    lambda session: session.wait_for_log("never logged"),
    lambda session: session.wait_for_new_log("never logged"),
    lambda session: session.wait_for_any_log(["never logged"]),
    lambda session: wait_for(lambda: None, desc="something that never comes"),
], ids=["wait_until", "wait_for_log", "wait_for_new_log", "wait_for_any_log", "wait_for"])
def test_a_wait_named_without_a_budget_is_given_the_familys_command_budget(session, clock, wait):
    with pytest.raises(AssertionError):
        wait(session)

    assert COMMAND_BUDGET_S <= clock.now < COMMAND_BUDGET_S + 1


def test_a_wait_hands_back_what_it_found(clock):
    answers = iter([None, "", "the clip"])

    assert wait_for(lambda: next(answers), desc="a clip") == "the clip"


def test_a_wait_that_runs_out_says_what_it_waited_for_and_what_it_last_saw(clock):
    with pytest.raises(AssertionError, match=r"the satellite to lock \(last=0\)"):
        wait_for(lambda: 0, desc="the satellite to lock")


def test_a_wait_that_runs_out_ends_with_what_it_was_handed_to_explain_it(clock):
    with pytest.raises(AssertionError, match=r"\(last=None\)\nthe clip never opened"):
        wait_for(lambda: None, desc="the satellite to start playing",
                 explain=lambda: "the clip never opened")


def test_a_wait_is_counted_in_the_seconds_the_run_could_run(monkeypatch, run_time):
    monkeypatch.setattr(integration_support, "time", SleepDrivenClock())
    run_time(StarvedRun())
    polls = iter(range(10_000))

    assert wait_for(lambda: next(polls) == 9_999, desc="a Funestra starved of the processor")


def test_a_window_is_awaited_by_its_whole_title_in_the_seconds_the_run_could_run(monkeypatch, run_time):
    monkeypatch.setattr(integration_support, "time", SleepDrivenClock())
    run_time(StarvedRun())
    looks = iter(range(10_000))
    monkeypatch.setattr(integration_support, "find_window_by_title",
                        lambda _title, *, exact: 7 if next(looks) == 9_999 and exact else 0)

    assert await_window("Portrait AI Funestra", 10.0, exact=True) == 7


def test_a_process_is_waited_on_in_the_seconds_the_run_could_run(monkeypatch, run_time):
    monkeypatch.setattr(integration_support, "time", SleepDrivenClock())
    run_time(StarvedRun())
    polls = iter(range(10_000))

    assert ended_within(SimpleNamespace(poll=lambda: 0 if next(polls) == 9_999 else None), 5.0)


def test_a_thread_is_waited_on_in_the_seconds_the_run_could_run(monkeypatch, run_time):
    monkeypatch.setattr(integration_support, "time", SleepDrivenClock())
    run_time(StarvedRun())
    looks = iter(range(10_000))

    assert joined_within(SimpleNamespace(is_alive=lambda: next(looks) < 9_999), 5.0)


def test_a_command_is_run_to_its_end_in_the_seconds_the_run_could_run(monkeypatch, run_time):
    run_time(StarvedRun())
    asked = iter(range(10_000))

    def communicate(timeout):
        if next(asked) < 9_999:
            raise subprocess.TimeoutExpired("ffmpeg", timeout)
        return "made", ""

    monkeypatch.setattr(subprocess, "Popen", lambda _argv, **_popen: SimpleNamespace(
        communicate=communicate, returncode=0))

    assert run_within(["ffmpeg"], 60.0, check=True).stdout == "made"


def test_a_command_still_running_when_its_seconds_are_spent_is_ended_and_named_with_them(
        monkeypatch, clock):
    ended: list[str] = []

    def communicate(timeout=None):
        if ended:
            return "", ""
        clock.sleep(timeout)
        raise subprocess.TimeoutExpired("ffmpeg", timeout)

    monkeypatch.setattr(subprocess, "Popen", lambda _argv, **_popen: SimpleNamespace(
        communicate=communicate, returncode=None, kill=lambda: ended.append("killed")))

    with pytest.raises(subprocess.TimeoutExpired, match=r"after 60\.0 seconds"):
        run_within(["ffmpeg"], 60.0)
    assert ended == ["killed"]


class _StarvedFor:
    def __init__(self, looks: int) -> None:
        self._looks = looks

    def seconds(self) -> float:
        self._looks -= 1
        return 0.0 if self._looks > 0 else 1e9


def test_a_move_sent_to_the_osr2_while_the_run_is_starved_is_still_heard(monkeypatch, run_time):
    monkeypatch.setattr(integration_support, "time", SleepDrivenClock())
    run_time(_StarvedFor(10_000))
    asked = itertools.count()

    def take():
        return [(0.0, "portrait", "L0999")] if next(asked) == 5_000 else []

    monkeypatch.setattr(integration_support, "the_runs_osr2",
                        lambda _port: SimpleNamespace(take=take))

    assert [sender for _at, sender, _height in tcode_heard(50_000, seconds=3)] == ["portrait"]


def test_the_seconds_a_check_lets_pass_are_the_seconds_the_run_could_run(monkeypatch, run_time):
    wall = SleepDrivenClock()
    monkeypatch.setattr(integration_support, "time", wall)
    run_time(_StarvedFor(1_000))

    let_seconds_pass(1.0)

    assert wall.now > 10.0


def test_the_reap_never_waits_out_the_hotkey_script_his_own_fun_time_runs(session, monkeypatch):
    monkeypatch.setattr(integration_support, "_kill_every_app_left_on_the_desktop_all_runs_share", lambda: None)
    monkeypatch.setattr(session, "_wait_for_orchestrators_to_exit", lambda: None)
    monkeypatch.setattr(integration_support.time, "sleep",
                        lambda _seconds: pytest.fail("the reap waited"))

    with patch("subprocess.Popen", side_effect=AssertionError("started a program")):
        FunTimeIntegrationSession._reap_leftover_runtime_processes(session)


def test_the_reap_ends_a_runs_orchestrator_before_it_can_put_up_a_window_about_the_apps_it_lost():
    its_satellite = 222

    with patch.object(integration_support, "current_desktop_name", return_value=HIDDEN_DESKTOP_NAME), \
         patch.object(integration_support, "pids_with_window_on_current_desktop",
                      return_value={its_satellite}), \
         patch.object(integration_support, "get_process_image_name", return_value=r"C:\blah\pythonw.exe"), \
         patch.object(integration_support, "command_line_of", return_value=None), \
         running("tests.integration.integration_support",
                 [LIVE_ORCHESTRATOR, A_RUNS_ORCHESTRATOR]) as killed:
        integration_support._kill_every_app_left_on_the_desktop_all_runs_share()

    assert killed == [A_RUNS_ORCHESTRATOR[0], its_satellite]


def test_the_orchestrator_wait_only_ever_waits_on_integration_orchestrators(session):
    with running("tests.integration.integration_support", [LIVE_ORCHESTRATOR]), \
         patch.object(integration_support.time, "sleep",
                      side_effect=AssertionError("it waited on the live session")):
        session._wait_for_orchestrators_to_exit()


def test_the_orchestrator_wait_holds_until_the_last_integration_orchestrator_is_gone(session):
    machine = [LIVE_ORCHESTRATOR, A_RUNS_ORCHESTRATOR]

    with running("tests.integration.integration_support", machine), \
         patch.object(integration_support.time, "sleep",
                      side_effect=lambda _seconds: machine.remove(A_RUNS_ORCHESTRATOR)) as slept:
        session._wait_for_orchestrators_to_exit()

    assert slept.call_count == 1


def test_the_integration_config_never_shares_the_live_sessions_audio_port(isolated_ports):
    config = isolated_ports

    assert config["audio_companion"]["port"] != AUDIO_COMPANION_PORT
    assert build_parser(config).parse_args([]).notify_port == config["audio_companion"]["port"]


def test_the_integration_config_never_reaches_the_machines_osr2(isolated_ports):
    config = isolated_ports

    assert config["osr2_slot_port"] != OSR2_SLOT_PORT
    assert integration_support.the_runs_osr2(config["osr2_slot_port"]).port == config["osr2_slot_port"]


def _a_machines_config_over_a_made_up_library(root: Path, monkeypatch) -> Path:
    library = root / "videos"
    films = library / "videos" / "films"
    scripts = library / "scripts" / "scripts" / "films"
    kino = kino_upscales_at(monkeypatch, library / "videos")
    satellites = {satellite: kino / satellite for satellite in ("portrait", "landscape")}
    for folder in (films / "full", scripts / "full", *satellites.values()):
        folder.mkdir(parents=True, exist_ok=True)
    for name in ("scene one", "scene two"):
        (films / "full" / f"{name}.mp4").write_bytes(b"")
        (scripts / "full" / f"{name}.funscript").write_text("{}", encoding="utf-8")
    for folder in satellites.values():
        for name in ("alpha", "beta"):
            (folder / f"{name}.mp4").write_bytes(b"")
    config = _the_users_config()
    config["paths"].update(
        main_player_library_dirs=[str(films)],
        state_dir=str(root / "state"))
    config["regen"]["metadata_root"] = str(library / "metadata")
    config_path = root / "fun_time_config.json"
    config_path.write_text(json.dumps(config), encoding="utf-8")
    return config_path


def test_a_runs_genau_plays_on_the_machines_numbers_off_a_port_of_its_own(tmp_path, monkeypatch):
    machine = _a_machines_config_over_a_made_up_library(tmp_path / "machine", monkeypatch)
    raw = json.loads(machine.read_text(encoding="utf-8"))
    raw["genau"] = {"beats_per_loop": 2.0, "udp_port": GENAU_INBOUND_PORT}
    machine.write_text(json.dumps(raw), encoding="utf-8")
    monkeypatch.setattr(integration_support, "the_machines_config_path", lambda: machine)
    try:
        run = GenauSettings.read(build_integration_config(tmp_path / "run"))
    finally:
        close_the_runs_osr2s()

    assert run.beats_per_loop == 2.0
    assert run.udp_port != GENAU_INBOUND_PORT


def test_a_runs_room_plays_each_main_video_with_the_funscript_the_run_copied_for_it(
        tmp_path, monkeypatch):
    machine = _a_machines_config_over_a_made_up_library(tmp_path / "machine", monkeypatch)
    monkeypatch.setattr(integration_support, "the_machines_config_path", lambda: machine)
    run = tmp_path / "run"
    try:
        config = load_integration_config(build_integration_config(run))
        manifest = LaunchManifest.read(write_windows_bridge_manifest(
            config, config.paths.state_dir / "windows_bridge_launch.ini"))
        main_list = build_bridge_config_from_manifest(manifest).main_list
        main_list.write(MainListSettings())
    finally:
        close_the_runs_osr2s()

    played = read_playlist(main_list.file)
    assert played
    assert all(item.funscript is not None and run in item.funscript.parents for item in played), [
        item.funscript for item in played]


def test_a_run_keeps_its_copies_of_the_main_videos_beside_the_machines_config(tmp_path, monkeypatch):
    machine = _a_machines_config_over_a_made_up_library(tmp_path / "machine", monkeypatch)
    monkeypatch.setattr(integration_support, "the_machines_config_path", lambda: machine)
    try:
        build_integration_config(tmp_path / "run")
    finally:
        close_the_runs_osr2s()

    kept = machine.parent / "state" / "integration_kept_videos"
    assert {path.name for path in kept.rglob("*.mp4")} == {"scene one.mp4", "scene two.mp4"}

def test_a_run_that_points_genau_at_a_made_up_folder_still_plays_the_machines_kino(tmp_path, monkeypatch):
    machine = _a_machines_config_over_a_made_up_library(tmp_path / "machine", monkeypatch)
    monkeypatch.setattr(integration_support, "the_machines_config_path", lambda: machine)
    monkeypatch.setenv(integration_support.MACHINES_SETTINGS_ENV, os.environ[haglio_settings.SETTINGS_ENV])
    point_the_shared_settings_at(monkeypatch, made_up_genau(tmp_path / "test"))
    try:
        config = load_integration_config(build_integration_config(tmp_path / "run"))
    finally:
        close_the_runs_osr2s()

    assert {path.name for path in config.paths.portrait_dirs[0].iterdir()} == {"alpha.mp4", "beta.mp4"}

def test_a_run_hosts_a_stand_in_origenerator_that_plays_the_runs_own_satellite_videos(
        tmp_path, monkeypatch):
    machine = _a_machines_config_over_a_made_up_library(tmp_path / "machine", monkeypatch)
    monkeypatch.setattr(integration_support, "the_machines_config_path", lambda: machine)
    run = tmp_path / "run"
    try:
        config = load_integration_config(build_integration_config(run))
    finally:
        close_the_runs_osr2s()

    stand_in = config.paths.origenerator_dir
    assert run in stand_in.parents
    assert (stand_in / "origenerator" / "__main__.py").is_file()
    slides = json.loads((stand_in / "slides.json").read_text(encoding="utf-8"))
    assert {Path(slide).parent for slide in slides["portrait"]} == {config.paths.portrait_dirs[0]}
    assert {Path(slide).parent for slide in slides["landscape"]} == {config.paths.landscape_dirs[0]}


def test_the_runs_slot_listens_so_the_runs_senders_have_somewhere_to_connect(isolated_ports):
    config = isolated_ports

    with socket.create_connection(("127.0.0.1", config["osr2_slot_port"]), timeout=5.0):
        pass


def test_the_runs_osr2_reports_itself_switched_on_to_the_session_as_a_powered_osr2_does(tmp_path):
    osr2 = TheRunsOsr2()
    try:
        osr2.reports_switched_on_to(tmp_path)

        assert broker_state.mode(tmp_path) is not Osr2Mode.OFF
    finally:
        osr2.close()


def test_a_run_serves_its_loopback_surface_somewhere_of_its_own(isolated_ports):
    config = isolated_ports

    assert config["loopback_port"] != LOOPBACK_PORT


def test_a_run_never_starts_or_adopts_the_machines_broker(isolated_ports):
    config = isolated_ports

    assert config["paths"]["broker_tray_launcher"] == ""


def test_a_run_never_inherits_a_pin_at_the_machines_broker_directory(isolated_ports):
    config = isolated_ports

    assert "broker_state_dir" not in config["paths"]


def test_a_run_never_opens_the_microphone(isolated_ports):
    config = isolated_ports

    assert config["voice_control"]["enabled"] is False


def test_the_integration_config_never_shares_genaus_inbound_socket(isolated_ports):
    assert isolated_ports["genau"]["udp_port"] != GENAU_INBOUND_PORT


class _WhatAListenerLogged(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.levels: list[int] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.levels.append(record.levelno)


def test_windows_lets_a_second_genau_bind_the_port_a_first_one_holds():
    port = integration_support._free_udp_port()
    stop = threading.Event()
    logged = _WhatAListenerLogged()
    log = logging.Logger("two genaus on one port")
    log.addHandler(logged)
    genaus = [
        threading.Thread(target=udp_reader, args=(
            UdpListener("127.0.0.1", port, BrokerFeed(), stop, log, retry_delays=()),))
        for _each in range(2)
    ]
    try:
        for genau in genaus:
            genau.start()
        integration_support.seen_within(lambda: len(logged.levels) == len(genaus), seconds=10.0)
    finally:
        stop.set()
        for genau in genaus:
            genau.join()

    assert logged.levels == [logging.INFO, logging.INFO], "each Genau says once that it bound"


def _every_value(node) -> list:
    if isinstance(node, dict):
        return [leaf for child in node.values() for leaf in _every_value(child)]
    if isinstance(node, list):
        return [leaf for child in node for leaf in _every_value(child)]
    return [node]


def _the_machines_endpoints_surviving_in(config: dict) -> list:
    machines_own = {AUDIO_COMPANION_PORT, GENAU_INBOUND_PORT, OSR2_SLOT_PORT, LOOPBACK_PORT}
    return [
        value
        for value in _every_value(config)
        if value in machines_own or str(value) in {str(port) for port in machines_own}
    ]


def test_no_endpoint_of_the_machines_survives_anywhere_in_a_runs_config(isolated_ports):
    assert _the_machines_endpoints_surviving_in(isolated_ports) == []


def _a_fun_time_checkout(root: Path) -> Path:
    (root / "fun_time").mkdir(parents=True)
    (root / "fun_time" / "orchestrator.py").write_text("", encoding="utf-8")
    return root


def test_a_branch_session_built_on_a_runs_config_is_as_stripped_as_the_run(isolated_ports, tmp_path):
    runs_config = tmp_path / "run" / INTEGRATION_CONFIG_NAME
    runs_config.parent.mkdir()
    runs_config.write_text(json.dumps(isolated_ports), encoding="utf-8")
    primary = _a_fun_time_checkout(tmp_path / "fun_time")
    worktree = _a_fun_time_checkout(primary / ".claude" / "worktrees" / "branch")

    written = build_branch_config(worktree, primary_config_path=runs_config, primary=primary)
    branch = json.loads(written.read_text(encoding="utf-8"))

    assert _the_machines_endpoints_surviving_in(branch) == []
    assert branch["voice_control"]["enabled"] is False
    assert not branch["paths"].get("broker_tray_launcher")


def test_a_runs_sessions_start_their_programs_from_the_installation_the_run_runs_from():
    config = {"paths": {"python_exe": "C:/Users/Someone/workspace/fun_time/.venv/Scripts/pythonw.exe"}}

    integration_support.run_from_this_installation(config)

    assert config["paths"]["python_exe"] == str(Path(sys.executable).with_name("pythonw.exe"))


def test_a_run_never_hosts_the_machines_origenerator(isolated_ports):
    config = isolated_ports

    assert "origenerator_dir" not in config["paths"]
    assert "origenerator_python_exe" not in config["paths"]


def test_a_runs_funestras_import_from_the_sibling_branches_this_checkout_names(tmp_path, monkeypatch):
    state_dir = tmp_path / "state"
    state_dir.mkdir(exist_ok=True)
    branch = tmp_path / "funestra_branch"
    branch.mkdir(exist_ok=True)
    (state_dir / "sibling_checkouts.txt").write_text(
        f"# a branch of a sibling\n{branch}\n", encoding="utf-8")
    monkeypatch.setattr(integration_support, "PROJECT_DIR", tmp_path)
    config: dict = {}

    integration_support.apply_this_checkouts_siblings(config)

    dies_at_import = ("a Funestra launched without this checkout's siblings dies at import, "
                      "and the run reads as a wall of timeouts, not as a path problem")
    assert config["paths"]["sibling_checkouts"] == [str(branch)], dies_at_import
    assert integration_support.this_checkouts_siblings() == str(branch), dies_at_import


def test_a_checkout_with_no_override_names_no_siblings(tmp_path, monkeypatch):
    (tmp_path / "state").mkdir(exist_ok=True)
    monkeypatch.setattr(integration_support, "PROJECT_DIR", tmp_path)
    config: dict = {}

    integration_support.apply_this_checkouts_siblings(config)

    assert config == {}
    assert integration_support.this_checkouts_siblings() == ""


def test_on_todays_layout_a_run_plays_samples_of_the_machines_flicks_from_a_genau_folder_of_its_own(
        tmp_path, monkeypatch):
    machines_genau = made_up_genau(tmp_path / "machine")
    for filed in ("portrait/one.mp4", "landscape/two.mp4"):
        flick = flat_flicks_in(machines_genau / "flicks") / filed
        flick.parent.mkdir(parents=True, exist_ok=True)
        flick.write_bytes(b"")
    home = tmp_path / "home"
    (home / ".haglio").mkdir(parents=True)
    (home / ".haglio" / "settings.json").write_text(json.dumps({
        **haglio_settings.EXAMPLE, "genau_dir": str(machines_genau),
        "genau_audio_dir": str(genau_audio_beside(machines_genau)),
        "genau_flick_words": {"one": "pip", "many": "pips"},
    }), encoding="utf-8")
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("HOME", str(home))
    config_path = tmp_path / "fun_time_config.json"
    config_path.write_text(json.dumps(_the_users_config()), encoding="utf-8")
    monkeypatch.setattr(integration_support, "the_machines_config_path", lambda: config_path)
    run = tmp_path / "run"
    run.mkdir()
    monkeypatch.setattr(integration_support, "build_integration_temp_root", lambda: run)
    before_the_run = haglio_settings.value("genau_dir")

    with genau_where_this_machine_keeps_it():
        paths = integration_support.load_config(config_path).paths
        flat = {flick.relative_to(paths.flat_flicks_dirs[0]).as_posix()
                for flick in library_videos(paths.flat_flicks_dirs)}
        flick_words = haglio_settings.value("genau_flick_words")

    assert run in paths.genau_dir.parents
    assert run in paths.genau_audio_dir.parents
    assert flat == {"portrait/one.mp4", "landscape/two.mp4"}
    assert flick_words == haglio_settings.EXAMPLE["genau_flick_words"]
    assert haglio_settings.value("genau_dir") == before_the_run


def _a_reorganized_machine(root: Path, monkeypatch) -> Path:
    library = root / "library"
    home = root / "home"
    (home / ".haglio").mkdir(parents=True)
    (home / ".haglio" / "settings.json").write_text(json.dumps(settings_of_a_reorganized_library(
        library, genau_flick_words={"one": "pip", "many": "pips"})), encoding="utf-8")
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("HOME", str(home))
    for filed in ("items/enhanced/pips/2D/portrait/AI/origenerator/made/tall.mp4",
                  "items/originals/pips/2D/portrait/AI/origenerator/made/tall.mp4",
                  "items/originals/pips/2D/landscape/non_AI/genaumacher/cut/wide.mp4",
                  "audio/non_trash/pips/2D/landscape/non_AI/genaumacher/cut/wide.mp3",
                  "items/originals/pips/VR/equirect_180_sbs/non_AI/genaumacher/cut/round.mp4",
                  "items/enhanced/videos/2D/portrait/AI/origenerator/made/alpha.mp4",
                  "items/enhanced/videos/2D/portrait/AI/origenerator/made/beta.mp4",
                  "items/enhanced/videos/2D/landscape/AI/origenerator/made/alpha.mp4",
                  "items/enhanced/videos/2D/landscape/AI/origenerator/made/beta.mp4",
                  "items/originals/videos/2D/landscape/non_AI/full/films/scene one.mp4",
                  "funscripts/non_trash/videos/2D/landscape/non_AI/full/films/scene one.funscript",
                  "items/originals/videos/VR/equirect_180_sbs/non_AI/full/films/scene round.mp4",
                  "funscripts/non_trash/videos/VR/equirect_180_sbs/non_AI/full/films/scene round.funscript"):
        (library / filed).parent.mkdir(parents=True, exist_ok=True)
        (library / filed).write_bytes(b"")
    config = _the_users_config()
    config["paths"].update(main_player_library_dirs=[str(root / "nowhere")], state_dir=str(root / "state"))
    config_path = root / "fun_time_config.json"
    config_path.write_text(json.dumps(config), encoding="utf-8")
    monkeypatch.setattr(integration_support, "the_machines_config_path", lambda: config_path)
    return library


def test_on_a_reorganized_machine_a_run_plays_samples_of_its_flicks_from_a_genau_folder_of_its_own_laid_out_as_before(
        tmp_path, monkeypatch):
    _a_reorganized_machine(tmp_path / "machine", monkeypatch)
    run = tmp_path / "run"
    run.mkdir()
    monkeypatch.setattr(integration_support, "build_integration_temp_root", lambda: run)

    with genau_where_this_machine_keeps_it():
        reorganized = haglio_settings.library_is_reorganized()
        paths = integration_support.load_config(integration_support.the_machines_config_path()).paths
        flat = {flick.relative_to(paths.flat_flicks_dirs[0]).as_posix()
                for flick in library_videos(paths.flat_flicks_dirs)}
        vr = {flick.relative_to(paths.vr_flicks_dirs[0]).as_posix()
              for flick in library_videos(paths.vr_flicks_dirs)}
        sounds = {sound.name for sound in paths.genau_audio_dir.rglob("*.mp3")}

    assert not reorganized
    assert run in paths.genau_dir.parents
    assert run in paths.genau_audio_dir.parents
    assert flat == {"portrait/AI/origenerator/made/tall.mp4", "landscape/non_AI/genaumacher/cut/wide.mp4"}
    assert vr == {"equirect_180_sbs/non_AI/genaumacher/cut/round.mp4"}
    assert sounds == {"wide.mp3"}


def test_a_run_whose_library_stops_answering_plays_the_flicks_an_earlier_run_kept(tmp_path, monkeypatch):
    library = _a_reorganized_machine(tmp_path / "machine", monkeypatch)
    for number in (1, 2):
        if number == 2:
            shutil.rmtree(library / "items")
        run = tmp_path / f"run {number}"
        run.mkdir()
        monkeypatch.setattr(integration_support, "build_integration_temp_root", lambda run=run: run)
        integration_support.LISTED_THIS_RUN.clear()
        with genau_where_this_machine_keeps_it():
            paths = integration_support.load_config(integration_support.the_machines_config_path()).paths
            flat = {flick.name for flick in paths.flat_flicks_dirs[0].rglob("*.mp4")}
            vr = {flick.name for flick in paths.vr_flicks_dirs[0].rglob("*.mp4")}

    assert flat == {"tall.mp4", "wide.mp4"}
    assert vr == {"round.mp4"}


def test_on_a_reorganized_machine_a_run_samples_the_2d_videos_kino_plays_and_the_satellites_enhanced_ones(
        tmp_path, monkeypatch):
    _a_reorganized_machine(tmp_path / "machine", monkeypatch)
    run = tmp_path / "run"
    run.mkdir()
    monkeypatch.setattr(integration_support, "build_integration_temp_root", lambda: run)

    try:
        with genau_where_this_machine_keeps_it():
            config = load_integration_config(build_integration_config(run))
            manifest = LaunchManifest.read(write_windows_bridge_manifest(
                config, config.paths.state_dir / "windows_bridge_launch.ini"))
            main_list = build_bridge_config_from_manifest(manifest).main_list
            main_list.write(MainListSettings())
            played = read_playlist(main_list.file)
    finally:
        close_the_runs_osr2s()

    assert config.paths.reorganized_library is None
    assert [Path(item.path).name for item in played] == ["scene one.mp4"]
    assert all(item.funscript is not None and run in item.funscript.parents for item in played)
    for satellite in (config.paths.portrait_dirs[0], config.paths.landscape_dirs[0]):
        assert {path.name for path in satellite.iterdir()} == {"alpha.mp4", "beta.mp4"}


def test_a_read_that_finishes_before_its_budget_runs_out_is_at_speed():
    def instant(path, size):
        return None

    assert readable_at_speed("warm.mp4", budget_s=0.2, read=instant, now=SleepDrivenClock().monotonic)


def test_a_read_that_fails_is_not_at_speed_without_waiting_out_its_budget():
    def gone(path, size):
        raise OSError("no such file")

    assert not readable_at_speed("gone.mp4", budget_s=0.2, read=gone, now=SleepDrivenClock().monotonic)


def test_a_read_still_going_when_its_budget_runs_out_is_not_at_speed():
    clock = SleepDrivenClock()
    released = threading.Event()

    def cold(path, size):
        clock.sleep(0.5)
        released.wait()

    try:
        assert not readable_at_speed("cold.mp4", budget_s=0.05, read=cold, now=clock.monotonic)
    finally:
        released.set()


def test_a_copy_still_going_when_its_budget_runs_out_fails_the_setup_with_a_message(tmp_path):
    clock = SleepDrivenClock()
    released = threading.Event()

    def cold(src, dest):
        clock.sleep(0.5)
        released.wait()

    try:
        with pytest.raises(pytest.fail.Exception, match="copying a sample video out of the library took"):
            integration_support._safe_link(tmp_path / "cold.mp4", tmp_path / "room" / "cold.mp4",
                                           copy=cold, budget_s=0.05, now=clock.monotonic)
    finally:
        released.set()


def test_a_library_listing_that_finds_no_new_folder_for_a_minute_fails_with_a_message():
    clock = SleepDrivenClock()
    released = threading.Event()

    def cold(root):
        clock.sleep(0.5)
        released.wait()
        return iter(())

    try:
        with pytest.raises(pytest.fail.Exception, match="listing the library's videos found no new folder"):
            library_videos(["library"], walk=cold, stall_s=0.05, now=clock.monotonic, listed={})
    finally:
        released.set()


def _kept_copies_holding(folder: Path, *relatives: str) -> KeptCopies:
    kept = KeptCopies(folder)
    for number, relative in enumerate(relatives, 1):
        copy = folder / str(number) / relative
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes(b"")
    return kept


def test_a_library_listing_that_stops_finding_folders_draws_from_the_copies_kept_from_it(tmp_path, capsys):
    clock = SleepDrivenClock()
    released = threading.Event()

    def cold(root):
        clock.sleep(0.5)
        released.wait()
        return iter(())

    kept = _kept_copies_holding(tmp_path / "kept", "video one.mp4", "sub/video two.mp4")
    try:
        listed = library_videos([Path("library")], walk=cold, stall_s=0.05, now=clock.monotonic, listed={},
                                kept=kept)
    finally:
        released.set()

    assert sorted(listed) == [Path("library/sub/video two.mp4"), Path("library/video one.mp4")]
    assert "drawing from the 2 copies kept" in capsys.readouterr().out


def test_a_library_folder_that_lists_nothing_draws_from_the_copies_kept_from_it(tmp_path):
    kept = _kept_copies_holding(tmp_path / "kept", "video one.mp4")

    assert library_videos([tmp_path / "gone"], listed={}, kept=kept) == [tmp_path / "gone" / "video one.mp4"]


def test_a_library_listing_that_stalls_with_no_copies_kept_still_fails(tmp_path):
    clock = SleepDrivenClock()
    released = threading.Event()

    def cold(root):
        clock.sleep(0.5)
        released.wait()
        return iter(())

    try:
        with pytest.raises(pytest.fail.Exception, match="listing the library's videos found no new folder"):
            library_videos(["library"], walk=cold, stall_s=0.05, now=clock.monotonic, listed={},
                           kept=KeptCopies(tmp_path / "kept"))
    finally:
        released.set()


def test_a_sample_skips_the_videos_the_drive_cannot_serve_at_speed(monkeypatch, capsys):
    monkeypatch.setenv("FUN_TIME_INTEGRATION_SEED", "7")

    chosen = sample_library_videos(
        ["a.mp4", "b.mp4", "c.mp4", "d.mp4"], 2, desc="clips",
        probe=ReadProbe(lambda video: video != "b.mp4"),
    )

    printed = capsys.readouterr().out
    assert len(chosen) == 2
    assert "b.mp4" not in chosen
    assert "skipped one not readable at speed" in printed
    assert "b.mp4" not in printed


def test_a_draw_prints_its_seed_and_never_a_videos_name(monkeypatch, capsys):
    monkeypatch.setenv("FUN_TIME_INTEGRATION_SEED", "7")

    chosen = sample_library_videos(["video one.mp4", "video two.mp4", "video three.mp4"], 2, desc="clips")

    printed = capsys.readouterr().out
    assert "seed 7" in printed
    assert not any(video in printed for video in chosen)


def test_no_two_runs_without_a_seed_play_the_same_videos(monkeypatch):
    monkeypatch.delenv("FUN_TIME_INTEGRATION_SEED", raising=False)
    seeds = iter([11, 22])
    monkeypatch.setattr(integration_support.random, "randrange", lambda _stop: next(seeds))
    listed = [f"video {n}.mp4" for n in range(40)]

    assert sample_library_videos(listed, 3, desc="clips") != sample_library_videos(listed, 3, desc="clips")


def test_one_seed_draws_the_same_videos_whatever_order_the_folder_lists_them(monkeypatch):
    monkeypatch.setenv("FUN_TIME_INTEGRATION_SEED", "7")
    listed = [f"video {n}.mp4" for n in range(12)]

    assert sample_library_videos(listed, 3, desc="clips") == sample_library_videos(listed[::-1], 3, desc="clips")


def test_two_versions_of_one_video_count_once_towards_a_draw():
    scene, upscale, other = Path("scene.mp4"), Path("scene_topaz.mp4"), Path("other.mp4")
    version_index = version_index_from_groups(group_versions(
        [LibraryEntry(video, None, 1) for video in (scene, upscale, other)]))

    assert len(one_video_per_video([scene, upscale], version_index)) == 1
    assert len(one_video_per_video([scene, upscale, other], version_index)) == 2


def test_a_sample_fails_saying_so_when_too_few_videos_read_at_speed():
    with pytest.raises(AssertionError, match="read at speed"):
        sample_library_videos(["a.mp4", "b.mp4"], 2, desc="clips", probe=ReadProbe(lambda video: False))


def test_a_sample_gives_up_probing_once_its_budget_is_spent(monkeypatch):
    monkeypatch.setenv("FUN_TIME_INTEGRATION_SEED", "7")
    probed: list[str] = []
    clock = iter([0.0, 0.0, 1.0, 99.0, 99.0, 99.0])

    def probe(video):
        probed.append(video)
        return False

    with pytest.raises(AssertionError, match="the library is cold"):
        sample_library_videos([f"{n}.mp4" for n in range(50)], 2, desc="clips",
                             probe=ReadProbe(probe, budget_s=10.0, now=lambda: next(clock)))

    assert len(probed) == 2


def test_the_listing_keeps_only_what_the_funestras_play(tmp_path):
    for suffix in (*SUPPORTED_VIDEO_EXTS, ".wmv", ".funscript", ".txt"):
        (tmp_path / f"clip{suffix}").write_bytes(b"")

    assert sorted(p.suffix for p in library_videos([tmp_path])) == sorted(SUPPORTED_VIDEO_EXTS)


def test_a_library_listing_that_keeps_finding_folders_is_never_cut_off_however_long_it_takes():
    clock = SleepDrivenClock()
    looked_at_the_clock = threading.Event()

    def now():
        looked_at_the_clock.set()
        return clock.monotonic()

    def slow_but_finding(root):
        for number in range(20):
            looked_at_the_clock.wait()
            looked_at_the_clock.clear()
            clock.sleep(0.04)
            yield f"{root}/folder {number}", [], [f"video {number}.mp4"]

    try:
        listed = library_videos(["library"], walk=slow_but_finding, stall_s=0.05, now=now, listed={})
    finally:
        looked_at_the_clock.set()

    assert len(listed) == 20


def test_a_run_walks_each_library_folder_once_however_many_test_files_list_it(tmp_path):
    (tmp_path / "video one.mp4").write_bytes(b"")
    walked = []

    def walk(root):
        walked.append(root)
        return os.walk(root)

    listed_this_run = {}
    for _test_file in range(3):
        assert [p.name for p in library_videos([tmp_path], walk=walk, listed=listed_this_run)] == ["video one.mp4"]

    assert walked == [tmp_path]


def _a_library_whose_videos_never_answer(library: Path, monkeypatch) -> None:
    asked_elsewhere = Path.is_file

    def is_file(path, *args, **kwargs):
        if library in path.parents:
            raise AssertionError(f"the draw asked {path.name} about itself, and a video that never answers holds the run")
        return asked_elsewhere(path, *args, **kwargs)

    monkeypatch.setattr(Path, "is_file", is_file)


def test_the_main_funestras_draw_never_waits_on_a_video_it_lists(tmp_path, monkeypatch):
    library = tmp_path / "drawn" / "videos" / "videos"
    scripts = tmp_path / "drawn" / "videos" / "scripts" / "scripts"
    library.mkdir(parents=True)
    scripts.mkdir(parents=True)
    for name in ("one", "two"):
        (library / f"{name}.mp4").write_bytes(b"")
        (scripts / f"{name}.funscript").write_text("{}", encoding="utf-8")
    _a_library_whose_videos_never_answer(library, monkeypatch)
    room = tmp_path / "room" / "videos" / "videos"
    room.mkdir(parents=True)

    linked = integration_support._link_primary_samples(
        SimpleNamespace(paths=SimpleNamespace(main_funestra_library_dirs=[library]),
                        regen=SimpleNamespace(metadata_root=tmp_path / "drawn" / "videos" / "metadata")),
        room, metadata_root=tmp_path / "room" / "videos" / "metadata", kept=KeptCopies(tmp_path / "kept"),
        count=2)

    assert sorted(path.name for path in linked) == ["one.mp4", "two.mp4"]


def test_the_main_funestras_draw_takes_only_the_funscripted_videos(tmp_path, monkeypatch):
    library = tmp_path / "drawn" / "videos" / "videos"
    library.mkdir(parents=True)
    for name in ("played", "passed over"):
        (library / f"{name}.mp4").write_bytes(b"")
    machines_metadata_root = tmp_path / "drawn" / "videos" / "metadata"
    script = tmp_path / "drawn" / "played.funscript"
    script.write_text("{}", encoding="utf-8")
    judged_against = set()

    def matching_funscript(video, metadata_root):
        judged_against.add(metadata_root)
        return str(script) if Path(video).stem == "played" else None

    monkeypatch.setattr(integration_support, "matching_funscript", matching_funscript)
    room = tmp_path / "room" / "videos" / "videos"
    room.mkdir(parents=True)

    linked = integration_support._link_primary_samples(
        SimpleNamespace(paths=SimpleNamespace(main_funestra_library_dirs=[library]),
                        regen=SimpleNamespace(metadata_root=machines_metadata_root)),
        room, metadata_root=tmp_path / "room" / "videos" / "metadata", kept=KeptCopies(tmp_path / "kept"),
        count=2)

    assert [path.name for path in linked] == ["played.mp4"]
    assert judged_against == {machines_metadata_root}


def test_the_main_funestras_draw_passes_over_the_videos_a_model_made_and_the_headsets():
    items = Path("C:/example/items")
    feature = items / "enhanced/videos/2D/landscape/non_AI/full/films/scene one_topaz.mp4"
    made = items / "enhanced/videos/2D/landscape/AI/origenerator/A_Workflow/made one_topaz.mp4"
    headsets = items / "originals/videos/VR/equirect_180_sbs/non_AI/full/films/scene two.mp4"

    assert integration_support.kinos_flat_videos([feature, made, headsets]) == [feature]


def _a_funscripted_library(tmp_path, names) -> SimpleNamespace:
    library = tmp_path / "drawn" / "videos" / "videos"
    scripts = tmp_path / "drawn" / "videos" / "scripts" / "scripts"
    library.mkdir(parents=True)
    scripts.mkdir(parents=True)
    for name in names:
        (library / f"{name}.mp4").write_bytes(name.encode())
        (scripts / f"{name}.funscript").write_text("{}", encoding="utf-8")
    return SimpleNamespace(paths=SimpleNamespace(main_funestra_library_dirs=[library]),
                           regen=SimpleNamespace(metadata_root=tmp_path / "drawn" / "videos" / "metadata"))


def _draw(machines, tmp_path, kept, count):
    shutil.rmtree(tmp_path / "room", ignore_errors=True)
    room = tmp_path / "room" / "videos" / "videos"
    room.mkdir(parents=True)
    return integration_support._link_primary_samples(
        machines, room, metadata_root=tmp_path / "room" / "videos" / "metadata", kept=kept, count=count)


def _counting_copies(copied):
    def copy(src, dest, moved):
        copied.append(Path(src).name)
        shutil.copyfile(src, dest)
    return copy


def test_the_main_funestras_draw_plays_the_copies_kept_when_the_library_stops_answering(tmp_path):
    names = ["video one", "video two"]
    machines = _a_funscripted_library(tmp_path, names)
    integration_support.LISTED_THIS_RUN.clear()
    _draw(machines, tmp_path, KeptCopies(tmp_path / "kept"), count=2)
    integration_support.LISTED_THIS_RUN.clear()
    for video in machines.paths.main_funestra_library_dirs[0].iterdir():
        video.unlink()

    again = _draw(machines, tmp_path, KeptCopies(tmp_path / "kept"), count=2)

    assert sorted(path.name for path in again) == ["video one.mp4", "video two.mp4"]


def test_the_satellites_draw_plays_the_copies_kept_when_the_library_stops_answering(tmp_path):
    landscape = tmp_path / "library" / "landscape"
    landscape.mkdir(parents=True)
    for name in ("video one", "video two"):
        (landscape / f"{name}.mp4").write_bytes(name.encode())
    for run in ("run one", "run two"):
        (tmp_path / run).mkdir()
    integration_support.LISTED_THIS_RUN.clear()
    integration_support._link_sample_files(
        (landscape,), tmp_path / "run one", count=2, kept=KeptCopies(tmp_path / "kept"))
    integration_support.LISTED_THIS_RUN.clear()
    for video in landscape.iterdir():
        video.unlink()

    again = integration_support._link_sample_files(
        (landscape,), tmp_path / "run two", count=2, kept=KeptCopies(tmp_path / "kept"))

    assert sorted(path.name for path in again) == ["video one.mp4", "video two.mp4"]
    assert all(path.read_bytes() == path.stem.encode() for path in again)


def test_the_main_funestras_draw_copies_each_video_out_of_the_library_once(tmp_path):
    names = [f"video {number}" for number in range(3)]
    machines = _a_funscripted_library(tmp_path, names)
    copied = []

    first = _draw(machines, tmp_path, KeptCopies(tmp_path / "kept", copy=_counting_copies(copied)), count=3)
    again = _draw(machines, tmp_path, KeptCopies(tmp_path / "kept", copy=_counting_copies(copied)), count=3)

    assert sorted(copied) == sorted(f"{name}.mp4" for name in names)
    assert sorted(path.name for path in again) == sorted(path.name for path in first)
    assert all(path.read_bytes() == path.stem.encode() for path in again)


def test_each_run_adds_one_new_video_to_the_kept_ones_and_no_more(tmp_path):
    machines = _a_funscripted_library(tmp_path, [f"video {number}" for number in range(20)])
    copied = []
    first_run = KeptCopies(tmp_path / "kept", copy=_counting_copies(copied))
    _draw(machines, tmp_path, first_run, count=2)
    _draw(machines, tmp_path, first_run, count=2)
    copied_by_the_first_run = len(copied)

    next_run = KeptCopies(tmp_path / "kept", copy=_counting_copies(copied))
    drawn = _draw(machines, tmp_path, next_run, count=2)
    _draw(machines, tmp_path, next_run, count=2)

    assert copied_by_the_first_run == 2
    assert len(copied) == 3
    assert copied[-1] in {path.name for path in drawn}


def test_the_draw_keeps_no_more_copies_than_it_may(tmp_path):
    machines = _a_funscripted_library(tmp_path, [f"video {number}" for number in range(6)])
    for _ in range(5):
        _draw(machines, tmp_path, KeptCopies(tmp_path / "kept", kept_at_most=3), count=1)

    assert len(list((tmp_path / "kept").iterdir())) == 3


def test_the_main_funestras_draw_says_the_drive_stopped_when_a_copy_stands_still(tmp_path):
    machines = _a_funscripted_library(tmp_path, ["video one"])
    released = threading.Event()

    def stuck(src, dest, moved):
        released.wait()

    try:
        with pytest.raises(pytest.fail.Exception, match="copying a sample video out of the library moved nothing"):
            _draw(machines, tmp_path,
                  KeptCopies(tmp_path / "kept", copy=stuck, stall_s=0.05, now=a_ticking_clock()), count=1)
    finally:
        released.set()


def test_a_satellites_draw_never_waits_on_a_video_it_lists(tmp_path, monkeypatch):
    library = tmp_path / "drawn"
    library.mkdir()
    for name in ("one", "two"):
        (library / f"{name}.mp4").write_bytes(b"")
    _a_library_whose_videos_never_answer(library, monkeypatch)
    room = tmp_path / "room"
    room.mkdir()

    linked = integration_support._link_sample_files((library,), room, count=2, kept=KeptCopies(tmp_path / "kept"))

    assert sorted(path.name for path in linked) == ["one.mp4", "two.mp4"]


def test_a_satellites_draw_copies_one_new_video_a_run_and_plays_the_copies_kept(tmp_path):
    library = tmp_path / "drawn"
    library.mkdir()
    for name in ("one", "two", "three", "four"):
        (library / f"{name}.mp4").write_bytes(b"")
    copied = []

    def a_run(room_name):
        room = tmp_path / room_name
        room.mkdir()
        return integration_support._link_sample_files(
            (library,), room, count=2, kept=KeptCopies(tmp_path / "kept", copy=_counting_copies(copied)))

    a_run("first room")
    copied_by_the_first_run = len(copied)
    drawn = a_run("next room")

    assert copied_by_the_first_run == 2
    assert len(copied) == 3
    assert all(path.exists() for path in drawn)


def test_the_vr_test_draws_nothing_from_the_vr_library():
    vr_test = Path(integration_support.__file__).with_name("test_vr_funestras_integration.py")

    assert "vr.library_dirs" not in vr_test.read_text(encoding="utf-8")


def test_a_window_whose_median_hides_a_stall_is_not_quiet():
    quiet = [1.0] * 120
    hiding_a_stall = [1.0] * 80 + [40.0] * 39 + [428.0]

    assert window_is_quiet(quiet, budget_ms=11.1)
    assert not window_is_quiet(hiding_a_stall, budget_ms=11.1)
    assert sorted(hiding_a_stall)[len(hiding_a_stall) // 2] < 11.1, (
        "the window this rejects is one a median gate accepts"
    )


def test_a_quiet_window_tolerates_the_odd_frame():
    assert window_is_quiet([1.0] * 115 + [50.0] * 5, budget_ms=11.1)
    assert not window_is_quiet([1.0] * 50 + [50.0] * 70, budget_ms=11.1)


def test_the_stall_a_transition_costs_is_the_typical_pass_not_the_worst():
    a_machine_hiccup_on_one_pass = [[1.0, 78.7], [1.0, 90.6], [1.0, 91.7], [1.0, 628.0]]
    stalls_every_pass = [[1.0, 640.0], [1.0, 647.0], [1.0, 651.0], [1.0, 660.0]]

    assert stall_per_transition(a_machine_hiccup_on_one_pass) < 150.0
    assert stall_per_transition(stalls_every_pass) > 150.0


def test_a_status_read_that_caught_the_file_mid_replace_is_read_again():
    published = MainFunestraStatus(video="C:/example/scene one.mp4", duration_ms=61_000, paused=True)
    reads = iter([MainFunestraStatus(), published])

    assert published_status(lambda path: next(reads), Path("main_player_status.txt")) == published


def test_a_duration_read_refused_mid_replace_is_read_again(session, monkeypatch):
    session.config.main_funestra.status_file.parent.mkdir(parents=True, exist_ok=True)
    session.config.main_funestra.status_file.write_text("", encoding="utf-8")
    refusals = iter([PermissionError(13, "Permission denied")])

    def read(path):
        for refusal in refusals:
            raise refusal
        return {"video": "C:/example/scene one.mp4", "duration_ms": "61000"}

    monkeypatch.setattr(status_values, "STATUS_VALUES", status_values.StatusValues(read=read))

    assert session.read_main_funestra_status().duration_ms == 61_000


def test_a_replace_that_outlasts_one_retry_is_still_waited_out():
    published = MainFunestraStatus(video="C:/example/scene two.mp4", duration_ms=45_000, paused=True)
    reads = iter([MainFunestraStatus(), MainFunestraStatus(), MainFunestraStatus(), published])

    assert published_status(lambda path: next(reads), Path("main_player_status.txt")) == published


def test_a_record_that_stays_empty_comes_back_once_its_wait_is_spent():
    clock = [0.0]
    reads = []

    def read(path):
        assert len(reads) < 1000, "reading as fast as it can instead of pacing its reads"
        reads.append(path)
        return MainFunestraStatus()

    def sleep(seconds):
        clock[0] += seconds

    empty = published_status(read, Path("main_player_status.txt"), budget_s=1.0,
                             now=lambda: clock[0], sleep=sleep)

    assert empty == MainFunestraStatus()
    assert clock[0] >= 1.0


class TestThePositionAPausedFunestraSettlesOn:
    @staticmethod
    def _watched(positions):
        clock = [0.0]

        def read(path):
            return SimpleNamespace(position_ms=positions(clock[0]), paused=True)

        def watch(look, *, seconds, every_s):
            while not (seen := look()) and clock[0] < seconds:
                clock[0] += every_s
            return seen
        return read, watch

    def test_the_frame_mpv_shows_after_the_pause_is_reported_is_waited_for(self):
        read, watch = self._watched(lambda t: 3716 if t < 0.1 else 3733)

        assert paused_position(read, Path("portrait_status.txt"), watch=watch) == 3733

    def test_a_funestra_that_plays_on_is_reported_as_playing(self):
        read, watch = self._watched(lambda t: 3716 + round(t * 1000))

        with pytest.raises(AssertionError, match="paused satellite kept playing"):
            paused_position(read, Path("portrait_status.txt"), watch=watch)


class TestPostingADashboardCommand:
    def test_a_press_joins_one_still_queued_rather_than_wiping_it(self, session):
        session.write_dashboard_command("main_kino_activate")
        session.write_dashboard_command("genau_activate")

        queued = session.dashboard_cmd_file.read_text(encoding="utf-8").split()
        assert queued == ["main_kino_activate", "genau_activate"]

    def test_a_press_refused_mid_drain_is_pressed_again(self, session):
        with held_by_another_program(session.dashboard_cmd_file) as let_go:
            let_go_soon(let_go)
            session.write_dashboard_command("main_kino_activate")

        wait_until(lambda: the_words_in(session.dashboard_cmd_file) == ["main_kino_activate"])


def test_a_wait_that_runs_out_describes_how_things_stood_when_it_gave_up(session):
    stood = {"then": "as it began"}

    def not_yet() -> bool:
        stood["then"] = "as it gave up"
        return False

    with pytest.raises(AssertionError, match="as it gave up"):
        session.wait_until(not_yet, timeout=0.01, description=lambda: stood["then"])


def _module_scoped_fixtures(tree: ast.Module) -> set[str]:
    return {
        node.name for node in tree.body if isinstance(node, ast.FunctionDef)
        and any(isinstance(d, ast.Call) and any(
            k.arg == "scope" and getattr(k.value, "value", None) == "module" for k in d.keywords)
            for d in node.decorator_list)}


def _tests_left_to_a_reaped_shared_session(source: str) -> list[str]:
    tree = ast.parse(source)
    shared = _module_scoped_fixtures(tree)
    tests = [(node.name, bool(shared & {a.arg for a in node.args.args}))
             for node in tree.body
             if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")]
    first_on_its_own = next((i for i, (_name, on_shared) in enumerate(tests) if not on_shared),
                            len(tests))
    return [name for name, on_shared in tests[first_on_its_own:] if on_shared]


@pytest.mark.repo_check
def test_a_modules_shared_session_is_done_with_before_a_test_starts_one_of_its_own():
    for module in sorted((Path(__file__).parent / "integration").glob("test_*.py")):
        assert _tests_left_to_a_reaped_shared_session(
            module.read_text(encoding="utf-8")) == [], module.name


@pytest.mark.repo_check
def test_stub_apps_kept_in_strings_are_compiled_before_a_run_launches_them():
    sources = []
    for path in sorted((Path(__file__).resolve().parent / "integration").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if not isinstance(node, ast.Assign):
                continue
            named = getattr(node.targets[0], "id", "")
            if not named.endswith("_MAIN"):
                continue
            value = node.value
            literal = ast.literal_eval(
                value.args[0] if isinstance(value, ast.Call) else value)
            sources.append((f"{path.name}:{named}", textwrap.dedent(literal)))

    assert sources, "no stub app sources found to check"
    for where, source in sources:
        try:
            compile(source, where, "exec")
        except SyntaxError as broken:
            pytest.fail(f"{where} dies at import ({broken}), which a run reads as "
                        "waiting out an app that never answers")


_WHAT_RUNS_THE_RUN = frozenset({
    "coverage_map.py", "fix_session_notice.py", "fix_sessions.py",
    "hidden_desktop.py", "line_record.py", "main_verifier.py",
    "run_clock.py", "run_pulse.py", "session_lock.py"})
_WALL_READINGS = frozenset({"monotonic", "time", "perf_counter"})
_TIMED_WAITS = frozenset({"wait", "join", "communicate", "run"})


def _reads_the_wall(node: ast.AST) -> bool:
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr in _WALL_READINGS
            and isinstance(node.func.value, ast.Name) and node.func.value.id == "time")


def _counts_the_runs_seconds(timeout: ast.AST) -> bool:
    return (isinstance(timeout, ast.Call) and getattr(timeout.func, "id", "") == "min"
            and any(isinstance(bound, ast.Call) and getattr(bound.func, "attr", "") == "left"
                    for bound in timeout.args))


def _timeout_of(call: ast.Call, name: str) -> ast.AST | None:
    given = next((word.value for word in call.keywords if word.arg == "timeout"), None)
    first = call.args[0] if call.args else None
    if given is None and name in ("wait", "communicate"):
        return first
    if given is None and name == "join" and isinstance(getattr(first, "value", None), (int, float)):
        return first
    return given


def _sets_or_checks_a_wall_deadline(node: ast.AST) -> bool:
    if isinstance(node, ast.BinOp):
        return isinstance(node.op, ast.Add) and (_reads_the_wall(node.left) or _reads_the_wall(node.right))
    return isinstance(node, ast.Compare) and any(
        _reads_the_wall(part) for satellite in (node.left, *node.comparators) for part in ast.walk(satellite))


def _waits_on_the_wall(tree: ast.AST) -> list[int]:
    found = []
    for node in ast.walk(tree):
        if _sets_or_checks_a_wall_deadline(node):
            found.append(node.lineno)
        elif isinstance(node, ast.Call):
            name = getattr(node.func, "attr", getattr(node.func, "id", ""))
            timeout = _timeout_of(node, name) if name in _TIMED_WAITS else None
            if name == "wait_for_window_by_title" or (
                    timeout is not None and not _counts_the_runs_seconds(timeout)):
                found.append(node.lineno)
    return found


@pytest.mark.repo_check
def test_no_check_waits_in_the_walls_seconds():
    integration = Path(integration_support.__file__).parent
    waits = {path.name: lines for path in sorted(integration.glob("*.py"))
             if path.name not in _WHAT_RUNS_THE_RUN
             and (lines := _waits_on_the_wall(ast.parse(path.read_text(encoding="utf-8"))))}

    assert waits == {}, (
        "these lines wait in the wall's seconds, which a run that other work starves spends "
        f"without running; wait through seen_within and the helpers built on it: {waits}")


def _calls_os(node: ast.AST, name: str) -> bool:
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name) and node.func.value.id == "os"
            and node.func.attr == name)


def _videos_made_in(function: ast.AST) -> set[str]:
    return {target.id for node in ast.walk(function)
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)
            and getattr(node.value.func, "id", "") == "video_of_a_test_pattern"
            for target in node.targets if isinstance(target, ast.Name)}


def _links_or_dates_what_it_did_not_make(tree: ast.AST) -> list[int]:
    found = set()
    for function in ast.walk(tree):
        if not isinstance(function, ast.FunctionDef):
            continue
        made = _videos_made_in(function)
        found |= {node.lineno for node in ast.walk(function)
                  if _calls_os(node, "link") or (_calls_os(node, "utime") and not (
                      node.args and isinstance(node.args[0], ast.Name)
                      and node.args[0].id in made))}
    return sorted(found)


@pytest.mark.repo_check
def test_no_check_links_a_file_or_dates_any_but_a_video_it_made():
    integration = Path(integration_support.__file__).parent
    reaches = {path.name: lines for path in sorted(integration.glob("*.py"))
               if path.name != "integration_support.py"
               and (lines := _links_or_dates_what_it_did_not_make(
                   ast.parse(path.read_text(encoding="utf-8"))))}

    assert reaches == {}, (
        "a hard link to a library clip shares that clip's dates, so a date set through one "
        "rewrites his library; date only a clip the check made with video_of_a_test_pattern: "
        f"{reaches}")


_WHAT_A_FUNESTRA_IS_TOLD_THROUGH = ("paused", "playlist", "hud", "radio")


def _writes_a_funestra_reads_without_ringing(tree: ast.AST) -> list[int]:
    return sorted(
        node.lineno for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        and node.func.attr in ("write_text", "write_bytes")
        and any(told in ast.unparse(node.func.value).lower()
                for told in _WHAT_A_FUNESTRA_IS_TOLD_THROUGH))


@pytest.mark.repo_check
def test_a_check_tells_a_funestra_through_the_writers_that_ring_its_bell():
    integration = Path(integration_support.__file__).parent
    unrung = {path.name: lines for path in sorted(integration.glob("*.py"))
              if (lines := _writes_a_funestra_reads_without_ringing(
                  ast.parse(path.read_text(encoding="utf-8"))))}

    assert unrung == {}, (
        "a Funestra reads its paused flag, list, HUD and Radio only when their bells ring, "
        "so a file written with write_text is never read; write it as the apps do "
        f"(write_flag_file, write_playlist_file, replace_despite_readers): {unrung}")


def test_a_worktree_without_the_machines_config_borrows_the_primary_checkouts(tmp_path, monkeypatch):
    monkeypatch.setattr(integration_support, "DEFAULT_CONFIG_PATH",
                        tmp_path / "worktree" / "fun_time_config.json")
    monkeypatch.setattr(integration_support, "primary_checkout_of", lambda _checkout: tmp_path / "primary")

    assert integration_support.the_machines_config_path() == tmp_path / "primary" / "fun_time_config.json"


def test_a_port_of_the_machines_is_never_taken_however_free_it_is_right_now():
    offered = iter([OSR2_SLOT_PORT, 49999])

    class Probe:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def bind(self, _address):
            pass

        def getsockname(self):
            return ("127.0.0.1", next(offered))

    with patch.object(integration_support.socket, "socket", lambda *_args: Probe()):
        assert integration_support._free_udp_port() == 49999


def test_a_runs_osr2_slot_lands_on_none_of_the_machines_ports():
    closed = []
    slots = iter([SimpleNamespace(port=AUDIO_COMPANION_PORT, close=lambda: closed.append(True)),
                  SimpleNamespace(port=49998, close=lambda: None)])

    with patch.object(integration_support, "TheRunsOsr2", lambda: next(slots)):
        port = integration_support._a_slot_of_the_runs_own()

    integration_support._the_runs_osr2s.pop(port)
    assert port == 49998
    assert closed == [True]
