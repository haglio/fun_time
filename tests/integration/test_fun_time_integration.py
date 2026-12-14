from __future__ import annotations

import json
import os
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
from app_support.file_channel import read_key_values, write_flag
from app_support.flick_folder import flat_flicks_in, flicks_folder_in
from app_support.funscript import document, write
from app_support.win32 import Win32Windows
from funestra.file_channel import append_command
from funestra.funestra_controls import SEEK_STEP_MS
from funestra.funestra_verbs import LOCK_OFF, RELOAD_PLAYLIST, SET_SPEED, play_file
from funestra.genau import ROBOT_HAND
from funestra.playlist import PlaylistItem
from funestra.robot_hand import travel_cap

from fun_time.config import SatelliteChannel
from fun_time.fun_time_funestras import FunTimeFunestra
from fun_time.funestra_status import (
    MainFunestraStatus,
    read_genau_status,
    read_main_funestra_status,
)
from fun_time.satellite_control import SatelliteStatus, read_satellite_status
from fun_time.shared_state import read_shared_state, shared_state_path
from fun_time.voice_commands import format_spoken_command
from fun_time.win32 import (
    find_window_by_title,
    is_window_minimized,
    is_window_topmost,
)
from fun_time.win32_process import is_process_alive
from fun_time.windows_bridge_sequencer import _resolve_satellite_hwnds
from main_funestra.snippet_controller import SnippetState
from tests.made_up_genau import made_up_genau, point_the_shared_settings_at

from . import run_clock
from .integration_support import (
    COMMAND_BUDGET_S,
    QUIT_BUDGET_S,
    START_BUDGET_S,
    FunTimeIntegrationSession,
    build_integration_config,
    build_integration_temp_root,
    let_seconds_pass,
    paused_position,
    published_status,
    seen_within,
    senders,
    tcode_heard,
    the_runs_osr2,
    video_of_a_test_pattern,
)
from .osr2_moves_heard import moves_heard_on_time
from .run_clock import Budget, OnTimeClock

pytestmark = pytest.mark.skipif(
    sys.platform != "win32",
    reason="Fun Time integration tests require Windows",
)


@pytest.fixture(scope="module")
def shared_integration_session():
    temp_root = build_integration_temp_root()
    config_path = build_integration_config(temp_root)
    session = FunTimeIntegrationSession(config_path)
    try:
        session.start()
        yield session
    finally:
        session.stop()


@pytest.fixture
def isolated_integration_session():
    temp_root = build_integration_temp_root()
    config_path = build_integration_config(temp_root)
    session = FunTimeIntegrationSession(config_path)
    try:
        session.start()
        yield session
    finally:
        session.stop()


def test_fun_time_startup_runtime_smoke(shared_integration_session: FunTimeIntegrationSession):
    assert shared_integration_session.windows_bridge_log.exists()
    assert shared_integration_session.orchestrator_log.exists()


def _told_the_hosted_app(session: FunTimeIntegrationSession) -> str:
    told = session.config.paths.state_dir / "origenerator_stub.log"
    return told.read_text(encoding="utf-8") if told.exists() else ""


@pytest.mark.parametrize("satellite", ["portrait", "landscape"])
def test_fun_time_a_lock_pressed_on_a_satellite_locks_its_window_and_is_told_to_the_app(
        shared_integration_session: FunTimeIntegrationSession, satellite: str):
    shared_integration_session.write_dashboard_command(f"{satellite}_lock")
    shared_integration_session.wait_for_new_log(f"Locked {satellite} satellite")

    assert seen_within(
        lambda: f"told {satellite}_lock".upper() in _told_the_hosted_app(
            shared_integration_session).upper(), seconds=COMMAND_BUDGET_S)


def test_fun_time_omnipause_toggle_flow(shared_integration_session: FunTimeIntegrationSession):
    shared_integration_session.write_dashboard_command("omnipause_toggle")
    shared_integration_session.wait_for_new_log("OmniPause: entering")

    shared_integration_session.write_dashboard_command("omnipause_toggle")
    shared_integration_session.wait_for_new_log("OmniPause: leaving")


def test_fun_time_favorites_toggle_flow(shared_integration_session: FunTimeIntegrationSession):
    shared_integration_session.write_dashboard_command("favorites_toggle")
    shared_integration_session.wait_for_new_log("Favorites on: main")

    shared_integration_session.write_dashboard_command("favorites_toggle")
    shared_integration_session.wait_for_new_log("Favorites off: main")


def test_fun_time_genau_toggle_flow(shared_integration_session: FunTimeIntegrationSession):
    s = shared_integration_session
    s.write_dashboard_command("genau_activate")
    s.wait_for_new_log("Switched to genau mode")

    s.wait_until(
        lambda: s.config.genau.paused_file.read_text(encoding="utf-8") == "0",
        description="Genau paused file to flip off (active)",
    )
    s.wait_until(
        lambda: s.config.main_funestra.paused_file.read_text(encoding="utf-8") == "1",
        description="the Main Funestra paused file to flip on (inactive)",
    )

    s.write_dashboard_command("main_kino_activate")
    s.wait_for_new_log("Switched to kino mode")

    s.wait_until(
        lambda: s.config.main_funestra.paused_file.read_text(encoding="utf-8") == "0",
        description="the Main Funestra paused file to flip back off (active)",
    )
    assert s.config.genau.paused_file.read_text(encoding="utf-8") == "0"


def _osr2_still(heights: list[float]) -> bool:
    return bool(heights) and max(heights) - min(heights) < 0.02


def _osr2_swinging(heights: list[float]) -> bool:
    return bool(heights) and max(heights) - min(heights) > 0.3


def _osr2_heights(sink: int, *, seconds: float) -> list[float]:
    return [height for _at, _sender, height in tcode_heard(sink, seconds=seconds)]


def _osr2_heard_until(sink: int, shows) -> list[float]:
    budget = Budget(COMMAND_BUDGET_S)
    heard = _osr2_heights(sink, seconds=3)
    while not shows(heard) and not budget.expired():
        heard = _osr2_heights(sink, seconds=3)
    return heard


def _wait_for_genau_to_say(session: FunTimeIntegrationSession, **fields: int) -> None:
    wanted = {key: str(value) for key, value in fields.items()}

    def saying() -> bool:
        try:
            said = read_key_values(session.config.genau.status_file)
        except (OSError, ValueError):
            return False
        return all(said.get(key, "").strip() == value for key, value in wanted.items())

    session.wait_until(saying, description=f"Genau's status to say {wanted}")


def test_fun_time_the_max_intensity_pushes_the_robot_hand_down_and_leaves_it_there(
    shared_integration_session: FunTimeIntegrationSession,
):
    s = shared_integration_session
    sink = s.config.osr2_slot_port
    s.write_dashboard_command("genau_activate")
    s.wait_for_new_log("Switched to genau mode")
    try:
        for command in ("play", "robot_hand_amp_100", "robot_hand_speed_50"):
            s.write_dashboard_command(command)
        swinging = _osr2_heard_until(sink, _osr2_swinging)
        s.write_dashboard_command("max_intensity_0")
        held = _osr2_heard_until(sink, _osr2_still)
        _wait_for_genau_to_say(s, max_intensity=0)
        s.write_dashboard_command("max_intensity_100")
        _wait_for_genau_to_say(s, max_intensity=100)
        left_where_it_pushed = _osr2_heights(sink, seconds=3)
        for command in ("robot_hand_amp_100", "robot_hand_speed_50"):
            s.write_dashboard_command(command)
        free = _osr2_heard_until(sink, _osr2_swinging)
    finally:
        s.write_dashboard_command("max_intensity_100")
        s.write_dashboard_command("main_kino_activate")
        s.wait_for_new_log("Switched to kino mode")

    assert _osr2_swinging(swinging), swinging
    assert _osr2_still(held), held
    assert _osr2_still(left_where_it_pushed), left_where_it_pushed
    assert _osr2_swinging(free), free


def _in_kino_mode_and_out_of_omnipause(s: FunTimeIntegrationSession) -> None:
    s.write_dashboard_command("main_kino_activate")
    s.write_dashboard_command("play")


def test_fun_time_the_max_intensity_holds_a_funscript_down_through_its_gaps_too(
    shared_integration_session: FunTimeIntegrationSession,
):
    s = shared_integration_session
    sink = s.config.osr2_slot_port
    _in_kino_mode_and_out_of_omnipause(s)
    if not s.read_main_funestra_status().has_funscript:
        s.write_dashboard_command("main_funestra_next_funscripted")
    s.wait_until(lambda: s.read_main_funestra_status().has_funscript,
                 description="the Main Funestra to play a video with a funscript")
    try:
        free = _osr2_heard_until(sink, _osr2_swinging)
        s.write_dashboard_command("max_intensity_0")
        held = _osr2_heard_until(sink, _osr2_still)
        still_after = _osr2_heights(sink, seconds=10)
    finally:
        s.write_dashboard_command("max_intensity_100")

    assert _osr2_swinging(free), free
    assert _osr2_still(held), held
    assert _osr2_still(still_after), still_after


_MOVES_TO_JUDGE = 10
_ROUNDS_OF_CLICKING_AT_MOST = 8
_SLACK_IN_WHEN_A_LINE_IS_HEARD = 0.01


def _moves_heard_on_time_while_next_is_clicked_rapidly(
        s: FunTimeIntegrationSession, osr2) -> dict[str, list[float]]:
    osr2.take()
    with OnTimeClock(slack_s=_SLACK_IN_WHEN_A_LINE_IS_HEARD) as on_time:
        osr2.time_lines_on(on_time.wall)
        try:
            for command in ("main_next", "main_funestra_next_funscripted") * 10:
                s.write_dashboard_command(command)
                let_seconds_pass(0.4)
            let_seconds_pass(2.0)
            heard = osr2.take_on_the_wall()
        finally:
            osr2.time_lines_on(run_clock.now)
    return moves_heard_on_time(heard, on_time)


def test_fun_time_clicking_next_rapidly_never_moves_the_osr2_faster_than_the_max_intensity(
    shared_integration_session: FunTimeIntegrationSession,
):
    s = shared_integration_session
    osr2 = the_runs_osr2(s.config.osr2_slot_port)
    main = FunTimeFunestra.MAIN.label
    _in_kino_mode_and_out_of_omnipause(s)
    s.write_dashboard_command("main_take_osr2")
    s.write_dashboard_command("max_intensity_37")
    try:
        s.write_dashboard_command("main_funestra_next_funscripted")
        s.wait_until(lambda: main in senders(tcode_heard(osr2.port, seconds=1)),
                     description="the Main Funestra's funscript to drive the OSR2")
        judged: list[float] = []
        for _round in range(_ROUNDS_OF_CLICKING_AT_MOST):
            judged += _moves_heard_on_time_while_next_is_clicked_rapidly(s, osr2).get(main, [])
            if len(judged) >= _MOVES_TO_JUDGE:
                break
    finally:
        s.write_dashboard_command("max_intensity_100")

    print(f"cap {travel_cap(37):.0f}, {len(judged)} moves heard on time, "
          f"fastest {max(judged, default=0):.0f}")
    assert len(judged) >= _MOVES_TO_JUDGE, judged
    assert max(judged) < travel_cap(37) * 1.5, judged


def test_fun_time_mode_switch_keeps_the_one_main_funestra_window_up_and_topmost(
        shared_integration_session: FunTimeIntegrationSession):
    s = shared_integration_session

    s.wait_until(
        lambda: find_window_by_title("Main Funestra", exact=True) != 0,
        description="the Main Funestra window to exist in kino mode",
    )
    main_funestra_hwnd = find_window_by_title("Main Funestra", exact=True)
    s.wait_until(
        lambda: is_window_topmost(main_funestra_hwnd) and not is_window_minimized(main_funestra_hwnd),
        description="the Main Funestra to be restored and topmost in kino mode",
    )
    assert find_window_by_title("Genau") == 0, "Genau opened a window of its own"

    for command, mode, held in (("genau_activate", "genau", "1"),
                                ("main_kino_activate", "kino", "0")):
        s.write_dashboard_command(command)
        s.wait_for_new_log(f"Switched to {mode} mode")
        s.wait_until(
            lambda held=held: s.config.main_funestra.paused_file.read_text(encoding="utf-8") == held,
            description=f"Kino's video to be {'held' if held == '1' else 'playing'} in {mode} mode",
        )
        assert _stays_up_and_topmost(main_funestra_hwnd, seconds=1.0), (
            f"the Main Funestra window left the screen switching to {mode} mode")
        assert find_window_by_title("Genau") == 0, "a second window took the main slot"


def _satellite_windows(session: FunTimeIntegrationSession) -> tuple[int, int]:
    pids = session.read_child_pids()
    return _resolve_satellite_hwnds(pids["portrait_pid"], pids["landscape_pid"])


def test_fun_time_the_funestras_leave_alt_tab(
        shared_integration_session: FunTimeIntegrationSession):
    s = shared_integration_session
    windows = Win32Windows()
    s.wait_until(lambda: find_window_by_title("Main Funestra", exact=True) != 0,
                 description="the Main Funestra window to exist")
    main_funestra_hwnd = find_window_by_title("Main Funestra", exact=True)
    portrait_hwnd, landscape_hwnd = _satellite_windows(s)
    for hwnd, name in ((main_funestra_hwnd, "the Main Funestra"), (portrait_hwnd, "the Portrait Satellite"),
                       (landscape_hwnd, "the Landscape Satellite")):
        s.wait_until(lambda hwnd=hwnd: windows.kept_out_of_alt_tab(hwnd),
                     description=f"{name} to leave Alt+Tab")


def _stays_up_and_topmost(hwnd: int, *, seconds: float) -> bool:
    return not seen_within(lambda: is_window_minimized(hwnd) or not is_window_topmost(hwnd),
                           seconds=seconds, every_s=0.02)


def test_fun_time_omnipause_while_genau_mode(shared_integration_session: FunTimeIntegrationSession):
    shared_integration_session.write_dashboard_command("genau_activate")
    shared_integration_session.wait_for_new_log("Switched to genau mode")

    shared_integration_session.write_dashboard_command("omnipause_toggle")
    shared_integration_session.wait_for_new_log("OmniPause: entering")
    shared_integration_session.wait_until(
        lambda: shared_integration_session.config.genau.paused_file.read_text(encoding="utf-8") == "1",
        description="Genau paused file to flip on",
    )

    shared_integration_session.write_dashboard_command("omnipause_toggle")
    shared_integration_session.wait_for_new_log("OmniPause: leaving")
    shared_integration_session.wait_until(
        lambda: shared_integration_session.config.genau.paused_file.read_text(encoding="utf-8") == "0",
        description="Genau paused file to flip off",
    )

    shared_integration_session.write_dashboard_command("main_kino_activate")
    shared_integration_session.wait_for_new_log("Switched to kino mode")


def test_fun_time_omnipause_pauses_genau_and_keeps_the_main_funestra_running(
        shared_integration_session: FunTimeIntegrationSession):
    s = shared_integration_session
    rh_pid = s.read_child_pids()["main_funestra_pid"]
    assert is_process_alive(rh_pid), "the Main Funestra should be alive before test"

    s.write_dashboard_command("genau_activate")
    s.wait_for_new_log("Switched to genau mode")

    s.write_dashboard_command("omnipause_toggle")
    s.wait_for_new_log("OmniPause: entering")
    s.wait_until(
        lambda: s.config.genau.paused_file.read_text(encoding="utf-8") == "1",
        description="Genau paused file to flip on",
    )

    assert is_process_alive(rh_pid), (
        "the Main Funestra died during omnipause — Esc should pause Genau, not close it"
    )

    s.write_dashboard_command("omnipause_toggle")
    s.wait_for_new_log("OmniPause: leaving")

    assert is_process_alive(rh_pid), "Genau should survive leaving omnipause"

    s.write_dashboard_command("main_kino_activate")
    s.wait_for_new_log("Switched to kino mode")


def test_fun_time_omnipause_drops_satellites_from_topmost(shared_integration_session: FunTimeIntegrationSession):
    s = shared_integration_session
    _in_kino_mode_and_out_of_omnipause(s)

    portrait_hwnd, landscape_hwnd = _satellite_windows(s)
    assert portrait_hwnd, "Portrait satellite window must be resolvable"
    assert landscape_hwnd, "Landscape satellite window must be resolvable"

    s.wait_until(
        lambda: is_window_topmost(portrait_hwnd) and is_window_topmost(landscape_hwnd),
        description="Portrait + Landscape satellites to be topmost before OmniPause",
    )

    s.write_dashboard_command("omnipause_toggle")
    s.wait_for_new_log("OmniPause: entering")
    s.wait_until(
        lambda: not is_window_topmost(portrait_hwnd),
        description="Portrait satellite to leave the topmost band on OmniPause enter",
    )
    s.wait_until(
        lambda: not is_window_topmost(landscape_hwnd),
        description="Landscape satellite to leave the topmost band on OmniPause enter",
    )

    s.write_dashboard_command("omnipause_toggle")
    s.wait_for_new_log("OmniPause: leaving")


def test_fun_time_omnipause_freezes_the_satellites(
    shared_integration_session: FunTimeIntegrationSession,
):
    s = shared_integration_session
    portrait_status = s.config.paths.state_dir / "portrait_status.txt"
    landscape_status = s.config.paths.state_dir / "landscape_status.txt"

    _in_kino_mode_and_out_of_omnipause(s)
    s.wait_until(
        lambda: not read_satellite_status(portrait_status).paused,
        description="Portrait satellite to be playing before OmniPause",
    )

    s.write_dashboard_command("omnipause_toggle")
    s.wait_for_new_log("OmniPause: entering")
    s.wait_until(
        lambda: read_satellite_status(portrait_status).paused,
        description="Portrait satellite to report paused under OmniPause",
    )
    s.wait_until(
        lambda: read_satellite_status(landscape_status).paused,
        description="Landscape satellite to report paused under OmniPause",
    )
    pos_a = paused_position(read_satellite_status, portrait_status)
    let_seconds_pass(1.2)
    pos_b = published_status(read_satellite_status, portrait_status).position_ms
    assert pos_b == pos_a, f"paused satellite kept playing ({pos_a} -> {pos_b})"

    s.write_dashboard_command("omnipause_toggle")
    s.wait_for_new_log("OmniPause: leaving")


def test_fun_time_the_satellites_take_the_main_funestras_playback_speed(
    shared_integration_session: FunTimeIntegrationSession,
):
    s = shared_integration_session
    statuses = [s.config.paths.state_dir / f"{satellite}_status.txt"
                for satellite in ("portrait", "landscape")]
    _in_kino_mode_and_out_of_omnipause(s)
    s.wait_until(
        lambda: s.read_main_funestra_status().video != "" and s.read_main_funestra_status().speed == 1.0,
        description="the Main Funestra to be playing at normal speed",
    )

    s.write_dashboard_command("main_funestra_speed_150")
    s.wait_until(
        lambda: all(read_satellite_status(status).speed == 1.5 for status in statuses),
        description="both satellites to take the Main Funestra's one and a half speed",
    )

    s.write_dashboard_command("main_funestra_speed_100")
    s.wait_until(
        lambda: all(read_satellite_status(status).speed == 1.0 for status in statuses),
        description="both satellites back at normal speed with the Main Funestra",
    )


NUDGE_SLACK_MS = 1_000
_LONG_ENOUGH_TO_NUDGE_EACH_WAY_S = 60


def _loaded_and_playing(status: MainFunestraStatus) -> bool:
    return status.video != "" and status.duration_ms > 0 and not status.paused


def _main_funestra_playing_in_kino_mode(session: FunTimeIntegrationSession) -> None:
    _in_kino_mode_and_out_of_omnipause(session)
    session.wait_until(
        lambda: _loaded_and_playing(session.read_main_funestra_status()),
        description="the Main Funestra to be playing a loaded video in kino mode",
    )


@contextmanager
def _main_funestra_held_still(session: FunTimeIntegrationSession):
    paused_file = session.config.main_funestra.paused_file
    try:
        session.wait_until(
            lambda: write_flag(paused_file, True) and session.read_main_funestra_status().paused,
            description="the Main Funestra to hold still",
        )
        yield
    finally:
        session.wait_until(lambda: write_flag(paused_file, False),
                           description="the Main Funestra's paused flag to be lifted")


def _clip_removed_with_its_session(session: FunTimeIntegrationSession, name: str, *,
                                   size: str, seconds: float) -> Path:
    return video_of_a_test_pattern(session.config.config_path.parent / name, size=size, seconds=seconds)


def _nudge(session: FunTimeIntegrationSession, command: str, *, by_ms: int) -> None:
    before = session.read_main_funestra_status()
    aim = min(max(before.position_ms + by_ms, 0), before.duration_ms)
    session.write_dashboard_command(command)
    session.wait_until(
        lambda: abs(session.read_main_funestra_status().position_ms - aim) <= NUDGE_SLACK_MS,
        description=lambda: (f"{command} to move the held Main Funestra from {before.position_ms} ms "
                             f"to {aim} ms; it reads {session.read_main_funestra_status().position_ms}"),
    )


def test_fun_time_main_funestra_nudge_seeks_playback(
    shared_integration_session: FunTimeIntegrationSession,
):
    s = shared_integration_session
    video = _clip_removed_with_its_session(s, "one minute.mp4", size="640x360",
                                           seconds=_LONG_ENOUGH_TO_NUDGE_EACH_WAY_S)
    _main_funestra_playing_in_kino_mode(s)
    append_command(s.config.main_funestra.cmd_file, play_file(PlaylistItem(video)))
    try:
        s.wait_until(
            lambda: _loaded_and_playing(s.read_main_funestra_status())
            and Path(s.read_main_funestra_status().video).resolve() == video.resolve(),
            description="the Main Funestra to be playing the test clip",
        )
        with _main_funestra_held_still(s):
            _nudge(s, "main_nudge_next", by_ms=SEEK_STEP_MS)
            _nudge(s, "main_nudge_prev", by_ms=-SEEK_STEP_MS)
    finally:
        append_command(s.config.main_funestra.cmd_file, RELOAD_PLAYLIST)


def _flashed_since(session: FunTimeIntegrationSession, count: int) -> list[tuple[str, str]]:
    return [(flashed.message, flashed.source) for flashed in session.messages_flashed_from_the_log()[count:]]


def _said_to_the_portrait_funestra(session: FunTimeIntegrationSession, command: str,
                                   said: str) -> int:
    flashed_before = len(session.messages_flashed_from_the_log())
    session.write_dashboard_command(
        format_spoken_command(command, spoken_at=time.monotonic(), said=said))
    return flashed_before


def _refused_in_place(session: FunTimeIntegrationSession, portrait: SatelliteChannel,
                      command: str, said: str, warning: str) -> None:
    held_ms = read_satellite_status(portrait.status_file).position_ms
    flashed_before = _said_to_the_portrait_funestra(session, command, said)
    session.wait_until(
        lambda: (warning, "portrait") in _flashed_since(session, flashed_before),
        description=lambda: f'"{warning}" over the Portrait Funestra; it flashed '
                            f"{_flashed_since(session, flashed_before)}",
    )
    assert _flashed_since(session, flashed_before)[:2] == [(said, "portrait"), (warning, "portrait")]
    assert not seen_within(
        lambda: abs(read_satellite_status(portrait.status_file).position_ms - held_ms)
        > NUDGE_SLACK_MS,
        seconds=2.0,
    ), read_satellite_status(portrait.status_file)


_LONGER_THAN_THE_STEP_IT_REFUSES_TWICE_S = 20


def test_fun_time_a_spoken_step_back_too_early_stays_put_and_a_step_with_room_reaches_the_app(
    shared_integration_session: FunTimeIntegrationSession,
):
    s = shared_integration_session
    portrait = s.config.satellite(FunTimeFunestra.PORTRAIT)
    video = _clip_removed_with_its_session(s, "twenty seconds.mp4", size="360x640",
                                           seconds=_LONGER_THAN_THE_STEP_IT_REFUSES_TWICE_S)
    s.write_dashboard_command("play")
    append_command(portrait.cmd_file, play_file(PlaylistItem(video)))
    try:
        s.wait_until(
            lambda: _showing(portrait) == video.resolve()
            and read_satellite_status(portrait.status_file).position_ms >= 4_000,
            description="the Portrait Funestra four seconds into the test clip",
        )
        start_ms = _held_still(s, portrait).position_ms
        assert start_ms < SEEK_STEP_MS, start_ms

        _refused_in_place(s, portrait, "portrait_nudge_prev", "portrait back",
                          "Less than 10s into this video")
        _said_to_the_portrait_funestra(s, "portrait_nudge_next", "portrait skip")
        s.wait_until(
            lambda: "told portrait_nudge_next".upper() in _told_the_hosted_app(s).upper(),
            description="the skip with room to go to reach the hosted app, whose step it is",
        )
    finally:
        write_flag(portrait.paused_file, False)
        append_command(portrait.cmd_file, RELOAD_PLAYLIST)


def test_fun_time_main_funestra_record_snippet_cancel_cycle(shared_integration_session: FunTimeIntegrationSession):
    s = shared_integration_session
    _main_funestra_playing_in_kino_mode(s)
    with _main_funestra_held_still(s):
        assert s.read_main_funestra_status().snippet_state is SnippetState.NORMAL

        s.write_dashboard_command("main_funestra_record_tap")
        s.wait_until(
            lambda: s.read_main_funestra_status().snippet_state is SnippetState.RECORDING,
            description="the Main Funestra to enter recording state",
        )

        s.write_dashboard_command("main_funestra_record_tap")
        s.wait_until(
            lambda: s.read_main_funestra_status().snippet_state is SnippetState.REPEATING,
            description="the Main Funestra to start repeating its snippet",
        )

        s.write_dashboard_command("main_funestra_snippet_cancel")
        s.wait_until(
            lambda: s.read_main_funestra_status().snippet_state is SnippetState.NORMAL,
            description="the Main Funestra to return to normal state",
        )


def test_fun_time_kino_mode_comes_back_to_the_video_main_funestra_was_showing(shared_integration_session: FunTimeIntegrationSession):
    s = shared_integration_session

    main_funestra_video_before = s.read_main_funestra_status().video
    assert main_funestra_video_before, "expected the Main Funestra to be playing before switching to genau"

    s.write_dashboard_command("genau_activate")
    s.wait_for_new_log("Switched to genau mode")
    s.write_dashboard_command("main_kino_activate")
    s.wait_for_new_log("Switched to kino mode")

    s.wait_until(
        lambda: s.read_main_funestra_status().video == main_funestra_video_before,
        description="the Main Funestra to come back on the video it was showing",
    )

    s.write_dashboard_command("main_nudge_next")
    s.wait_for_new_log("Dispatching command: main_nudge_next")


def _swinging_script(path: Path) -> Path:
    write(path, document([{"at": ms, "pos": 0 if ms % 2000 == 0 else 100}
                          for ms in range(0, 3_600_000, 1000)], duration_seconds=3600))
    return path


def _script_that_starts_in_ten_hours(path: Path) -> Path:
    write(path, document([{"at": 36_000_000, "pos": 50}], duration_seconds=36_000))
    return path


@contextmanager
def _the_portrait_funestra_driving_the_osr2(s: FunTimeIntegrationSession, tmp_path: Path):
    portrait = s.config.satellite(FunTimeFunestra.PORTRAIT)
    s.wait_until(lambda: bool(read_satellite_status(portrait.status_file).video)
                 and not read_satellite_status(portrait.status_file).paused,
                 description="the Portrait Funestra playing a video")
    video = Path(read_satellite_status(portrait.status_file).video)
    try:
        s.write_dashboard_command("portrait_take_osr2")
        append_command(portrait.cmd_file,
                       play_file(PlaylistItem(video, _swinging_script(tmp_path / "swings.funscript"))))
        s.write_dashboard_command("portrait_lock")
        s.wait_for_new_log("Locked portrait satellite")
        s.wait_until(lambda: read_satellite_status(portrait.status_file).funscript_driving,
                     description="the Portrait Funestra's funscript to be driving")
        s.wait_until(lambda: FunTimeFunestra.PORTRAIT.label in senders(
            tcode_heard(s.config.osr2_slot_port, seconds=1)),
            description="the OSR2 to hear the Portrait Funestra")
        yield portrait, video
    finally:
        s.write_dashboard_command("main_take_osr2")
        if read_satellite_status(portrait.status_file).locked:
            append_command(portrait.cmd_file, LOCK_OFF)
        append_command(portrait.cmd_file, RELOAD_PLAYLIST)


def test_fun_time_a_satellite_with_the_osr2_drives_it_from_its_videos_funscript(
    shared_integration_session: FunTimeIntegrationSession, tmp_path: Path,
):
    s = shared_integration_session
    sink = s.config.osr2_slot_port
    before = senders(tcode_heard(sink, seconds=2))
    with _the_portrait_funestra_driving_the_osr2(s, tmp_path) as (portrait, video):
        scripted = senders(tcode_heard(sink, seconds=4))
        assert list(scripted) == [FunTimeFunestra.PORTRAIT.label], (before, scripted)
        ((_moves, _first, _last, lowest, highest),) = scripted.values()
        assert highest - lowest > 0.5, scripted

        s.write_dashboard_command("speed_up")
        s.wait_until(lambda: read_satellite_status(portrait.status_file).speed > 1.0,
                     description="the speed nudge to reach the Portrait Funestra")
        append_command(portrait.cmd_file, f"{SET_SPEED} 1")

        append_command(portrait.cmd_file, play_file(PlaylistItem(
            video, _script_that_starts_in_ten_hours(tmp_path / "later.funscript"))))
        s.wait_until(lambda: not read_satellite_status(portrait.status_file).funscript_driving,
                     description="the Portrait Funestra to reach a stretch with no funscript")
        let_seconds_pass(2.0)
        resting = senders(tcode_heard(sink, seconds=4))
        assert resting, resting
        assert FunTimeFunestra.PORTRAIT.label not in resting, resting


def test_fun_time_the_osr2_taken_back_under_omnipause_hears_only_the_robot_hand_after_it(
    shared_integration_session: FunTimeIntegrationSession, tmp_path: Path,
):
    s = shared_integration_session
    sink = s.config.osr2_slot_port
    s.write_dashboard_command("genau_activate")
    s.wait_for_new_log("Switched to genau mode")
    try:
        with _the_portrait_funestra_driving_the_osr2(s, tmp_path):
            portrait_alone = senders(tcode_heard(sink, seconds=4))
            s.write_dashboard_command("omnipause_toggle")
            s.wait_for_new_log("OmniPause: entering")
            s.write_dashboard_command("main_take_osr2")
            s.wait_for_new_log("Dispatching command: main_take_osr2")
            s.write_dashboard_command("omnipause_toggle")
            s.wait_for_new_log("OmniPause: leaving")
            s.wait_until(lambda: ROBOT_HAND in senders(tcode_heard(sink, seconds=1)),
                         description="the Robot Hand to drive the OSR2 again")
            after_the_pause = senders(tcode_heard(sink, seconds=4))
    finally:
        s.write_dashboard_command("main_kino_activate")
        s.wait_for_new_log("Switched to kino mode")

    assert list(portrait_alone) == [FunTimeFunestra.PORTRAIT.label], portrait_alone
    assert list(after_the_pause) == [ROBOT_HAND], after_the_pause


def test_fun_time_the_max_intensity_holds_a_satellite_funestras_funscript_down_too(
    shared_integration_session: FunTimeIntegrationSession, tmp_path: Path,
):
    s = shared_integration_session
    sink = s.config.osr2_slot_port
    with _the_portrait_funestra_driving_the_osr2(s, tmp_path):
        try:
            free = _osr2_heard_until(sink, _osr2_swinging)
            s.write_dashboard_command("max_intensity_0")
            held = _osr2_heard_until(sink, _osr2_still)
        finally:
            s.write_dashboard_command("max_intensity_100")

    assert _osr2_swinging(free), free
    assert _osr2_still(held), held


def _held_still(session: FunTimeIntegrationSession, satellite: SatelliteChannel) -> SatelliteStatus:
    session.wait_until(
        lambda: bool(read_satellite_status(satellite.status_file).video),
        description="the Funestra to name the clip it opened on",
    )
    session.wait_until(
        lambda: write_flag(satellite.paused_file, True) and read_satellite_status(satellite.status_file).paused,
        description="the Funestra to hold its clip",
    )
    return published_status(read_satellite_status, satellite.status_file)


def _showing(satellite: SatelliteChannel) -> Path:
    return Path(read_satellite_status(satellite.status_file).video or "x").resolve()


def test_fun_time_reset_all_unlocks_the_main_funestra_and_asks_the_app_to_reset_each_satellite(
    isolated_integration_session: FunTimeIntegrationSession,
):
    session = isolated_integration_session
    main_funestra_status = session.config.main_funestra.status_file
    session.wait_until(
        lambda: read_main_funestra_status(main_funestra_status).locked,
        description="the Main Funestra to report itself locked",
    )

    session.write_dashboard_command("all_reset")

    session.wait_until(
        lambda: main_funestra_status.exists()
        and not read_main_funestra_status(main_funestra_status).locked,
        description="Reset All to leave the Main Funestra unlocked",
    )
    session.wait_until(
        lambda: all(f"told {satellite}_reset".upper() in _told_the_hosted_app(session).upper()
                    for satellite in ("portrait", "landscape")),
        description="Reset All to ask the hosted app to reset each Satellite's slideshow",
    )


def _videos(playlist: Path) -> list[str]:
    return [
        line.partition("\t")[0]
        for line in playlist.read_text(encoding="utf-8").splitlines()
    ]


TWO_SESSIONS_BUDGET_S = 2 * START_BUDGET_S + QUIT_BUDGET_S + 5 * COMMAND_BUDGET_S


def _stepped_off_the_video_every_fresh_start_lands_on(session: FunTimeIntegrationSession,
                                                       opened_with: list[str]) -> None:
    session.write_dashboard_command("main_next")
    session.wait_until(
        lambda: session.read_main_funestra_status().video not in ("", opened_with[0]),
        description="the Main Funestra to navigate off the first video",
    )


def _frozen_for_the_close(session: FunTimeIntegrationSession) -> None:
    session.write_dashboard_command("omnipause_toggle")
    session.wait_until(
        lambda: session.read_main_funestra_status().paused,
        description="the Main Funestra to freeze under OmniPause",
    )


@pytest.mark.timeout(TWO_SESSIONS_BUDGET_S)
def test_fun_time_reopens_on_the_video_it_was_closed_on():
    temp_root = build_integration_temp_root()
    config_path = build_integration_config(temp_root)

    first = FunTimeIntegrationSession(config_path)
    playlist = first.config.main_funestra_playlist_file
    try:
        first.start()
        opened_with = _videos(playlist)
        _stepped_off_the_video_every_fresh_start_lands_on(first, opened_with)
        _frozen_for_the_close(first)
        left_on = first.read_main_funestra_status().video
        assert left_on != opened_with[0], "the session must close off the top of its playlist"
        first.quit_gracefully()
    finally:
        first.stop()

    second = FunTimeIntegrationSession(config_path)
    try:
        second.start()
        resumed = _videos(playlist)
        position = opened_with.index(left_on)
        assert resumed == opened_with[position:] + opened_with[:position], (
            "the reopened playlist must be last session's rotated onto the video it "
            f"was closed on (entry {position}), not a fresh shuffle\n"
            f"left on: {left_on}\n"
            "opened with:\n" + "\n".join(opened_with)
            + "\nreopened with:\n" + "\n".join(resumed)
        )
        second.wait_until(
            lambda: second.read_main_funestra_status().video == left_on,
            description="the Main Funestra to come back up on the video the last session ended on",
        )
    finally:
        second.stop()


@pytest.mark.timeout(TWO_SESSIONS_BUDGET_S)
def test_fun_time_reopens_at_the_speed_and_the_hold_it_was_closed_with():
    temp_root = build_integration_temp_root()
    config_path = build_integration_config(temp_root)

    first = FunTimeIntegrationSession(config_path)
    try:
        first.start()
        _in_kino_mode_and_out_of_omnipause(first)
        first.wait_until(
            lambda: _loaded_and_playing(first.read_main_funestra_status()),
            description="the Main Funestra to be playing",
        )
        first.write_dashboard_command("main_funestra_speed_150")
        first.write_dashboard_command("main_lock")
        first.wait_until(
            lambda: (first.read_main_funestra_status().speed == 1.5
                     and not first.read_main_funestra_status().locked),
            description="the Main Funestra to take one and a half speed and let its video go",
        )
        first.quit_gracefully()
    finally:
        first.stop()

    second = FunTimeIntegrationSession(config_path)
    try:
        second.start()
        second.wait_until(
            lambda: (second.read_main_funestra_status().speed == 1.5
                     and not second.read_main_funestra_status().locked),
            description="the reopened Main Funestra to come back fast and still unheld",
        )
    finally:
        second.stop()


def _flicks_oldest_to_newest(folder: Path, *names: str) -> list[Path]:
    flicks = []
    for arrived, name in enumerate(names, start=1):
        flick = video_of_a_test_pattern(folder / name, size="160x120", seconds=2)
        os.utime(flick, (1_000_000_000 + arrived, 1_000_000_000 + arrived))
        flicks.append(flick)
    return flicks


def _config_whose_genau_browses_in_folder_order(temp_root: Path) -> Path:
    config_path = build_integration_config(temp_root)
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["genau"]["shuffle_on_load"] = False
    config_path.write_text(json.dumps(config), encoding="utf-8")
    return config_path


def _wait_for_genau_on(session: FunTimeIntegrationSession, flick: Path, waiting_for: str) -> None:
    def showing() -> bool:
        published = read_genau_status(session.config.genau.status_file).flick
        return bool(published) and Path(published).resolve() == flick.resolve()

    session.wait_until(showing, description=waiting_for)


@pytest.mark.timeout(TWO_SESSIONS_BUDGET_S)
def test_fun_time_reopens_genau_with_its_order_and_its_flick_arriving_together(monkeypatch):
    temp_root = build_integration_temp_root()
    genau = made_up_genau(temp_root)
    point_the_shared_settings_at(monkeypatch, genau)
    played_from = flat_flicks_in(flicks_folder_in(genau)) / "AI"
    played_from.mkdir()
    alpha, beta, gamma = _flicks_oldest_to_newest(played_from, "alpha.mp4", "beta.mp4", "gamma.mp4")
    closed_on, next_in_latest, next_in_folder_order = beta, alpha, gamma
    config_path = _config_whose_genau_browses_in_folder_order(temp_root)

    first = FunTimeIntegrationSession(config_path)
    try:
        first.start()
        first.write_dashboard_command("genau_activate")
        first.wait_for_new_log("Switched to genau mode")
        first.write_dashboard_command("main_latest")
        _wait_for_genau_on(first, gamma, "Latest to put the newest flick on screen")
        first.write_dashboard_command("genau_next_flick")
        _wait_for_genau_on(first, closed_on, "Genau to step on to the next-newest flick")
        first.quit_gracefully()
    finally:
        first.stop()

    second = FunTimeIntegrationSession(config_path)
    try:
        second.start()
        _wait_for_genau_on(
            second, closed_on, "Genau to come back up on the flick the last session ended on")
        assert read_shared_state(shared_state_path(second.config.paths.state_dir)).genau_latest, (
            "the reopened session must still say Genau is browsing Latest")
        second.write_dashboard_command("genau_next_flick")
        _wait_for_genau_on(
            second, next_in_latest,
            f"the reopened Genau to step on to {next_in_latest.name} in the order the last "
            f"session left, not to {next_in_folder_order.name} in the folder's")
    finally:
        second.stop()


@pytest.mark.timeout(TWO_SESSIONS_BUDGET_S)
def test_fun_time_reopens_holding_the_osr2_to_the_max_intensity_it_was_closed_at():
    temp_root = build_integration_temp_root()
    config_path = build_integration_config(temp_root)

    first = FunTimeIntegrationSession(config_path)
    state_file = shared_state_path(first.config.paths.state_dir)
    try:
        first.start()
        first.write_dashboard_command("max_intensity_0")
        first.wait_until(
            lambda: getattr(read_shared_state(state_file), "max_intensity", None) == 0,
            description="the session to hold the max intensity at zero",
        )
        first.quit_gracefully()
    finally:
        first.stop()

    second = FunTimeIntegrationSession(config_path)
    sink = second.config.osr2_slot_port
    try:
        second.start()
        came_back_at = getattr(read_shared_state(state_file), "max_intensity", None)
        second.write_dashboard_command("genau_activate")
        second.wait_for_new_log("Switched to genau mode")
        second.write_dashboard_command("play")
        _wait_for_genau_to_say(second, playing=1, max_intensity=0)
        held = _osr2_heard_until(sink, _osr2_still)
        for command in ("max_intensity_100", "robot_hand_amp_100", "robot_hand_speed_50"):
            second.write_dashboard_command(command)
        free = _osr2_heard_until(sink, _osr2_swinging)
    finally:
        second.stop()

    assert came_back_at == 0
    assert _osr2_still(held), held
    assert _osr2_swinging(free), free


def test_fun_time_quit_cleans_up_processes():
    temp_root = build_integration_temp_root()
    config_path = build_integration_config(temp_root)
    session = FunTimeIntegrationSession(config_path)
    try:
        session.start()

        child_pids = session.read_child_pids()
        live_pids = {name: pid for name, pid in child_pids.items() if pid and is_process_alive(pid)}
        assert live_pids, "Expected at least some child processes to be running after startup"

        session.quit_gracefully()

        assert session._proc.poll() is not None, "Orchestrator should have exited"

        def still_alive() -> dict[str, int]:
            return {name: pid for name, pid in live_pids.items() if is_process_alive(pid)}

        session.wait_until(
            lambda: not still_alive(),
            timeout=QUIT_BUDGET_S,
            description=lambda: f"the quit path to end every child it launched; still running: "
                                f"{still_alive()}",
        )
    finally:
        session.stop()

