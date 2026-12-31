from __future__ import annotations

import ctypes
import ctypes.wintypes
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from app_support.file_channel import CommandInbox
from app_support.win32_loader import load_dll
from funestra.funestra_verbs import LOCK_ON, LOCK_PRESSED

from fun_time.config import load_config
from fun_time.satellite_control import read_satellite_status
from fun_time.voice_commands import CommandLine, parse_command_line
from tests.ahk_script import THE_RESIDENT_ENTRYPOINT_NO_TEST_CAN_IMPORT, hotkeys_in_order
from tests.child_reports import an_interpreter_asleep

from .integration_support import ended_within, seen_within, the_machines_config_path
from .lone_satellite import a_lone_satellite, library_videos_of

pytestmark = pytest.mark.skipif(
    sys.platform != "win32",
    reason="AutoHotkey is the Windows side of the bridge",
)

WM_HOTKEY = 0x0312
SCRIPT_UP = "Hotkey script started"
SESSION_UP = "Session up; startup hold released"

_user32 = load_dll("user32", use_last_error=True)
_ENUM_PROC = ctypes.WINFUNCTYPE(ctypes.wintypes.BOOL, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)
_user32.EnumWindows.argtypes = [_ENUM_PROC, ctypes.wintypes.LPARAM]
_user32.GetWindowThreadProcessId.argtypes = [ctypes.wintypes.HWND, ctypes.POINTER(ctypes.wintypes.DWORD)]
_user32.GetClassNameW.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.LPWSTR, ctypes.c_int]
_user32.PostMessageW.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.UINT,
                                 ctypes.wintypes.WPARAM, ctypes.wintypes.LPARAM]
_user32.PostMessageW.restype = ctypes.wintypes.BOOL


def _the_scripts_window(pid: int) -> int | None:
    found: list[int] = []

    def look(hwnd, _lparam):
        owner = ctypes.wintypes.DWORD()
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        name = ctypes.create_unicode_buffer(64)
        _user32.GetClassNameW(hwnd, name, 64)
        if owner.value == pid and name.value == "AutoHotkey":
            found.append(hwnd)
        return True

    _user32.EnumWindows(_ENUM_PROC(look), 0)
    return found[0] if found else None


class _TheHotkeyScript:
    def __init__(self, tmp_path: Path, *, portrait_commands: Path | None = None,
                 orchestrator_pid: int | None = None, session_up: bool = True) -> None:
        state = tmp_path / "state"
        state.mkdir()
        self.commands = tmp_path / "dashboard_cmd.txt"
        self.log = state / "windows_bridge.log"
        self.ahk_commands = state / "ahk_cmd.txt"
        self.portrait_commands = portrait_commands or tmp_path / "portrait_cmd.txt"
        manifest = tmp_path / "manifest.ini"
        manifest.write_text(
            f"[commands]\ndashboard_cmd_file={self.commands}\n\n"
            f"[runtime]\nwindows_bridge_log_file={self.log}\n\n"
            f"[portrait]\ncmd_file={self.portrait_commands}\n", encoding="utf-8")
        pids = tmp_path / "pids.txt"
        if session_up:
            pids.write_text("", encoding="utf-8")
        ahk_exe = str(load_config(the_machines_config_path()).paths.ahk_exe)
        self.process = subprocess.Popen(
            [ahk_exe, "/ErrorStdOut", str(THE_RESIDENT_ENTRYPOINT_NO_TEST_CAN_IMPORT),
             str(manifest), str(pids), str(orchestrator_pid or os.getpid())])
        self.window: int | None = None

    def wait_until_logged(self, line: str) -> None:
        assert seen_within(lambda: self.log.exists() and line in self.log.read_text(
            encoding="utf-8", errors="replace"), seconds=30), f"the hotkey script never logged {line!r}"

    def wait_until_live(self) -> None:
        self.wait_until_logged(SESSION_UP)
        self.window = seen_within(lambda: _the_scripts_window(self.process.pid), seconds=10)
        assert self.window, "the hotkey script's window never appeared"

    def press(self, key: str) -> None:
        hotkey_id = list(hotkeys_in_order()).index(key)
        assert _user32.PostMessageW(self.window, WM_HOTKEY, hotkey_id, 0), ctypes.get_last_error()

    def queued_lines(self) -> list[CommandLine]:
        try:
            lines = self.commands.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return []
        except PermissionError:
            return [CommandLine("the script is still writing")]
        return [parse_command_line(line) for line in lines]

    def queued(self) -> list[str]:
        return [line.command for line in self.queued_lines()]

    def tell(self, action: str) -> None:
        with self.ahk_commands.open("a", encoding="utf-8") as mailbox:
            mailbox.write(action + "\n")

    def close(self) -> None:
        if self.process.poll() is not None:
            return
        self.tell("exit")
        if not ended_within(self.process, 10):
            self.process.kill()
            assert ended_within(self.process, 10), "the hotkey script outlived its kill"


@pytest.fixture
def hotkey_script(tmp_path):
    script = _TheHotkeyScript(tmp_path)
    try:
        script.wait_until_live()
        yield script
    finally:
        script.close()


@pytest.fixture
def orchestrator():
    with an_interpreter_asleep() as process:
        yield process


@pytest.mark.parametrize(("session_up", "reached"), [(False, SCRIPT_UP), (True, SESSION_UP)],
                         ids=["while starting", "once open"])
def test_the_keys_are_let_go_when_fun_time_dies(tmp_path, orchestrator, session_up, reached):
    script = _TheHotkeyScript(tmp_path, orchestrator_pid=orchestrator.pid, session_up=session_up)
    try:
        script.wait_until_logged(reached)
        assert script.process.poll() is None

        orchestrator.kill()

        assert ended_within(script.process, 10), "the hotkey script kept its keys after Fun Time died"
    finally:
        script.close()


def test_a_pressed_key_queues_the_command_its_line_names(hotkey_script):
    hotkey_script.press("b")
    hotkey_script.press("^Left")

    assert seen_within(
        lambda: hotkey_script.queued() == ["broker_panel", "portrait_hud_left"], seconds=10), (
        hotkey_script.queued())


def test_a_pressed_key_carries_the_moment_it_went_down_on_fun_times_clock(hotkey_script):
    before = time.monotonic()
    hotkey_script.press("Down")
    assert seen_within(lambda: hotkey_script.queued() == ["portrait_lock"], seconds=10), (
        hotkey_script.queued())
    after = time.monotonic()

    [line] = hotkey_script.queued_lines()
    assert line.pressed_at is not None
    assert before - 0.01 <= line.pressed_at <= after, (before, line.pressed_at, after)


def test_next_goes_straight_into_its_funestras_file_and_fun_time_hears_it_already_went(
        hotkey_script):
    hotkey_script.press("Right")

    assert seen_within(lambda: hotkey_script.queued() == ["portrait_next"], seconds=10), (
        hotkey_script.queued())
    [line] = hotkey_script.queued_lines()
    verb, _, when = hotkey_script.portrait_commands.read_text(encoding="utf-8").strip().partition(" ")
    assert (verb, float(when)) == ("NEXT", line.pressed_at)
    assert line.already_sent is True


def test_the_lock_key_is_heard_by_a_funestra_that_reads_only_when_its_bell_rings(hotkey_script):
    funestra = CommandInbox(hotkey_script.portrait_commands)
    try:
        assert funestra.take() == []
        hotkey_script.press("Down")

        [heard] = seen_within(funestra.take, seconds=10) or [""]
        assert heard.startswith(LOCK_PRESSED)
    finally:
        funestra.close()


def test_the_right_and_left_arrows_move_the_portrait_satellite_on_and_back(tmp_path):
    satellite = a_lone_satellite()
    with satellite.launched(library_videos_of("portrait", 4), width=800, height=600):
        satellite.wait_until_playing()
        satellite.send(LOCK_ON)
        satellite.wait_for(lambda: read_satellite_status(satellite.status).locked,
                           desc="the satellite to lock")
        script = _TheHotkeyScript(tmp_path, portrait_commands=satellite.cmd)
        try:
            script.wait_until_live()
            first = satellite.video()
            script.press("Right")
            second = satellite.wait_for_video(other_than=first)
            script.press("Left")

            assert satellite.wait_for_video(other_than=second) == first
        finally:
            script.close()


def test_the_lock_key_lights_its_funestras_lock_and_still_asks_fun_time_to_lock(hotkey_script):
    hotkey_script.press("Down")

    assert seen_within(lambda: hotkey_script.queued() == ["portrait_lock"], seconds=10), (
        hotkey_script.queued())
    [line] = hotkey_script.queued_lines()
    verb, _, when = hotkey_script.portrait_commands.read_text(encoding="utf-8").strip().partition(" ")
    assert (verb, float(when)) == (LOCK_PRESSED, line.pressed_at)
    assert line.already_sent is False

def test_a_step_whose_funestra_the_manifest_does_not_name_goes_through_fun_time(hotkey_script):
    hotkey_script.press("d")

    assert seen_within(lambda: hotkey_script.queued() == ["landscape_next"], seconds=10), (
        hotkey_script.queued())
    assert hotkey_script.queued_lines()[0].already_sent is False


def test_a_key_pressed_while_the_session_is_paused_queues_nothing(hotkey_script):
    hotkey_script.tell("suspend_hotkeys")
    assert seen_within(lambda: not hotkey_script.ahk_commands.exists(), seconds=10)

    hotkey_script.press("b")
    hotkey_script.tell("unsuspend_hotkeys")
    assert seen_within(lambda: not hotkey_script.ahk_commands.exists(), seconds=10)
    hotkey_script.press("d")

    assert seen_within(lambda: hotkey_script.queued() == ["landscape_next"], seconds=10), (
        hotkey_script.queued())
