from __future__ import annotations

import configparser
import contextlib
import inspect
import logging
import os
import re
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from functools import partial
from itertools import count
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar
from unittest.mock import MagicMock, patch

import pytest
from app_support.file_channel import read_flag, write_flag
from funestra.main_hud import OSR2_RETRACTED
from funestra.modes import MainMode
from shared_ui.preview import Preview, window_title
from shared_ui.testing import alert_shown

from fun_time import (
    closing_screen,
    ending_with_fun_time,
    session_ending,
    windows_bridge_orchestrator,
)
from fun_time.command_dispatch import dispatch_command
from fun_time.config import load_config
from fun_time.crown import Crown
from fun_time.dashboard_actions import REFERENCE_OPEN_FILENAME
from fun_time.dashboard_app import load_dashboard_app_config
from fun_time.event_log import QueuedEventLog, event_log_path, open_event_log, read_events
from fun_time.funestra_deaths import (
    ORIGENERATOR_NEVER_CAME_UP,
    FunestraDied,
    LaunchedFunestra,
    part_closed_message,
)
from fun_time.hosted_contract import (
    NO_HOSTED_VOCABULARY,
    NOT_TOLD_WHEN,
    HostedVocabulary,
    WhenSaid,
    published_actions_heard_as,
)
from fun_time.loading_screen import STALE_TIMEOUT_S
from fun_time.loading_screen import WINDOW_TITLE as LOADING_SCREEN_TITLE
from fun_time.loopback_inbox import PRESS_PORT_FILENAME
from fun_time.manifest import (
    WINDOWS_BRIDGE_MANIFEST_FILENAME,
    LaunchManifest,
    write_windows_bridge_manifest,
)
from fun_time.origenerator_opening import OrigeneratorNeverCameUp
from fun_time.osr2_section import DASHBOARD_OSR2_PART, osr2_part_path
from fun_time.overlay_progress import (
    CANCEL_FILENAME,
    CANCELING,
    PROGRESS_FILENAME,
    SHUTDOWN_PHASES,
    SHUTDOWN_PROGRESS_FILENAME,
    STARTING_VOICE_COMMANDS,
    NullProgress,
    PhaseProgress,
    StartupCancelled,
    cancel_file_for,
    parse_progress,
    ready_file_for,
)
from fun_time.raising_the_loading_screen import open_the_loading_screen
from fun_time.rfb_modes import RfbMode
from fun_time.session_end import SESSION_END_MARKER, force_quit_marker_path
from fun_time.session_ending import TheControls, silence_the_funestras, stop_everything
from fun_time.session_environment import ORDINARY_SESSION, SessionEnvironment
from fun_time.session_handoff import (
    DESKTOP,
    VR,
    crossing_progress_path,
    headset_hold_asked,
    hold_the_headset,
    keep_the_origenerator,
    kept_origenerator,
    pending_handoff,
    raise_transition_screen,
    request_handoff,
    take_handoff_request,
)
from fun_time.shared_state import (
    BridgeState,
    shared_state_path,
    write_shared_state,
)
from fun_time.shortcuts import Shortcut
from fun_time.sound_wake import READ_THE_FILES_AGAIN, listen_for_the_session
from fun_time.state_file_names import PREFIX, RETIRED_PREFIX
from fun_time.unlogged_messages import UNLOGGED_MESSAGE_PORT_FILENAME
from fun_time.win32 import StackedWindow
from fun_time.win32_events import PressAndCaretWatch
from fun_time.window_names import ORIGENERATOR_TITLE
from fun_time.windows_bridge_dispatch_loop import build_bridge_config_from_manifest
from fun_time.windows_bridge_orchestrator import (
    _CHILD_PID_KEYS,
    POST_LOADING_RESOLVE_TIMEOUT_S,
    SETTLE_PASSES,
    SETTLE_WAIT_S,
    VOICE_START_BUDGET_S,
    ChildProcess,
    HostedAppFarewell,
    HotkeyScriptLaunch,
    SessionOver,
    _AppendOnWriteHandler,
    _fix_post_loading_windows,
    _let_origenerator_save_and_close,
    _log_window_obstruction,
    _shutdown_children,
    clear_last_sessions_leftovers,
    identify_children,
    kill_recorded_child,
    log_into_the_hotkey_scripts_log,
    run_session,
    seat_the_secondary_monitor,
    stop_hotkey_script,
    wait_for_voice_under_the_loading_screen,
    write_pids_file,
)
from fun_time.windows_bridge_sequencer import StartupResult
from tests.fun_time_window_fakes import HOSTED_HWND, HOSTED_PID, RFB_HWND, lookup_hosted
from tests.hosted_shows import an_app_that_opens_each_slideshow_asked_of_it
from tests.loading_screen_beats import heard_from_again_once_stale
from tests.sleeps import sleeps_in
from tests.test_windows_bridge_dispatch_loop import make_config

pytestmark = pytest.mark.usefixtures("hosted_origenerator")


def _a_session(**kwargs) -> SessionOver:
    env = kwargs.get("env", ORDINARY_SESSION)
    loading_screen = open_the_loading_screen(
        Path(kwargs["state_dir"]),
        show_overlays=env.show_overlays,
        sibling_checkouts=LaunchManifest.read(kwargs["manifest_path"]).runtime.sibling_checkouts,
        cancelable=kwargs.pop("cancelable", True),
    )
    hotkeys = HotkeyScriptLaunch(
        ahk_exe=kwargs.pop("ahk_exe"), script=kwargs.pop("hotkey_script"),
        project_dir=kwargs.pop("project_dir"))
    return run_session(loading_screen=loading_screen, hotkeys=hotkeys, **kwargs)


def _fake_startup_result() -> StartupResult:
    return StartupResult(
        main_funestra_pid=200,
        portrait_pid=300,
        landscape_pid=400,
        dashboard_pid=500,
        audio_pid=700,
        origenerator_pid=800,
    )


class TestFixPostLoadingWindows:
    def test_satellites_resolve_by_title_when_their_pids_are_launcher_shims(self):
        result = _fake_startup_result()
        titles = {"Portrait AI Funestra": 111, "Landscape AI Funestra": 222}

        with patch(
            "fun_time.windows_bridge_orchestrator.apply_startup_window_state"
        ) as apply, patch(
            "fun_time.windows_bridge_orchestrator.find_window_by_pid", return_value=0
        ), patch(
            "fun_time.windows_bridge_orchestrator.wait_for_window_by_title",
            side_effect=lambda title, **kwargs: titles.get(title, 0),
        ), patch("fun_time.windows_bridge_orchestrator._log_window_obstruction"):
            _fix_post_loading_windows(result)

        assert apply.call_args.args[0].portrait_hwnd == 111
        assert apply.call_args.args[0].landscape_hwnd == 222

    def test_a_buried_satellite_is_re_promoted_until_frontmost(self):
        result = _fake_startup_result()
        titles = {"Portrait AI Funestra": 111, "Landscape AI Funestra": 222}
        chrome = StackedWindow(hwnd=9, title="jazz - Chrome", topmost=False,
                               rect=(0, 0, 2560, 1410))
        buried = [chrome,
                  StackedWindow(hwnd=222, title="Landscape AI Funestra",
                                topmost=True, rect=(854, 0, 1706, 1410)),
                  StackedWindow(hwnd=111, title="Portrait AI Funestra",
                                topmost=True, rect=(2560, 0, 1440, 2560))]
        risen = [buried[1], chrome, buried[2]]  # landscape above Chrome now

        with patch(
            "fun_time.windows_bridge_orchestrator.apply_startup_window_state"
        ), patch(
            "fun_time.windows_bridge_orchestrator.find_window_by_pid", return_value=0
        ), patch(
            "fun_time.windows_bridge_orchestrator.wait_for_window_by_title",
            side_effect=lambda title, **kwargs: titles.get(title, 0),
        ), patch(
            "fun_time.windows_bridge_orchestrator.iter_zorder",
            side_effect=[buried, risen],
        ), patch(
            "fun_time.windows_bridge_orchestrator.set_always_on_top"
        ) as promote, sleeps_in(windows_bridge_orchestrator), patch(
            "fun_time.windows_bridge_orchestrator._log_window_obstruction"
        ):
            _fix_post_loading_windows(result)

        promote.assert_called_once_with(222, True, under=0)

    def test_a_buried_main_funestra_is_re_promoted_too(self):
        result = _fake_startup_result()
        titles = {"Main Funestra": 333}
        chrome = StackedWindow(hwnd=9, title="jazz - Chrome", topmost=False,
                               rect=(0, 0, 2560, 1410))
        main_funestra = StackedWindow(hwnd=333, title="Main Funestra",
                                    topmost=True, rect=(0, 0, 2560, 1410))

        with patch(
            "fun_time.windows_bridge_orchestrator.apply_startup_window_state"
        ), patch(
            "fun_time.windows_bridge_orchestrator.find_window_by_pid", return_value=0
        ), patch(
            "fun_time.windows_bridge_orchestrator.wait_for_window_by_title",
            side_effect=lambda title, **kwargs: titles.get(title, 0),
        ), patch(
            "fun_time.windows_bridge_orchestrator.iter_zorder",
            side_effect=[[chrome, main_funestra], [main_funestra, chrome]],
        ), patch(
            "fun_time.windows_bridge_orchestrator.set_always_on_top"
        ) as promote, sleeps_in(windows_bridge_orchestrator), patch(
            "fun_time.windows_bridge_orchestrator._log_window_obstruction"
        ):
            _fix_post_loading_windows(result)

        promote.assert_called_once_with(333, True, under=0)

    def test_a_buried_main_funestra_is_re_promoted_in_genau_mode_too(self):
        result = replace(_fake_startup_result(), main_mode=MainMode.GENAU)
        titles = {"Main Funestra": 333}
        chrome = StackedWindow(hwnd=9, title="jazz - Chrome", topmost=False,
                               rect=(0, 0, 2560, 1410))
        main_funestra = StackedWindow(hwnd=333, title="Main Funestra",
                                    topmost=True, rect=(0, 0, 2560, 1410))

        with patch(
            "fun_time.windows_bridge_orchestrator.apply_startup_window_state"
        ), patch(
            "fun_time.windows_bridge_orchestrator.find_window_by_pid", return_value=0
        ), patch(
            "fun_time.windows_bridge_orchestrator.wait_for_window_by_title",
            side_effect=lambda title, **kwargs: titles.get(title, 0),
        ), patch(
            "fun_time.windows_bridge_orchestrator.iter_zorder",
            side_effect=[[chrome, main_funestra], [main_funestra, chrome]],
        ), patch(
            "fun_time.windows_bridge_orchestrator.set_always_on_top"
        ) as promote, sleeps_in(windows_bridge_orchestrator), patch(
            "fun_time.windows_bridge_orchestrator._log_window_obstruction"
        ):
            _fix_post_loading_windows(result)

        promote.assert_called_once_with(333, True, under=0)

    def test_a_funestra_still_buried_under_the_loading_screen_is_re_promoted_under_it(self):
        result = _fake_startup_result()
        titles = {"Portrait AI Funestra": 111, "Landscape AI Funestra": 222}
        chrome = StackedWindow(hwnd=9, title="jazz - Chrome", topmost=False,
                               rect=(0, 0, 2560, 1410))
        landscape = StackedWindow(hwnd=222, title="Landscape AI Funestra",
                                  topmost=True, rect=(854, 0, 1706, 1410))

        with patch(
            "fun_time.windows_bridge_orchestrator.apply_startup_window_state"
        ), patch(
            "fun_time.windows_bridge_orchestrator.find_window_by_pid", return_value=0
        ), patch(
            "fun_time.windows_bridge_orchestrator.wait_for_window_by_title",
            side_effect=lambda title, **kwargs: titles.get(title, 0),
        ), patch(
            "fun_time.windows_bridge_orchestrator.iter_zorder",
            side_effect=[[chrome, landscape], [landscape, chrome]],
        ), patch(
            "fun_time.windows_bridge_orchestrator.set_always_on_top"
        ) as promote, sleeps_in(windows_bridge_orchestrator), patch(
            "fun_time.windows_bridge_orchestrator._log_window_obstruction"
        ):
            _fix_post_loading_windows(result, overlay_hwnd=77)

        promote.assert_called_once_with(222, True, under=77)

    def test_the_app_is_banded_under_the_loading_screen_and_the_loading_screen_left_alone(self):
        result = _fake_startup_result()

        with patch(
            "fun_time.windows_bridge_orchestrator.apply_startup_window_state"
        ) as apply, patch(
            "fun_time.windows_bridge_orchestrator.find_window_by_pid", return_value=0
        ), patch(
            "fun_time.windows_bridge_orchestrator.wait_for_window_by_title", return_value=0
        ), patch(
            "fun_time.windows_bridge_orchestrator.iter_zorder", return_value=[]
        ), patch(
            "fun_time.windows_bridge_sequencer.set_always_on_top"
        ) as sequencer_banding, patch(
            "fun_time.windows_bridge_orchestrator.set_always_on_top"
        ), patch("fun_time.windows_bridge_orchestrator._log_window_obstruction"):
            _fix_post_loading_windows(result, overlay_hwnd=77)

        assert apply.call_args.kwargs["beneath"] == 77
        sequencer_banding.assert_not_called()

    def test_the_loading_screen_is_not_a_burial(self):
        result = _fake_startup_result()
        titles = {"Portrait AI Funestra": 111, "Landscape AI Funestra": 222}
        loading_screen = StackedWindow(hwnd=77, title="Fun Time loading", topmost=True,
                                rect=(0, 0, 4000, 2560))
        stack = [loading_screen,
                 StackedWindow(hwnd=222, title="Landscape AI Funestra",
                               topmost=True, rect=(854, 0, 1706, 1410)),
                 StackedWindow(hwnd=111, title="Portrait AI Funestra",
                               topmost=True, rect=(2560, 0, 1440, 2560))]

        with patch(
            "fun_time.windows_bridge_orchestrator.apply_startup_window_state"
        ), patch(
            "fun_time.windows_bridge_orchestrator.find_window_by_pid", return_value=0
        ), patch(
            "fun_time.windows_bridge_orchestrator.wait_for_window_by_title",
            side_effect=lambda title, **kwargs: titles.get(title, 0),
        ), patch(
            "fun_time.windows_bridge_orchestrator.iter_zorder", return_value=stack,
        ), patch(
            "fun_time.windows_bridge_sequencer.set_always_on_top"
        ) as loading_screen_back, patch(
            "fun_time.windows_bridge_orchestrator.set_always_on_top"
        ) as promote, sleeps_in(windows_bridge_orchestrator) as slept, patch(
            "fun_time.windows_bridge_orchestrator._log_window_obstruction"
        ):
            _fix_post_loading_windows(result, overlay_hwnd=77)

        loading_screen_back.assert_not_called()
        promote.assert_not_called()
        slept.assert_not_called()

    def test_the_hosted_app_is_left_entirely_to_the_dispatch_loop(self):
        result = _fake_startup_result()
        by_title = {"Portrait AI Funestra": 111, "Landscape AI Funestra": 222}

        with patch(
            "fun_time.windows_bridge_orchestrator.apply_startup_window_state"
        ), patch(
            "fun_time.windows_bridge_orchestrator.find_window_by_pid", return_value=0
        ), patch(
            "fun_time.windows_bridge_orchestrator.wait_for_window_by_title",
            side_effect=lambda title, **kwargs: by_title.get(title, 0),
        ), patch(
            "fun_time.windows_bridge_orchestrator.iter_zorder", return_value=[]
        ), patch(
            "fun_time.windows_bridge_orchestrator.set_always_on_top"
        ), patch(
            "fun_time.windows_bridge_orchestrator.find_origenerators_window"
        ) as looked_for_the_hosted_app, patch(
            "fun_time.windows_bridge_orchestrator._log_window_obstruction"
        ) as obstruction:
            _fix_post_loading_windows(result)

        looked_for_the_hosted_app.assert_not_called()
        watched = [call.args[1] for call in obstruction.call_args_list]
        assert 111 in watched
        assert 222 in watched

    def test_it_hands_back_the_windows_it_resolved(self):
        result = _fake_startup_result()
        titles = {"Portrait AI Funestra": 111, "Landscape AI Funestra": 222}

        with patch(
            "fun_time.windows_bridge_orchestrator.apply_startup_window_state",
            return_value={"portrait": 111, "landscape": 222},
        ), patch(
            "fun_time.windows_bridge_orchestrator.find_window_by_pid", return_value=0
        ), patch(
            "fun_time.windows_bridge_orchestrator.wait_for_window_by_title",
            side_effect=lambda title, **kwargs: titles.get(title, 0),
        ), patch(
            "fun_time.windows_bridge_orchestrator.iter_zorder", return_value=[]
        ), patch(
            "fun_time.windows_bridge_orchestrator.set_always_on_top"
        ), patch("fun_time.windows_bridge_orchestrator._log_window_obstruction"):
            resolved = _fix_post_loading_windows(result)

        assert resolved == {"portrait": 111, "landscape": 222}


class TestKillRecordedChild:
    def test_kills_the_child_whose_pid_still_names_it(self):
        with patch(
            "fun_time.windows_bridge_orchestrator.process_started",
            return_value=111_000,
        ), patch("fun_time.windows_bridge_orchestrator.kill_process_tree") as mock_kill:
            kill_recorded_child(ChildProcess(pid=1234, created_at=111_000))

        mock_kill.assert_called_once_with(1234)

    def test_does_not_kill_a_pid_windows_recycled_to_another_process(self, caplog):
        with patch(
            "fun_time.windows_bridge_orchestrator.process_started",
            return_value=222_000,
        ), patch("fun_time.windows_bridge_orchestrator.kill_process_tree") as mock_kill, \
             caplog.at_level("WARNING", logger="fun_time.windows_bridge_orchestrator"):
            kill_recorded_child(ChildProcess(pid=1234, created_at=111_000))

        mock_kill.assert_not_called()
        assert "1234" in caplog.text

    def test_says_how_long_the_child_took_to_end(self, caplog):
        with patch(
            "fun_time.windows_bridge_orchestrator.process_started",
            return_value=111_000,
        ), patch("fun_time.windows_bridge_orchestrator.kill_process_tree", return_value=[]), \
             caplog.at_level("INFO", logger="fun_time.windows_bridge_orchestrator"):
            kill_recorded_child(ChildProcess(pid=1234, created_at=111_000))

        assert re.fullmatch(r"Ended PID 1234 in \d+\.\ds", caplog.records[-1].getMessage())

    def test_names_what_outlived_the_wait(self, caplog):
        with patch(
            "fun_time.windows_bridge_orchestrator.process_started",
            return_value=111_000,
        ), patch("fun_time.windows_bridge_orchestrator.kill_process_tree",
                 return_value=[1234, 5678]), \
             caplog.at_level("INFO", logger="fun_time.windows_bridge_orchestrator"):
            kill_recorded_child(ChildProcess(pid=1234, created_at=111_000))

        (record,) = caplog.records
        assert record.levelname == "WARNING"
        assert re.fullmatch(r"Gave up waiting for PID 1234 to end after \d+\.\ds; "
                            r"still running: 1234, 5678", record.getMessage())

    def test_skips_an_already_exited_child_without_a_recycle_warning(self, caplog):
        with patch(
            "fun_time.windows_bridge_orchestrator.process_started",
            return_value=None,
        ), patch("fun_time.windows_bridge_orchestrator.kill_process_tree") as mock_kill, \
             caplog.at_level("INFO", logger="fun_time.windows_bridge_orchestrator"):
            kill_recorded_child(ChildProcess(pid=1234, created_at=111_000))

        mock_kill.assert_not_called()
        assert not [r for r in caplog.records if r.levelno >= 30]
        assert "1234" in caplog.text


class TestIdentifyChildren:
    def test_pins_every_launched_pid_to_its_creation_time(self):
        with patch(
            "fun_time.windows_bridge_orchestrator.process_started",
            side_effect=lambda pid: pid * 10,
        ):
            children = identify_children(_fake_startup_result())

        assert children["main_funestra_pid"] == ChildProcess(pid=200, created_at=2000)
        assert children["audio_pid"] == ChildProcess(pid=700, created_at=7000)

    def test_records_a_child_that_already_exited_as_unkillable(self):
        with patch(
            "fun_time.windows_bridge_orchestrator.process_started",
            return_value=None,
        ):
            children = identify_children(_fake_startup_result())

        assert children["main_funestra_pid"] == ChildProcess(pid=200, created_at=0)


def _recorded_children(**overrides: ChildProcess) -> dict[str, ChildProcess]:
    children = {key: ChildProcess(pid=0, created_at=0) for key in _CHILD_PID_KEYS}
    children.update(overrides)
    return children


class TestClosingIsOpeningInReverse:
    HWNDS: ClassVar[dict] = {"main_funestra": 11, "portrait": 22, "landscape": 33, "dashboard": 44}

    def _close(self, tmp_path, *, rfb_hwnd: int, show_overlays: bool = True,
               children: dict[str, ChildProcess] | None = None,
               windows_by_pid: dict[int, set[int]] | None = None) -> list:
        events: list = []
        windows_by_pid = windows_by_pid or {}

        @contextlib.contextmanager
        def closing_screen(*_args, **_kwargs):
            events.append("closing screen up")
            yield NullProgress()

        ending = windows_bridge_orchestrator._TheDesktopsEnding(
            launch=SimpleNamespace(
                state_dir=tmp_path,
                manifest=SimpleNamespace(layout=None, runtime=SimpleNamespace(sibling_checkouts=""))),
            hotkeys=None,
            result=SimpleNamespace(rfb_hwnd=rfb_hwnd, hwnds_by_window=dict(self.HWNDS)),
            children=children or {}, show_overlays=show_overlays)
        placeholder = MagicMock(hwnd=55)
        placeholder.take_it_down.side_effect = lambda: events.append("placeholder down")
        with patch.object(windows_bridge_orchestrator, "screen_layout",
                          return_value=SimpleNamespace(plan=SimpleNamespace(random_faves_browser="rect"))), \
             patch.object(windows_bridge_orchestrator, "stand_unseen_over", return_value=placeholder), \
             patch.object(windows_bridge_orchestrator, "restore_window",
                          side_effect=lambda hwnd, **_kw: events.append(("shown", hwnd))), \
             patch.object(windows_bridge_orchestrator, "close_window",
                          side_effect=lambda hwnd: events.append(("browser closed", hwnd))), \
             patch.object(windows_bridge_orchestrator, "hide_window",
                          side_effect=lambda hwnd: events.append(("hidden", hwnd))), \
             patch.object(windows_bridge_orchestrator, "windows_of_process",
                          side_effect=lambda pid: windows_by_pid.get(pid, set())), \
             patch.object(windows_bridge_orchestrator, "closing_screen_on_the_monitors",
                          side_effect=closing_screen), \
             ending.closing_screen(None, ""):
            events.append("the children end")
        return events

    def test_the_browser_closes_under_its_placeholder_then_everything_else_goes_at_once(self, tmp_path):
        assert self._close(tmp_path, rfb_hwnd=88888) == [
            ("shown", 55), ("browser closed", 88888), "closing screen up",
            ("hidden", 11), ("hidden", 22), ("hidden", 33), ("hidden", 44), ("hidden", 55),
            "the children end", "placeholder down"]

    def test_every_other_window_of_the_session_goes_with_them(self, tmp_path):
        hotkey_reference, satellite_dialog = 4401, 3301
        events = self._close(
            tmp_path, rfb_hwnd=0,
            children=_recorded_children(dashboard_pid=ChildProcess(pid=600, created_at=1),
                                        landscape_pid=ChildProcess(pid=500, created_at=1)),
            windows_by_pid={600: {44, hotkey_reference}, 500: {satellite_dialog}})

        hidden_before_the_children_end = events[:events.index("the children end")]
        assert ("hidden", hotkey_reference) in hidden_before_the_children_end
        assert ("hidden", satellite_dialog) in hidden_before_the_children_end
        assert events.count(("hidden", 44)) == 1

    def test_a_session_with_no_browser_puts_up_no_placeholder(self, tmp_path):
        events = self._close(tmp_path, rfb_hwnd=0)

        assert ("shown", 55) not in events
        assert not any(event[0] == "browser closed" for event in events if isinstance(event, tuple))

    def test_with_no_closing_screen_the_browser_still_closes(self, tmp_path):
        events = self._close(tmp_path, rfb_hwnd=88888, show_overlays=False)

        assert ("browser closed", 88888) in events
        assert "closing screen up" not in events


class TestTheHeadsetSleepsAsTheQuitBegins:
    def _end_the_children(self, tmp_path, *, crossing=None, parking=False) -> list:
        events: list = []
        children_ended = threading.Event()
        ending = windows_bridge_orchestrator._TheDesktopsEnding(
            launch=SimpleNamespace(
                state_dir=tmp_path,
                manifest=SimpleNamespace(runtime=SimpleNamespace(sibling_checkouts="")),
                bridge_config=SimpleNamespace(origenerator=SimpleNamespace(cmd_file="cmd"))),
            hotkeys=None, result=SimpleNamespace(origenerator_taken_over=False),
            children={}, show_overlays=True)

        def sleeping(state_dir, *, crossing):
            events.append(("headset going to sleep", state_dir, crossing))
            children_ended.wait()
            events.append("headset asleep")

        def children_ending(*_args, **_kwargs):
            events.append("the children end")
            children_ended.set()

        with patch.object(windows_bridge_orchestrator, "put_the_headset_to_sleep",
                          side_effect=sleeping), \
             patch.object(windows_bridge_orchestrator, "_shutdown_children",
                          side_effect=children_ending), \
             patch.object(windows_bridge_orchestrator, "esc_called_the_quit_off",
                          return_value=parking):
            ending.end_the_children(NullProgress(), crossing, "")
        return events

    def test_a_quit_puts_the_headset_to_sleep_while_the_children_end(self, tmp_path):
        events = self._end_the_children(tmp_path)

        assert sorted(events[:2], key=str) == sorted(
            [("headset going to sleep", tmp_path, False), "the children end"], key=str)
        assert events[2:] == ["headset asleep"]

    def test_a_crossing_into_vr_keeps_the_headset_awake(self, tmp_path):
        events = self._end_the_children(tmp_path, crossing=SimpleNamespace())

        assert events == ["the children end"]

    def test_a_quit_called_off_with_esc_keeps_the_headset_awake(self, tmp_path):
        events = self._end_the_children(tmp_path, parking=True)

        assert events == ["the children end"]


class TestShutdownChildren:

    def test_kills_the_recorded_children_but_never_a_recycled_pid(self, tmp_path):
        children = _recorded_children(
            main_funestra_pid=ChildProcess(pid=200, created_at=111),
            portrait_pid=ChildProcess(pid=300, created_at=222),
        )
        live_creation_times = {200: 111, 300: 999}
        with patch(
            "fun_time.windows_bridge_orchestrator.process_started",
            side_effect=live_creation_times.get,
        ), patch("fun_time.windows_bridge_orchestrator.kill_process_tree") as mock_kill, \
             patch("fun_time.windows_bridge_orchestrator.close_window"):
            _shutdown_children(children, NullProgress(), state_dir=tmp_path)

        mock_kill.assert_called_once_with(200)

    def test_every_recorded_child_belongs_to_a_reported_group(self, tmp_path):
        killed: list[int] = []
        with patch(
            "fun_time.windows_bridge_orchestrator.process_started",
            side_effect=lambda pid: pid * 10,
        ), patch("fun_time.windows_bridge_orchestrator.close_window"), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree",
                   side_effect=killed.append):
            children = identify_children(_fake_startup_result())
            _shutdown_children(children, NullProgress(), state_dir=tmp_path)

        assert sorted(killed) == sorted(child.pid for child in children.values())

    def test_the_broker_is_never_a_recorded_child_so_teardown_leaves_it_running(self):
        with patch(
            "fun_time.windows_bridge_orchestrator.process_started",
            side_effect=lambda pid: pid * 10,
        ):
            children = identify_children(_fake_startup_result())

        assert not any("broker" in key for key in children)


class TestWritePidsFile:
    def _write(self, tmp_path):
        with patch(
            "fun_time.windows_bridge_orchestrator.process_started",
            side_effect=lambda pid: pid * 10,
        ):
            children = identify_children(_fake_startup_result())
        pids_path = tmp_path / "pids.ini"
        write_pids_file(pids_path, children)

        parser = configparser.ConfigParser()
        parser.read(str(pids_path), encoding="utf-8")
        return parser

    def test_writes_all_pids(self, tmp_path):
        parser = self._write(tmp_path)

        assert parser.getint("pids", "main_funestra_pid") == 200
        assert parser.getint("pids", "portrait_pid") == 300
        assert parser.getint("pids", "landscape_pid") == 400
        assert parser.getint("pids", "dashboard_pid") == 500
        assert parser.getint("pids", "audio_pid") == 700

    def test_writes_the_creation_time_that_pins_each_pid(self, tmp_path):
        parser = self._write(tmp_path)

        assert parser.getint("created_at", "main_funestra_pid") == 2000
        assert parser.getint("created_at", "audio_pid") == 7000


class TestHotkeySuspendDuringIntegration:
    def _mailbox_before_teardown_writes_its_exit(self, cfg_factory, tmp_path, **session_kwargs):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )
        state_dir = tmp_path / "state"
        ahk_cmd_file = state_dir / "ahk_cmd.txt"
        seen: list[str | None] = []

        def fake_sequence(**kwargs):
            seen.append(ahk_cmd_file.read_text(encoding="utf-8")
                        if ahk_cmd_file.exists() else None)
            return _fake_startup_result()

        fake_ahk_proc = MagicMock()
        fake_ahk_proc.wait.return_value = 0

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence", side_effect=fake_sequence), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen", return_value=fake_ahk_proc), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree"):
            _a_session(
                manifest_path=manifest_path,
                ahk_exe="ahk.exe",
                hotkey_script="hotkeys.ahk",
                state_dir=state_dir,
                project_dir=tmp_path,
                **session_kwargs,
            )

        return seen

    def test_writes_suspend_command_during_integration(self, cfg_factory, tmp_path):
        seen = self._mailbox_before_teardown_writes_its_exit(
            cfg_factory, tmp_path, env=SessionEnvironment(integration=True, show_overlays=False))

        assert seen == ["suspend_hotkeys"]

    def test_no_suspend_command_outside_integration(self, cfg_factory, tmp_path):
        assert self._mailbox_before_teardown_writes_its_exit(cfg_factory, tmp_path) == [None]


class TestRunPythonOrchestratedBridge:
    def test_the_loading_screen_then_the_hotkeys_then_the_startup_then_the_closing_screen(
        self, cfg_factory, tmp_path,
    ):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )

        calls: list[str] = []

        def fake_sequence(**kwargs):
            calls.append("startup_sequence")
            return _fake_startup_result()

        fake_ahk_proc = MagicMock()
        fake_ahk_proc.wait.return_value = 0
        fake_loading_proc = MagicMock()
        fake_loading_proc.wait.return_value = 0

        def launched_by_another_thread_at_no_fixed_moment():
            return MagicMock(wait=MagicMock(return_value=0))

        def fake_popen(cmd, **kwargs):
            if "loading_screen" in str(cmd):
                calls.append("launch_loading")
                return fake_loading_proc
            if "closing_screen" in str(cmd):
                calls.append("launch_closing")
                return fake_loading_proc
            if "ahk.exe" in str(cmd):
                calls.append("launch_ahk")
                return fake_ahk_proc
            return launched_by_another_thread_at_no_fixed_moment()

        killed_pids: list[int] = []

        def fake_kill_tree(pid):
            killed_pids.append(pid)

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence", side_effect=fake_sequence), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen", side_effect=fake_popen), \
             patch("fun_time.windows_bridge_orchestrator.process_started", side_effect=lambda pid: pid * 10), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree", side_effect=fake_kill_tree):
            ended = _a_session(
                manifest_path=manifest_path,
                ahk_exe=str(tmp_path / "ahk.exe"),
                hotkey_script=str(tmp_path / "hotkeys.ahk"),
                state_dir=tmp_path / "state",
                project_dir=tmp_path,
            )

        assert calls == ["launch_loading", "launch_ahk", "startup_sequence", "launch_closing"]
        assert ended == SessionOver(0)

        assert 200 in killed_pids
        assert 300 in killed_pids
        assert 400 in killed_pids
        assert 500 in killed_pids
        assert 700 in killed_pids


    def test_lets_the_browser_pages_read_the_live_omnipause_state(self, cfg_factory, tmp_path):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )

        fake_proc = MagicMock()
        fake_proc.wait.return_value = 0

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence",
                   side_effect=lambda **kwargs: _fake_startup_result()), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen", return_value=fake_proc), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree"), \
             patch("fun_time.windows_bridge_orchestrator.DispatchLoopRunner") as mock_runner, \
             patch("fun_time.windows_bridge_orchestrator.serve_loopback") as mock_serve:
            _a_session(
                manifest_path=manifest_path, ahk_exe="ahk.exe", hotkey_script="hotkeys.ahk",
                state_dir=tmp_path / "state", project_dir=tmp_path,
            )

        omni_paused = mock_serve.call_args.kwargs["omni_paused"]
        mock_runner.return_value.answering.state = BridgeState(omni_paused=True)
        assert omni_paused() is True
        mock_runner.return_value.answering.state = BridgeState(omni_paused=False)
        assert omni_paused() is False

    def test_a_session_with_its_own_browser_window_runs_the_slideshow_on_it(self, cfg_factory, tmp_path):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )
        fake_proc = MagicMock()
        fake_proc.wait.return_value = 0

        with (
            patch("fun_time.windows_bridge_orchestrator.run_startup_sequence",
                  side_effect=lambda **kwargs: replace(_fake_startup_result(), rfb_hwnd=55555)),
            patch("fun_time.windows_bridge_orchestrator.subprocess.Popen", return_value=fake_proc),
            patch("fun_time.windows_bridge_orchestrator.kill_process_tree"),
            patch("fun_time.windows_bridge_orchestrator.rfb_slideshow_on") as slideshow_on,
            patch("fun_time.windows_bridge_orchestrator.DispatchLoopRunner") as mock_runner,
        ):
            _a_session(
                manifest_path=manifest_path, ahk_exe="ahk.exe", hotkey_script="hotkeys.ahk",
                state_dir=tmp_path / "state", project_dir=tmp_path,
            )

        slideshow_on.assert_called_once_with(55555)
        assert mock_runner.call_args.args[2].rfb_slideshow is slideshow_on.return_value

    def test_a_session_without_a_browser_window_has_no_slideshow(self, cfg_factory, tmp_path):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )
        fake_proc = MagicMock()
        fake_proc.wait.return_value = 0

        with (
            patch("fun_time.windows_bridge_orchestrator.run_startup_sequence",
                  side_effect=lambda **kwargs: _fake_startup_result()),
            patch("fun_time.windows_bridge_orchestrator.subprocess.Popen", return_value=fake_proc),
            patch("fun_time.windows_bridge_orchestrator.kill_process_tree"),
            patch("fun_time.windows_bridge_orchestrator.rfb_slideshow_on") as slideshow_on,
            patch("fun_time.windows_bridge_orchestrator.DispatchLoopRunner") as mock_runner,
        ):
            _a_session(
                manifest_path=manifest_path, ahk_exe="ahk.exe", hotkey_script="hotkeys.ahk",
                state_dir=tmp_path / "state", project_dir=tmp_path,
            )

        slideshow_on.assert_not_called()
        assert mock_runner.call_args.args[2].rfb_slideshow is None

    def test_every_session_watches_for_clicks_into_text_fields(self, cfg_factory, tmp_path):
        manifest_path = write_windows_bridge_manifest(
            load_config(cfg_factory()), tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )
        fake_proc = MagicMock()
        fake_proc.wait.return_value = 0

        with (
            patch("fun_time.windows_bridge_orchestrator.run_startup_sequence",
                  side_effect=lambda **kwargs: replace(_fake_startup_result(), rfb_hwnd=0)),
            patch("fun_time.windows_bridge_orchestrator.subprocess.Popen", return_value=fake_proc),
            patch("fun_time.windows_bridge_orchestrator.kill_process_tree"),
            patch("fun_time.windows_bridge_orchestrator.DispatchLoopRunner") as mock_runner,
        ):
            _a_session(
                manifest_path=manifest_path, ahk_exe="ahk.exe", hotkey_script="hotkeys.ahk",
                state_dir=tmp_path / "state", project_dir=tmp_path,
            )

        assert isinstance(mock_runner.call_args.args[2].press_and_caret_watch, PressAndCaretWatch)

    def test_a_session_beside_another_can_serve_on_a_port_of_its_own(self, cfg_factory, tmp_path):
        cfg = load_config(cfg_factory({"loopback_port": 54321}))
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )

        fake_proc = MagicMock()
        fake_proc.wait.return_value = 0

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence",
                   side_effect=lambda **kwargs: _fake_startup_result()), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen", return_value=fake_proc), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree"), \
             patch("fun_time.windows_bridge_orchestrator.serve_loopback") as mock_serve:
            _a_session(
                manifest_path=manifest_path, ahk_exe="ahk.exe", hotkey_script="hotkeys.ahk",
                state_dir=tmp_path / "state", project_dir=tmp_path,
            )

        assert mock_serve.call_args.kwargs["port"] == 54321

    def test_a_session_that_ends_frees_the_loopback_port_for_the_next(self, cfg_factory, tmp_path):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )

        fake_proc = MagicMock()
        fake_proc.wait.return_value = 0
        server = MagicMock()

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence",
                   side_effect=lambda **kwargs: _fake_startup_result()), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen", return_value=fake_proc), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree"), \
             patch("fun_time.windows_bridge_orchestrator.serve_loopback", return_value=server):
            _a_session(
                manifest_path=manifest_path, ahk_exe="ahk.exe", hotkey_script="hotkeys.ahk",
                state_dir=tmp_path / "state", project_dir=tmp_path,
            )

        server.shutdown.assert_called_once_with()
        server.server_close.assert_called_once_with()

    def test_a_busy_port_leaves_nothing_to_shut_down(self, cfg_factory, tmp_path):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )

        fake_proc = MagicMock()
        fake_proc.wait.return_value = 0

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence",
                   side_effect=lambda **kwargs: _fake_startup_result()), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen", return_value=fake_proc), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree"), \
             patch("fun_time.windows_bridge_orchestrator.serve_loopback",
                   side_effect=OSError("port busy")):
            assert _a_session(
                manifest_path=manifest_path, ahk_exe="ahk.exe", hotkey_script="hotkeys.ahk",
                state_dir=tmp_path / "state", project_dir=tmp_path,
            ) == SessionOver(0)

    def test_passes_manifest_and_pids_file_to_ahk(self, cfg_factory, tmp_path):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )

        popen_cmds: list[list] = []

        def fake_sequence(**kwargs):
            return _fake_startup_result()

        fake_ahk_proc = MagicMock()
        fake_ahk_proc.wait.return_value = 0
        fake_loading_proc = MagicMock()
        fake_loading_proc.wait.return_value = 0

        def fake_popen(cmd, **kwargs):
            popen_cmds.append(list(cmd))
            if "loading_screen" in str(cmd):
                return fake_loading_proc
            return fake_ahk_proc

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence", side_effect=fake_sequence), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen", side_effect=fake_popen), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree"):
            _a_session(
                manifest_path=manifest_path,
                ahk_exe="C:\\ahk.exe",
                hotkey_script="C:\\hotkeys.ahk",
                state_dir=tmp_path / "state",
                project_dir=tmp_path,
            )


        ahk_cmd = next(c for c in popen_cmds if "ahk.exe" in str(c))
        assert ahk_cmd[0] == "C:\\ahk.exe"
        assert ahk_cmd[1] == "C:\\hotkeys.ahk"
        assert ahk_cmd[2] == str(manifest_path)
        assert ahk_cmd[3].endswith(".ini")
        assert ahk_cmd[4] == str(os.getpid())


class TestLoadingScreenLifecycle:
    def test_loading_screen_launched_in_normal_mode(self, cfg_factory, tmp_path):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )

        result_with_hwnds = StartupResult(
            main_funestra_pid=200, portrait_pid=300, landscape_pid=400,
            dashboard_pid=500, audio_pid=700,
            )

        popen_calls: list[list] = []
        fake_ahk_proc = MagicMock()
        fake_ahk_proc.wait.return_value = 0
        fake_loading_proc = MagicMock()
        fake_loading_proc.wait.return_value = 0

        def fake_popen(cmd, **kwargs):
            popen_calls.append(cmd)
            if "loading_screen" in str(cmd):
                return fake_loading_proc
            return fake_ahk_proc

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence", return_value=result_with_hwnds), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen", side_effect=fake_popen), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree"):
            _a_session(
                manifest_path=manifest_path,
                ahk_exe="ahk.exe",
                hotkey_script="hotkeys.ahk",
                state_dir=tmp_path / "state",
                project_dir=tmp_path,
            )

        loading_cmd = [c for c in popen_calls if "loading_screen" in str(c)]
        assert len(loading_cmd) == 1, "Loading screen subprocess not launched"

    def test_the_pids_file_is_written_only_after_the_reveal(self, cfg_factory, tmp_path):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )
        order: list[str] = []
        fake_proc = MagicMock()
        fake_proc.wait.return_value = 0
        reveal, write_pids = windows_bridge_orchestrator._reveal_the_app, write_pids_file

        def revealing(*args, **kwargs):
            order.append("reveal")
            return reveal(*args, **kwargs)

        def writing_pids(*args, **kwargs):
            order.append("pids file")
            return write_pids(*args, **kwargs)

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence", return_value=_fake_startup_result()), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen", return_value=fake_proc), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree"), \
             patch("fun_time.windows_bridge_orchestrator._reveal_the_app", side_effect=revealing), \
             patch("fun_time.windows_bridge_orchestrator.write_pids_file", side_effect=writing_pids):
            _a_session(
                manifest_path=manifest_path,
                ahk_exe="ahk.exe",
                hotkey_script="hotkeys.ahk",
                state_dir=tmp_path / "state",
                project_dir=tmp_path,
            )

        assert order == ["reveal", "pids file"], (
            "the hotkey script logs 'Session up' the moment the pids file exists, and a start "
            "waiting on that line would read windows the reveal had not yet put in order")

    def test_loading_screen_skipped_in_integration_mode(self, cfg_factory, tmp_path):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )

        popen_calls: list[list] = []
        fake_ahk_proc = MagicMock()
        fake_ahk_proc.wait.return_value = 0

        def fake_popen(cmd, **kwargs):
            popen_calls.append(cmd)
            return fake_ahk_proc

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence", return_value=_fake_startup_result()), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen", side_effect=fake_popen), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree"):
            _a_session(
                manifest_path=manifest_path,
                ahk_exe="ahk.exe",
                hotkey_script="hotkeys.ahk",
                state_dir=tmp_path / "state",
                project_dir=tmp_path,
                env=SessionEnvironment(integration=True, show_overlays=False),
            )

        loading_cmds = [c for c in popen_calls if "loading_screen" in str(c)]
        assert len(loading_cmds) == 0, "Loading screen launched in integration mode"

    def test_the_record_decides_the_loading_screen_and_the_environment_does_not(
            self, cfg_factory, tmp_path):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )

        popen_calls: list[list] = []
        fake_ahk_proc = MagicMock()
        fake_ahk_proc.wait.return_value = 0

        def fake_popen(cmd, **kwargs):
            popen_calls.append(cmd)
            return fake_ahk_proc

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence", return_value=_fake_startup_result()),              patch("fun_time.windows_bridge_orchestrator.subprocess.Popen", side_effect=fake_popen),              patch("fun_time.windows_bridge_orchestrator.kill_process_tree"):
            _a_session(
                manifest_path=manifest_path,
                ahk_exe="ahk.exe",
                hotkey_script="hotkeys.ahk",
                state_dir=tmp_path / "state",
                project_dir=tmp_path,
                env=SessionEnvironment(integration=True, show_overlays=False),
            )

        assert not [c for c in popen_calls if "loading_screen" in str(c)]

    def test_the_sequencers_window_moves_get_the_sessions_own_record(self, cfg_factory, tmp_path):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )
        env = SessionEnvironment(integration=True, show_overlays=False)

        fake_ahk_proc = MagicMock()
        fake_ahk_proc.wait.return_value = 0

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence",
                   return_value=_fake_startup_result()) as sequence, \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen",
                   return_value=fake_ahk_proc), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree"):
            _a_session(
                manifest_path=manifest_path,
                ahk_exe="ahk.exe",
                hotkey_script="hotkeys.ahk",
                state_dir=tmp_path / "state",
                project_dir=tmp_path,
                env=env,
            )

        assert sequence.call_args.kwargs["env"] == env

    def test_the_dispatch_loops_activations_get_the_sessions_own_record(self, cfg_factory, tmp_path):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )
        env = SessionEnvironment(integration=True, show_overlays=False)

        fake_ahk_proc = MagicMock()
        fake_ahk_proc.wait.return_value = 0

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence",
                   return_value=_fake_startup_result()), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen",
                   return_value=fake_ahk_proc), \
             patch("fun_time.windows_bridge_orchestrator.DispatchLoopRunner") as runner, \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree"):
            _a_session(
                manifest_path=manifest_path,
                ahk_exe="ahk.exe",
                hotkey_script="hotkeys.ahk",
                state_dir=tmp_path / "state",
                project_dir=tmp_path,
                env=env,
            )

        assert runner.call_args.kwargs["env"] == env

    def test_the_dispatch_loop_is_handed_the_browser_shortcut_the_manifest_names(
        self, cfg_factory, tmp_path,
    ):
        cfg = load_config(cfg_factory({"random_faves_browser": {
            "enabled": True,
            "profile_name": "Profile 9",
            "shortcut_path": str(tmp_path / "browser.lnk"),
        }}))
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )
        fake_ahk_proc = MagicMock()
        fake_ahk_proc.wait.return_value = 0
        shortcut = Shortcut(target=r"C:\Browser\browser.exe", work_dir=r"C:\Browser",
                            arguments='--profile-directory="Profile 9"')

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence",
                   return_value=_fake_startup_result()), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen",
                   return_value=fake_ahk_proc), \
             patch("fun_time.windows_bridge_orchestrator.resolve_shortcut",
                   return_value=shortcut) as resolve, \
             patch("fun_time.windows_bridge_orchestrator.DispatchLoopRunner") as runner, \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree"):
            _a_session(
                manifest_path=manifest_path,
                ahk_exe="ahk.exe",
                hotkey_script="hotkeys.ahk",
                state_dir=tmp_path / "state",
                project_dir=tmp_path,
                env=SessionEnvironment(integration=True, show_overlays=False),
            )

        resolve.assert_called_once_with(
            LaunchManifest.read(manifest_path).random_faves_browser.shortcut_path)
        assert runner.call_args.args[2].rfb_shortcut == shortcut

    @pytest.mark.parametrize("already_open", [True, False])
    def test_the_dispatch_loop_is_told_whether_the_hosted_app_was_already_open(
        self, cfg_factory, tmp_path, already_open,
    ):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )
        fake_ahk_proc = MagicMock()
        fake_ahk_proc.wait.return_value = 0

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence",
                   return_value=replace(_fake_startup_result(),
                                        origenerator_already_open=already_open)), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen",
                   return_value=fake_ahk_proc), \
             patch("fun_time.windows_bridge_orchestrator.DispatchLoopRunner") as runner, \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree"):
            _a_session(
                manifest_path=manifest_path,
                ahk_exe="ahk.exe",
                hotkey_script="hotkeys.ahk",
                state_dir=tmp_path / "state",
                project_dir=tmp_path,
                env=SessionEnvironment(integration=True, show_overlays=False),
            )

        assert runner.call_args.args[2].origenerator_already_open is already_open

    @pytest.mark.parametrize("showing_a_slideshow", [True, False])
    def test_the_dispatch_loop_is_told_whether_the_hosted_app_was_showing_a_slideshow(
        self, cfg_factory, tmp_path, showing_a_slideshow,
    ):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )
        fake_ahk_proc = MagicMock()
        fake_ahk_proc.wait.return_value = 0

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence",
                   return_value=replace(_fake_startup_result(),
                                        origenerator_showing_a_slideshow=showing_a_slideshow)), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen",
                   return_value=fake_ahk_proc), \
             patch("fun_time.windows_bridge_orchestrator.DispatchLoopRunner") as runner, \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree"):
            _a_session(
                manifest_path=manifest_path,
                ahk_exe="ahk.exe",
                hotkey_script="hotkeys.ahk",
                state_dir=tmp_path / "state",
                project_dir=tmp_path,
                env=SessionEnvironment(integration=True, show_overlays=False),
            )

        assert runner.call_args.args[2].origenerator_showing_a_slideshow is showing_a_slideshow


class TestKeepingTheHostedApp:
    def test_a_crossing_parks_it_and_records_it_instead_of_killing_it(self, tmp_path):
        killed: list[int] = []
        with patch("fun_time.windows_bridge_orchestrator.kill_recorded_child",
                   side_effect=lambda child: killed.append(child.pid)), \
             patch("fun_time.windows_bridge_orchestrator.close_window"), \
             patch("fun_time.windows_bridge_orchestrator.find_origenerators_window",
                   return_value=4242), \
             patch("fun_time.windows_bridge_orchestrator.hide_window") as parked, \
             patch("fun_time.windows_bridge_orchestrator._let_origenerator_save_and_close"
                   ) as closed:
            children = _recorded_children(
                origenerator_pid=ChildProcess(pid=7071, created_at=90),
            )
            _shutdown_children(children, NullProgress(), state_dir=tmp_path,
                farewell=HostedAppFarewell(tmp_path / "origenerator_cmd.txt", keep=True))

        parked.assert_called_once_with(4242)
        closed.assert_not_called()
        assert children["origenerator_pid"].pid not in killed
        assert kept_origenerator(tmp_path) == (
            children["origenerator_pid"].pid, children["origenerator_pid"].created_at, False,
        )

    def test_a_crossing_closes_its_slideshows_on_the_channel_it_was_launched_with(
        self, cfg_factory, tmp_path,
    ):
        with patch("fun_time.windows_bridge_orchestrator.find_origenerators_window",
                   return_value=4242), \
             patch("fun_time.windows_bridge_orchestrator.hide_window"):
            _run_a_session(cfg_factory, tmp_path, SessionRun(crossing=VR))

        channel = Path(LaunchManifest.read(
            tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME).commands.origenerator_cmd_file)
        assert channel.exists(), "the parked app was never told to close its slideshows"
        assert channel.read_text(encoding="utf-8").splitlines()[-1] == "CLOSE_SLIDESHOWS"

    def test_esc_on_the_closing_screen_parks_it_for_fun_time_coming_back(
        self, cfg_factory, tmp_path,
    ):
        def esc():
            (tmp_path / "state" / CANCEL_FILENAME).write_text("cancel\n", encoding="utf-8")

        with patch("fun_time.windows_bridge_orchestrator.find_origenerators_window",
                   return_value=4242), \
             patch("fun_time.windows_bridge_orchestrator.hide_window"):
            _run_a_session(cfg_factory, tmp_path, SessionRun(asked_to_end=True, at_loading_screen_up=esc))

        channel = Path(LaunchManifest.read(
            tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME).commands.origenerator_cmd_file)
        assert channel.exists(), "the hosted app was closed rather than parked"
        assert channel.read_text(encoding="utf-8").splitlines()[-1] == "CLOSE_SLIDESHOWS"

    def test_a_quit_that_goes_on_after_all_closes_what_esc_had_parked(
        self, cfg_factory, tmp_path,
    ):
        flag = tmp_path / "state" / CANCEL_FILENAME
        real_shutdown = windows_bridge_orchestrator._shutdown_children

        def then_the_quit_chord(*args, **kwargs):
            real_shutdown(*args, **kwargs)
            flag.write_text("cancel\nquit\n", encoding="utf-8")

        with patch("fun_time.windows_bridge_orchestrator.find_origenerators_window",
                   return_value=4242), \
             patch("fun_time.windows_bridge_orchestrator.hide_window"), \
             patch("fun_time.windows_bridge_orchestrator._shutdown_children",
                   side_effect=then_the_quit_chord), \
             patch("fun_time.windows_bridge_orchestrator."
                   "let_go_of_a_kept_origenerator") as closed:
            state_dir = _run_a_session(cfg_factory, tmp_path, SessionRun(asked_to_end=True, at_loading_screen_up=lambda: flag.write_text("cancel\n", encoding="utf-8")))

        assert closed.call_count == 1
        assert closed.call_args.args[0] == state_dir

    def test_an_ordinary_quit_closes_it_and_leaves_no_record(self, tmp_path):
        with patch("fun_time.windows_bridge_orchestrator.kill_recorded_child"), \
             patch("fun_time.windows_bridge_orchestrator.close_window"), \
             patch("fun_time.windows_bridge_orchestrator._let_origenerator_save_and_close"
                   ) as closed:
            _shutdown_children(_recorded_children(), NullProgress(), state_dir=tmp_path)

        closed.assert_called_once()
        assert kept_origenerator(tmp_path) is None

    def test_an_ordinary_quit_hands_a_taken_over_app_back_instead_of_closing_it(self, tmp_path):
        killed: list[int] = []
        channel = tmp_path / "origenerator_cmd.txt"
        with patch("fun_time.windows_bridge_orchestrator.kill_recorded_child",
                   side_effect=lambda child: killed.append(child.pid)), \
             patch("fun_time.windows_bridge_orchestrator.close_window"), \
             patch("fun_time.windows_bridge_orchestrator._let_origenerator_save_and_close"
                   ) as closed:
            _shutdown_children(_recorded_children(origenerator_pid=ChildProcess(pid=7071, created_at=90)),
                NullProgress(), state_dir=tmp_path,
                farewell=HostedAppFarewell(channel, taken_over=True))

        closed.assert_not_called()
        assert 7071 not in killed
        assert channel.read_text(encoding="utf-8").split() == ["RELEASE"]

    def test_a_force_quit_closes_a_taken_over_app_instead_of_handing_it_back(self, tmp_path):
        killed: list[int] = []
        channel = tmp_path / "origenerator_cmd.txt"
        force_quit_marker_path(tmp_path).write_text("force quit", encoding="utf-8")
        with patch("fun_time.windows_bridge_orchestrator.kill_recorded_child",
                   side_effect=lambda child: killed.append(child.pid)),              patch("fun_time.windows_bridge_orchestrator.close_window"),              patch("fun_time.windows_bridge_orchestrator._let_origenerator_save_and_close"
                   ) as closed:
            _shutdown_children(_recorded_children(origenerator_pid=ChildProcess(pid=7071, created_at=90)),
                NullProgress(), state_dir=tmp_path,
                farewell=HostedAppFarewell(channel, taken_over=True))

        closed.assert_called_once()
        assert 7071 in killed
        assert not channel.exists()

    def test_a_session_that_took_the_app_over_hands_it_back_when_it_ends(
        self, cfg_factory, tmp_path,
    ):
        events: list[str] = []
        _run_a_session(cfg_factory, tmp_path, SessionRun(events=events, result=replace(_fake_startup_result(), origenerator_taken_over=True)))

        channel = Path(LaunchManifest.read(
            tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME).commands.origenerator_cmd_file)
        assert channel.read_text(encoding="utf-8").splitlines()[-1] == "RELEASE"
        assert "kill:800" not in events

    @pytest.mark.parametrize(("forced", "taken_over", "reminded"), [
        (False, False, ["Fun Time"]), (False, True, []), (True, False, [])],
        ids=["closing everything", "handing Origenerator back", "a force quit"])
    def test_closing_fun_time_reminds_him_to_turn_the_osr2_off_unless_it_was_a_force_quit(
        self, cfg_factory, tmp_path, forced, taken_over, reminded,
    ):
        asked: list[str] = []

        def startup_ended_by(_pid):
            if forced:
                force_quit_marker_path(tmp_path / "state").write_text("force quit", encoding="utf-8")

        with patch("fun_time.session_ending.remind_to_turn_off",
                   side_effect=lambda _state, *, closed: asked.append(closed)):
            _run_a_session(cfg_factory, tmp_path, SessionRun(
                events=[], while_ending=startup_ended_by,
                result=replace(_fake_startup_result(), origenerator_taken_over=taken_over)))

        assert asked == reminded

    def test_a_crossing_keeps_a_taken_over_app_as_one_to_hand_back(self, tmp_path):
        channel = tmp_path / "origenerator_cmd.txt"
        with patch("fun_time.windows_bridge_orchestrator.kill_recorded_child"), \
             patch("fun_time.windows_bridge_orchestrator.close_window"), \
             patch("fun_time.windows_bridge_orchestrator.find_origenerators_window",
                   return_value=4242), \
             patch("fun_time.windows_bridge_orchestrator.hide_window"):
            _shutdown_children(_recorded_children(origenerator_pid=ChildProcess(pid=7071, created_at=90)),
                NullProgress(), state_dir=tmp_path,
                farewell=HostedAppFarewell(channel, keep=True, taken_over=True))

        assert kept_origenerator(tmp_path).taken_over
        assert channel.read_text(encoding="utf-8").splitlines()[-1] == "CLOSE_SLIDESHOWS"

    def test_a_crossing_keeps_an_origenerator_he_had_open_as_a_preview(self, tmp_path):
        the_preview = partial(lookup_hosted, caption=window_title(
            ORIGENERATOR_TITLE, Preview(feature="a fabricated feature")))
        with patch("fun_time.windows_bridge_orchestrator.kill_recorded_child"), \
             patch("fun_time.fun_time_windows.find_window_for_process", side_effect=the_preview), \
             patch("fun_time.windows_bridge_orchestrator.hide_window") as parked:
            _shutdown_children(_recorded_children(
                    origenerator_pid=ChildProcess(pid=HOSTED_PID, created_at=90)),
                NullProgress(), state_dir=tmp_path,
                farewell=HostedAppFarewell(
                    tmp_path / "origenerator_cmd.txt", keep=True, taken_over=True))

        parked.assert_called_once_with(HOSTED_HWND)
        assert kept_origenerator(tmp_path).taken_over

    def test_a_window_that_cannot_be_found_is_closed_rather_than_kept(self, tmp_path):
        with patch("fun_time.windows_bridge_orchestrator.kill_recorded_child"), \
             patch("fun_time.windows_bridge_orchestrator.close_window"), \
             patch("fun_time.windows_bridge_orchestrator.find_origenerators_window",
                   return_value=0), \
             patch("fun_time.windows_bridge_orchestrator._let_origenerator_save_and_close"
                   ) as closed:
            _shutdown_children(
                _recorded_children(origenerator_pid=ChildProcess(pid=7071, created_at=90)),
                NullProgress(), state_dir=tmp_path,
                farewell=HostedAppFarewell(tmp_path / "origenerator_cmd.txt", keep=True),
            )

        closed.assert_called_once()
        assert kept_origenerator(tmp_path) is None

    def test_a_record_whose_process_is_gone_is_forgotten_not_killed(self, tmp_path):
        keep_the_origenerator(tmp_path, pid=999999, created_at=1)
        with patch("fun_time.windows_bridge_orchestrator.process_started",
                   return_value=None), \
             patch("fun_time.windows_bridge_orchestrator.kill_recorded_child") as killed:
            windows_bridge_orchestrator.let_go_of_a_kept_origenerator(
                tmp_path, tmp_path / "origenerator_cmd.txt")

        killed.assert_not_called()
        assert kept_origenerator(tmp_path) is None

    def test_a_record_that_still_matches_is_closed(self, tmp_path):
        keep_the_origenerator(tmp_path, pid=999999, created_at=1)
        with patch("fun_time.windows_bridge_orchestrator.process_started",
                   return_value=1), \
             patch("fun_time.windows_bridge_orchestrator._let_origenerator_save_and_close"
                   ) as closed, \
             patch("fun_time.windows_bridge_orchestrator.kill_recorded_child") as killed:
            windows_bridge_orchestrator.let_go_of_a_kept_origenerator(
                tmp_path, tmp_path / "origenerator_cmd.txt")

        closed.assert_called_once()
        killed.assert_called_once()
        assert kept_origenerator(tmp_path) is None

    def test_a_kept_app_that_was_taken_over_is_handed_back_not_closed(self, tmp_path):
        channel = tmp_path / "origenerator_cmd.txt"
        keep_the_origenerator(tmp_path, pid=999999, created_at=1, taken_over=True)
        with patch("fun_time.windows_bridge_orchestrator.process_started",
                   return_value=1), \
             patch("fun_time.windows_bridge_orchestrator._let_origenerator_save_and_close"
                   ) as closed, \
             patch("fun_time.windows_bridge_orchestrator.kill_recorded_child") as killed:
            windows_bridge_orchestrator.let_go_of_a_kept_origenerator(tmp_path, channel)

        closed.assert_not_called()
        killed.assert_not_called()
        assert channel.read_text(encoding="utf-8").split() == ["RELEASE"]
        assert kept_origenerator(tmp_path) is None

    def test_a_force_quit_closes_a_kept_app_that_was_taken_over(self, tmp_path):
        channel = tmp_path / "origenerator_cmd.txt"
        keep_the_origenerator(tmp_path, pid=999999, created_at=1, taken_over=True)
        force_quit_marker_path(tmp_path).write_text("force quit", encoding="utf-8")
        with patch("fun_time.windows_bridge_orchestrator.process_started",
                   return_value=1), \
             patch("fun_time.windows_bridge_orchestrator._let_origenerator_save_and_close"
                   ) as closed, \
             patch("fun_time.windows_bridge_orchestrator.kill_recorded_child") as killed:
            windows_bridge_orchestrator.let_go_of_a_kept_origenerator(tmp_path, channel)

        closed.assert_called_once()
        killed.assert_called_once()
        assert not channel.exists()
        assert kept_origenerator(tmp_path) is None


@dataclass(frozen=True)
class SessionRun:
    events: list[str] = field(default_factory=list)
    ready: bool = True
    env: SessionEnvironment = ORDINARY_SESSION
    crossing: object = None
    at_loading_screen_up: Callable = lambda: None
    asked_to_end: bool = False
    overrides: dict | None = None
    launches: dict[str, dict] | None = None
    result: StartupResult | None = None
    while_ending: Callable = lambda pid: None


def _run_a_session(cfg_factory, tmp_path, run: SessionRun | None = None):
    run = run or SessionRun()
    events, ready, env, crossing = run.events, run.ready, run.env, run.crossing
    at_loading_screen_up, asked_to_end, overrides = run.at_loading_screen_up, run.asked_to_end, run.overrides
    launches, result, while_ending = run.launches, run.result, run.while_ending
    cfg = load_config(cfg_factory(overrides))
    manifest_path = write_windows_bridge_manifest(
        cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
    )
    state_dir = tmp_path / "state"
    if crossing is not None:
        state_dir.mkdir(parents=True, exist_ok=True)
        request_handoff(state_dir, crossing)

    def start_up(**_kwargs):
        if asked_to_end:
            (state_dir / SESSION_END_MARKER).write_text("the quit chord", encoding="utf-8")
        return _fake_startup_result()

    fake_ahk_proc = MagicMock()
    fake_ahk_proc.wait.return_value = 0
    fake_overlay_proc = MagicMock()
    fake_overlay_proc.wait.return_value = 0

    def fake_popen(cmd, **kwargs):
        if launches is not None:
            launches[" ".join(map(str, cmd))] = kwargs
        for module, progress in (
            ("closing_screen", state_dir / SHUTDOWN_PROGRESS_FILENAME),
            ("transition_screen", crossing_progress_path(state_dir)),
        ):
            if module not in str(cmd):
                continue
            events.append("loading_screen_up")
            at_loading_screen_up()
            if ready:
                ready_file_for(progress).write_text("", encoding="utf-8")
            return fake_overlay_proc
        if "loading_screen" in str(cmd):
            return fake_overlay_proc
        return fake_ahk_proc

    def end(pid):
        events.append(f"kill:{pid}")
        while_ending(pid)

    with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence",
               side_effect=start_up if result is None else None,
               return_value=result), \
         patch("fun_time.windows_bridge_orchestrator.subprocess.Popen", side_effect=fake_popen), \
         patch("fun_time.windows_bridge_orchestrator.process_started",
               side_effect=lambda pid: pid * 10), \
         patch("fun_time.windows_bridge_orchestrator.close_window",
               side_effect=lambda hwnd: events.append("close_browser")), \
         patch("fun_time.windows_bridge_orchestrator.kill_process_tree", side_effect=end):
        _a_session(
            manifest_path=manifest_path,
            ahk_exe="ahk.exe",
            hotkey_script="hotkeys.ahk",
            state_dir=state_dir,
            project_dir=tmp_path,
            env=env,
        )
    return state_dir


_WHAT_A_QUIT_TAKES_DOWN = {
    "kill:200", "kill:300", "kill:400", "kill:500", "kill:700", "kill:800",
}


class TestClosingScreenLifecycle:
    def test_the_closing_screen_goes_the_moment_the_fun_time_that_raised_it_does(
            self, cfg_factory, tmp_path):
        with patch("fun_time.windows_bridge_orchestrator.tie_to_this_process") as tie:
            _run_a_session(cfg_factory, tmp_path)

        assert tie.call_count == 1

    def test_the_closing_screens_first_look_finds_the_teardowns_first_phase(
            self, cfg_factory, tmp_path):
        seen_at_launch: list[str] = []

        def read_the_line():
            seen_at_launch.append(
                (tmp_path / "state" / SHUTDOWN_PROGRESS_FILENAME).read_text(encoding="utf-8"))

        _run_a_session(cfg_factory, tmp_path, SessionRun(at_loading_screen_up=read_the_line))

        assert parse_progress(seen_at_launch[0]).message == SHUTDOWN_PHASES[0].message

    def test_the_screen_a_crossing_leaves_standing_goes_on_without_it(self, cfg_factory, tmp_path):
        with patch("fun_time.windows_bridge_orchestrator.tie_to_this_process") as tie:
            _run_a_session(cfg_factory, tmp_path, SessionRun(crossing=VR))

        tie.assert_not_called()

    def test_the_loading_screen_is_up_before_the_first_window_goes(self, cfg_factory, tmp_path):
        events: list[str] = []

        _run_a_session(cfg_factory, tmp_path, SessionRun(events=events))

        assert events[0] == "loading_screen_up"
        assert set(events[1:]) == _WHAT_A_QUIT_TAKES_DOWN

    def test_an_interrupt_takes_the_children_down_as_a_quit_does(self, cfg_factory, tmp_path):
        events: list[str] = []

        with patch.object(windows_bridge_orchestrator, "wait_for_the_session_to_end",
                          side_effect=KeyboardInterrupt):
            _run_a_session(cfg_factory, tmp_path, SessionRun(events=events))

        assert events[0] == "loading_screen_up"
        assert set(events[1:]) == _WHAT_A_QUIT_TAKES_DOWN

    def test_the_loopback_server_stops_serving_under_the_closing_screen(
            self, cfg_factory, tmp_path):
        events: list[str] = []
        server = MagicMock()
        server.shutdown.side_effect = lambda: events.append("stopped serving")
        real_finish = PhaseProgress.finish

        def finished(self):
            real_finish(self)
            events.append("screen down")

        with patch("fun_time.windows_bridge_orchestrator.serve_loopback", return_value=server), \
             patch.object(PhaseProgress, "finish", finished):
            _run_a_session(cfg_factory, tmp_path, SessionRun(events=events))

        assert events.index("loading_screen_up") < events.index("stopped serving")
        assert events[-1] == "screen down"

    def test_every_sound_is_paused_before_the_loading_screen_goes_up(self, cfg_factory, tmp_path):
        paused_at_loading_screen_up: dict[str, str] = {}

        def read_the_sound_flags():
            manifest = LaunchManifest.read(tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME)
            commands = manifest.commands
            for flag in map(Path, (
                commands.main_funestra_paused_file, commands.audio_paused_file,
                manifest.portrait.paused_file, manifest.landscape.paused_file,
                commands.origenerator_paused_file,
            )):
                paused_at_loading_screen_up[flag.name] = (
                    flag.read_text(encoding="utf-8").strip() if flag.exists() else "unwritten")

        _run_a_session(cfg_factory, tmp_path, SessionRun(at_loading_screen_up=read_the_sound_flags))

        assert paused_at_loading_screen_up == {
            "main_player_paused.txt": "1",
            "audio_paused.txt": "1",
            "portrait_paused.txt": "1",
            "landscape_paused.txt": "1",
            "origenerator_paused.txt": "1",
        }

    @pytest.mark.parametrize("crossing", [None, VR], ids=["quit", "crossing"])
    def test_the_robot_hand_stops_and_the_osr2_parks_before_the_loading_screen_goes_up(
        self, cfg_factory, tmp_path, crossing,
    ):
        last_word_at_loading_screen_up: dict[str, str] = {}

        def read_the_device_channels():
            commands = LaunchManifest.read(tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME).commands
            for name, channel in (("genau", commands.genau_cmd_file),
                                  ("broker", commands.broker_cmd_file)):
                lines = (Path(channel).read_text(encoding="utf-8").splitlines()
                         if Path(channel).exists() else ["unwritten"])
                last_word_at_loading_screen_up[name] = lines[-1].strip()

        _run_a_session(cfg_factory, tmp_path, SessionRun(crossing=crossing, at_loading_screen_up=read_the_device_channels))

        assert last_word_at_loading_screen_up == {"genau": "PAUSE", "broker": "PARK"}

    def test_a_session_ended_with_the_osr2_retracted_leaves_it_retracted(
        self, cfg_factory, tmp_path,
    ):
        state_dir = tmp_path / "state"
        state_dir.mkdir(parents=True, exist_ok=True)
        write_shared_state(shared_state_path(state_dir), BridgeState(osr2_control=OSR2_RETRACTED))
        broker_at_loading_screen_up: list[str] = []

        def read_the_broker_channel():
            commands = LaunchManifest.read(tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME).commands
            broker_at_loading_screen_up.append(
                Path(commands.broker_cmd_file).read_text(encoding="utf-8").strip())

        _run_a_session(cfg_factory, tmp_path, SessionRun(at_loading_screen_up=read_the_broker_channel))

        assert broker_at_loading_screen_up == ["RETRACT"]

    def test_nothing_the_session_still_runs_can_set_the_robot_hand_going_again(
        self, cfg_factory, tmp_path,
    ):
        genau_under_the_loading_screen: list[str] = []

        def let_five_dispatch_ticks_pass():
            commands = LaunchManifest.read(tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME).commands
            time.sleep(0.25)
            genau_under_the_loading_screen.append(
                Path(commands.genau_cmd_file).read_text(encoding="utf-8").splitlines()[-1])

        _run_a_session(cfg_factory, tmp_path, SessionRun(at_loading_screen_up=let_five_dispatch_ticks_pass))

        assert genau_under_the_loading_screen == ["PAUSE"]

    def test_a_manifest_without_an_origenerator_flag_still_silences_the_rest(
        self, cfg_factory, tmp_path,
    ):
        manifest_path = write_windows_bridge_manifest(
            load_config(cfg_factory()), tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME)
        manifest = LaunchManifest.read(manifest_path)
        manifest = replace(manifest, commands=replace(manifest.commands,
                                                      origenerator_paused_file=""))

        silence_the_funestras(manifest)

        assert [Path(flag).read_text(encoding="utf-8") for flag in (
            manifest.commands.main_funestra_paused_file, manifest.commands.audio_paused_file,
            manifest.portrait.paused_file, manifest.landscape.paused_file,
        )] == ["1", "1", "1", "1"]

    def test_silencing_the_funestras_tells_the_sound_once_its_pause_is_written(
        self, cfg_factory, tmp_path,
    ):
        manifest_path = write_windows_bridge_manifest(
            load_config(cfg_factory()), tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME)
        manifest = LaunchManifest.read(manifest_path)
        sound = listen_for_the_session("127.0.0.1", 0, Path(manifest.commands.state_dir))

        silence_the_funestras(manifest)

        word, _ = sound.recvfrom(4096)
        assert word.decode("utf-8") == READ_THE_FILES_AGAIN
        assert Path(manifest.commands.audio_paused_file).read_text(encoding="utf-8") == "1"
        sound.close()

    def test_a_dispatch_loop_still_busy_stops_nothing_late_and_is_logged(
        self, cfg_factory, tmp_path, caplog,
    ):
        manifest_path = write_windows_bridge_manifest(
            load_config(cfg_factory()), tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME)
        manifest = LaunchManifest.read(manifest_path)
        still_busy = MagicMock(**{"is_alive.return_value": True})

        with caplog.at_level(logging.WARNING, logger=session_ending.__name__):
            stop_everything(manifest, TheControls(MagicMock(), still_busy))

        commands = manifest.commands
        assert Path(commands.main_funestra_paused_file).read_text(encoding="utf-8") == "1"
        assert Path(commands.broker_cmd_file).read_text(encoding="utf-8").split() == ["PARK"]
        assert [r.getMessage() for r in caplog.records] == [
            "The dispatch loop was still busy 1.0s after the session ended"]

    def test_nothing_is_killed_until_the_loading_screen_says_it_is_painted(self, cfg_factory, tmp_path):
        events: list[str] = []
        seen_when_killing: list[bool] = []

        ready_file = ready_file_for(tmp_path / "state" / SHUTDOWN_PROGRESS_FILENAME)

        _run_a_session(cfg_factory, tmp_path, SessionRun(
            events=events, while_ending=lambda _pid: seen_when_killing.append(ready_file.exists())))

        assert set(seen_when_killing) == {True}

    def test_the_loading_screen_comes_down_only_once_everything_is_gone(self, cfg_factory, tmp_path):
        events: list[str] = []

        real_advance = PhaseProgress.advance
        real_finish = PhaseProgress.finish

        def spy_advance(self, phase):
            real_advance(self, phase)
            events.append(f"advance:{phase}")

        def spy_finish(self):
            real_finish(self)
            events.append("done")

        with patch.object(PhaseProgress, "advance", spy_advance), \
             patch.object(PhaseProgress, "finish", spy_finish):
            state_dir = _run_a_session(cfg_factory, tmp_path, SessionRun(events=events))

        assert events[-1] == "done"
        assert events.index("advance:funestras") < events.index("kill:300")
        assert events.index("advance:companions") < events.index("kill:500")
        assert not (state_dir / SHUTDOWN_PROGRESS_FILENAME).exists()
        assert not ready_file_for(state_dir / SHUTDOWN_PROGRESS_FILENAME).exists()

    def test_a_part_slow_to_end_does_not_let_the_closing_screen_take_itself_down(
            self, cfg_factory, tmp_path):
        heard: list[bool] = []

        def the_main_funestra_takes_its_time(pid):
            if pid == 200:
                heard.append(heard_from_again_once_stale(
                    tmp_path / "state" / SHUTDOWN_PROGRESS_FILENAME,
                    stale_after_s=closing_screen.STALE_TIMEOUT_S))

        _run_a_session(cfg_factory, tmp_path, SessionRun(while_ending=the_main_funestra_takes_its_time))

        assert heard == [True]

    def test_a_teardown_stuck_anywhere_but_ending_a_part_still_lets_the_closing_screen_go(
            self, cfg_factory, tmp_path):
        kept_covering_every_monitor: list[bool] = []

        def a_hotkey_script_that_will_not_go(_proc, _mailbox):
            kept_covering_every_monitor.append(heard_from_again_once_stale(
                tmp_path / "state" / SHUTDOWN_PROGRESS_FILENAME,
                stale_after_s=closing_screen.STALE_TIMEOUT_S, within_s=2.5))

        with patch("fun_time.windows_bridge_orchestrator.stop_hotkey_script",
                   side_effect=a_hotkey_script_that_will_not_go):
            _run_a_session(cfg_factory, tmp_path)

        assert kept_covering_every_monitor == [False]

    def test_a_crossing_wears_the_transition_screen_and_leaves_it_standing(
        self, cfg_factory, tmp_path,
    ):
        events: list[str] = []

        state_dir = _run_a_session(cfg_factory, tmp_path, SessionRun(events=events, crossing=VR))

        assert events[0] == "loading_screen_up"
        progress = crossing_progress_path(state_dir)
        assert progress.exists(), "the transition screen was never raised"
        assert progress.read_text(encoding="utf-8").strip() != "DONE"
        assert not (state_dir / SHUTDOWN_PROGRESS_FILENAME).exists()

    def test_a_crossing_leaves_the_hotkey_script_listening_for_esc(self, cfg_factory, tmp_path):
        state_dir = _run_a_session(cfg_factory, tmp_path, SessionRun(crossing=VR))

        mailbox = state_dir / "ahk_cmd.txt"
        assert not (mailbox.exists() and mailbox.read_text(encoding="utf-8") == "exit")

    def test_an_ordinary_quit_still_takes_its_own_loading_screen_down(self, cfg_factory, tmp_path):
        events: list[str] = []

        state_dir = _run_a_session(cfg_factory, tmp_path, SessionRun(events=events))

        assert not crossing_progress_path(state_dir).exists()
        assert not (state_dir / SHUTDOWN_PROGRESS_FILENAME).exists()

    def test_a_quit_he_asked_for_says_esc_cancels_closing_fun_time(self, cfg_factory, tmp_path):
        said: list[str] = []

        def read_the_closing_line():
            said.append(parse_progress((tmp_path / "state" / SHUTDOWN_PROGRESS_FILENAME)
                                       .read_text(encoding="utf-8")).hint)

        _run_a_session(cfg_factory, tmp_path, SessionRun(asked_to_end=True, at_loading_screen_up=read_the_closing_line))

        assert said == ["Press Esc to cancel closing Fun Time"]

    def test_esc_on_the_closing_screen_opens_fun_time_again_offering_no_esc(
        self, cfg_factory, tmp_path,
    ):
        def esc():
            (tmp_path / "state" / CANCEL_FILENAME).write_text("cancel\n", encoding="utf-8")

        state_dir = _run_a_session(cfg_factory, tmp_path, SessionRun(asked_to_end=True, at_loading_screen_up=esc))

        taken = take_handoff_request(state_dir)
        assert taken is not None, "Esc let the quit go on"
        assert (taken.target, taken.cancelable) == (DESKTOP, False)

    def test_the_quit_chord_on_the_closing_screen_lets_the_quit_go_on(
        self, cfg_factory, tmp_path,
    ):
        def esc_then_the_quit_chord():
            (tmp_path / "state" / CANCEL_FILENAME).write_text("cancel\nquit\n", encoding="utf-8")

        state_dir = _run_a_session(cfg_factory, tmp_path, SessionRun(asked_to_end=True, at_loading_screen_up=esc_then_the_quit_chord))

        assert pending_handoff(state_dir) is None

    def test_no_closing_screen_in_integration_mode(self, cfg_factory, tmp_path):
        events: list[str] = []

        _run_a_session(cfg_factory, tmp_path, SessionRun(events=events, env=SessionEnvironment(integration=True, show_overlays=False)))

        assert "loading_screen_up" not in events

    @pytest.mark.parametrize("loading_screen", ["loading_screen", "closing_screen", "transition_screen"])
    def test_a_loading_screen_runs_the_sibling_checkouts_the_session_names(
        self, cfg_factory, tmp_path, loading_screen,
    ):
        sibling = tmp_path / "sibling_checkout"
        sibling.mkdir()
        launches: dict[str, dict] = {}

        _run_a_session(cfg_factory, tmp_path, SessionRun(launches=launches, crossing=VR if loading_screen == "transition_screen" else None, overrides={"paths": {"sibling_checkouts": [str(sibling)]}}))

        (launched,) = [kwargs for command, kwargs in launches.items() if loading_screen in command]
        assert launched["env"]["PYTHONPATH"].split(os.pathsep)[0] == str(sibling)

    @pytest.mark.parametrize("loading_screen", ["loading_screen", "closing_screen", "transition_screen"])
    def test_no_loading_screen_opens_a_console_window_of_its_own(self, cfg_factory, tmp_path, loading_screen):
        launches: dict[str, dict] = {}

        _run_a_session(cfg_factory, tmp_path, SessionRun(launches=launches, crossing=VR if loading_screen == "transition_screen" else None))

        (launched,) = [kwargs for command, kwargs in launches.items() if loading_screen in command]
        assert launched["creationflags"] & subprocess.CREATE_NO_WINDOW
        assert "startupinfo" not in launched

    def test_the_way_back_screen_imports_from_those_checkouts_too(self, cfg_factory, tmp_path):
        sibling = tmp_path / "sibling_checkout"
        sibling.mkdir()
        launches: dict[str, dict] = {}

        def esc():
            (tmp_path / "state" / CANCEL_FILENAME).write_text("cancel\n", encoding="utf-8")

        _run_a_session(cfg_factory, tmp_path, SessionRun(asked_to_end=True, at_loading_screen_up=esc, launches=launches, overrides={"paths": {"sibling_checkouts": [str(sibling)]}}))

        (way_back,) = [kwargs for command, kwargs in launches.items()
                       if "transition_screen" in command]
        assert way_back["env"]["PYTHONPATH"].split(os.pathsep)[0] == str(sibling)


@pytest.mark.real_startup_waits
class TestWaitForClosingScreen:
    def test_only_the_flag_landing_ends_the_wait_without_a_warning(self, tmp_path, caplog):
        ready_file = tmp_path / "shutdown_ready.flag"
        ready_file.write_text("", encoding="utf-8")
        proc = MagicMock()
        proc.poll.return_value = None

        with caplog.at_level("WARNING", logger="fun_time.session_ending"):
            session_ending.wait_for_the_closing_screen(ready_file, lambda: proc.poll() is None)

        assert not caplog.records

    def test_stops_waiting_on_a_screen_that_died(self, tmp_path, caplog):
        proc = MagicMock()
        proc.poll.return_value = 1

        with caplog.at_level("WARNING", logger="fun_time.session_ending"):
            session_ending.wait_for_the_closing_screen(
                tmp_path / "shutdown_ready.flag", lambda: proc.poll() is None)

        assert "exited before it was ready" in caplog.text

    def test_gives_up_rather_than_wedge_the_teardown(self, tmp_path, caplog, monkeypatch):
        monkeypatch.setattr(
            session_ending, "CLOSING_SCREEN_READY_CEILING_S", 0.05
        )
        proc = MagicMock()
        proc.poll.return_value = None

        with caplog.at_level("WARNING", logger="fun_time.session_ending"):
            session_ending.wait_for_the_closing_screen(
                tmp_path / "shutdown_ready.flag", lambda: proc.poll() is None)

        assert "anyway" in caplog.text


class _AStarvedClosingScreen:
    pid = 4242

    def __init__(self, progress_file: Path) -> None:
        self._progress_file = progress_file
        self._looks_before_done = 0
        self._looks_after_done = 0
        self.killed = False

    def poll(self) -> int | None:
        if parse_progress(self._progress_file.read_text(encoding="utf-8")).done:
            self._looks_after_done += 1
            return 0 if self._looks_after_done >= 4 else None
        self._looks_before_done += 1
        if self._looks_before_done == 4:
            ready_file_for(self._progress_file).write_text("", encoding="utf-8")
        return None

    def kill(self) -> None:
        self.killed = True


def _a_teardown_under_a_starved_screen(tmp_path, *, now) -> tuple[_AStarvedClosingScreen, bool]:
    state_dir = tmp_path / "state"
    state_dir.mkdir(exist_ok=True)
    screen = _AStarvedClosingScreen(state_dir / SHUTDOWN_PROGRESS_FILENAME)
    with patch("fun_time.windows_bridge_orchestrator.subprocess.Popen", return_value=screen), \
         patch("fun_time.windows_bridge_orchestrator.tie_to_this_process"), \
         windows_bridge_orchestrator.closing_screen_on_the_monitors(
             state_dir, sibling_checkouts="", now=now):
        painted = ready_file_for(state_dir / SHUTDOWN_PROGRESS_FILENAME).exists()
    return screen, painted


@pytest.mark.real_startup_waits
class TestAClosingScreenStarvedOfProcessor:
    def test_is_given_its_time_to_paint_on_the_clock_it_is_handed(self, tmp_path, monkeypatch):
        monkeypatch.setattr(
            session_ending, "CLOSING_SCREEN_READY_CEILING_S", 0.05
        )

        _screen, painted = _a_teardown_under_a_starved_screen(tmp_path, now=lambda: 0.0)

        assert painted

    def test_is_given_its_time_to_go_on_the_clock_it_is_handed(self, tmp_path):
        screen, _painted = _a_teardown_under_a_starved_screen(tmp_path, now=lambda: 0.0)

        assert not screen.killed

    def test_is_killed_once_its_time_to_go_is_up_on_the_clock_it_is_handed(self, tmp_path):
        ten_seconds_a_look = partial(next, count(0.0, 10.0))

        screen, _painted = _a_teardown_under_a_starved_screen(tmp_path, now=ten_seconds_a_look)

        assert screen.killed


def _cancel_a_launch_arriving_from_vr(config_path, tmp_path, *, word, popen=None, before=None):
    cfg = load_config(config_path)
    manifest_path = write_windows_bridge_manifest(
        cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
    )
    state_dir = tmp_path / "state"
    raise_transition_screen(state_dir, DESKTOP)
    (state_dir / CANCEL_FILENAME).write_text(f"{word}\n", encoding="utf-8")
    if before is not None:
        before(state_dir)

    with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence",
               side_effect=StartupCancelled(launched_pids=[300], rfb_hwnd=0)), \
         patch("fun_time.windows_bridge_orchestrator.subprocess.Popen", side_effect=popen), \
         patch("fun_time.windows_bridge_orchestrator.wait_for_window_by_title",
               return_value=0), \
         patch("fun_time.windows_bridge_orchestrator.kill_process_tree"), \
         patch("fun_time.windows_bridge_orchestrator.close_window"):
        _a_session(
            manifest_path=manifest_path, ahk_exe="ahk.exe", hotkey_script="hotkeys.ahk",
            state_dir=state_dir, project_dir=tmp_path,
        )
    return state_dir


class TestAFunestraThatDiedWhileTheRoomCameUp:
    def test_the_half_built_app_is_torn_down_and_the_reason_goes_back_to_the_launch(
        self, cfg_factory, tmp_path,
    ):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME)
        state_dir = tmp_path / "state"
        killed: list[int] = []

        def a_funestra_died(**_kwargs):
            raise FunestraDied(
                LaunchedFunestra("the Main Funestra", 25),
                "OSError: The engine (libmpv) could not be loaded.",
                launched_pids=[300, 400])

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence",
                   side_effect=a_funestra_died), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen",
                   return_value=MagicMock(wait=MagicMock(return_value=0))), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree",
                   side_effect=killed.append), \
             patch("fun_time.windows_bridge_orchestrator.close_window"), \
             alert_shown() as put_up:
            ended = _a_session(
                manifest_path=manifest_path, ahk_exe="ahk.exe",
                hotkey_script="hotkeys.ahk", state_dir=state_dir, project_dir=tmp_path)

        assert ended.exit_code == 1
        assert {300, 400} <= set(killed)
        assert "the Main Funestra" in ended.why
        assert "The engine (libmpv) could not be loaded." in ended.why
        assert not (state_dir / "bridge_pids.ini").exists()
        put_up.assert_not_called()

    def test_the_line_saying_why_is_written_once_the_half_built_app_is_down(
        self, cfg_factory, tmp_path,
    ):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME)
        happened: list[str] = []

        class _NoteTheLine(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:
                if record.getMessage().startswith("Fun Time stopped starting up"):
                    happened.append("said why")

        def the_main_funestra_died(**_kwargs):
            raise FunestraDied(LaunchedFunestra("the Main Funestra", 60), "ImportError: a made-up name",
                             launched_pids=[300, 400])

        noted = _NoteTheLine()
        logging.getLogger(windows_bridge_orchestrator.__name__).addHandler(noted)
        try:
            with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence",
                       side_effect=the_main_funestra_died), \
                 patch("fun_time.windows_bridge_orchestrator.subprocess.Popen",
                       return_value=MagicMock(wait=MagicMock(return_value=0))), \
                 patch("fun_time.windows_bridge_orchestrator.kill_process_tree",
                       side_effect=lambda pid: happened.append(f"ended {pid}")), \
                 patch("fun_time.windows_bridge_orchestrator.close_window"), \
                 alert_shown():
                _a_session(
                    manifest_path=manifest_path, ahk_exe="ahk.exe",
                    hotkey_script="hotkeys.ahk", state_dir=tmp_path / "state",
                    project_dir=tmp_path)
        finally:
            logging.getLogger(windows_bridge_orchestrator.__name__).removeHandler(noted)

        assert happened[-1] == "said why"
        assert {"ended 300", "ended 400"} <= set(happened[:-1])


class TestAPartThatClosedItselfWhileTheRoomWasUp:
    def test_the_words_saying_so_go_back_to_the_launch_unshown(self, cfg_factory, tmp_path):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME)
        hotkeys = MagicMock()
        hotkeys.poll.return_value = None
        hotkeys.wait.return_value = 0

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence",
                   side_effect=lambda **kwargs: _fake_startup_result()), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen", return_value=hotkeys), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree"), \
             patch("fun_time.session_end.the_part_that_closed",
                   return_value="the Portrait Funestra"), \
             alert_shown() as put_up:
            ended = _a_session(
                manifest_path=manifest_path, ahk_exe="ahk.exe", hotkey_script="hotkeys.ahk",
                state_dir=tmp_path / "state", project_dir=tmp_path)

        assert ended == SessionOver(1, why=part_closed_message("the Portrait Funestra"))
        put_up.assert_not_called()


class TestStartupCancellation:
    def test_cancel_mid_startup_kills_launched_children_and_stops_the_hotkeys(self, cfg_factory, tmp_path):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )
        state_dir = tmp_path / "state"

        popen_cmds: list[list] = []
        fake_loading_proc = MagicMock()
        fake_loading_proc.wait.return_value = 0
        fake_ahk_proc = MagicMock()
        fake_ahk_proc.wait.return_value = 0

        def fake_popen(cmd, **kwargs):
            popen_cmds.append(list(cmd))
            if "loading_screen" in str(cmd):
                return fake_loading_proc
            return fake_ahk_proc

        def cancel_sequence(**kwargs):
            raise StartupCancelled(launched_pids=[300, 400, 200], rfb_hwnd=1234)

        killed: list[int] = []
        closed: list[int] = []

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence", side_effect=cancel_sequence), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen", side_effect=fake_popen), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree", side_effect=killed.append), \
             patch("fun_time.windows_bridge_orchestrator.close_window", side_effect=closed.append), \
             patch("fun_time.windows_bridge_orchestrator.DispatchLoopRunner") as mock_runner:
            ended = _a_session(
                manifest_path=manifest_path, ahk_exe="ahk.exe", hotkey_script="hotkeys.ahk",
                state_dir=state_dir, project_dir=tmp_path,
            )

        assert ended == SessionOver(0)
        assert {300, 400, 200} <= set(killed)
        assert 1234 in closed
        assert len([c for c in popen_cmds if "ahk.exe" in str(c)]) == 1
        assert (state_dir / "ahk_cmd.txt").read_text(encoding="utf-8") == "exit"
        fake_ahk_proc.wait.assert_called()
        assert not (state_dir / "bridge_pids.ini").exists()
        mock_runner.assert_not_called()
        fake_loading_proc.wait.assert_called()

    def test_a_cancelled_startups_loading_screen_goes_only_once_its_windows_are_gone(
            self, cfg_factory, tmp_path):
        manifest_path = write_windows_bridge_manifest(
            load_config(cfg_factory()), tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME)
        events: list[str] = []
        real_finish = PhaseProgress.finish

        def finished(self):
            real_finish(self)
            events.append("loading screen down")

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence",
                   side_effect=StartupCancelled(launched_pids=[300, 200], rfb_hwnd=1234)), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen"), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree",
                   side_effect=lambda pid: events.append(f"kill:{pid}")), \
             patch("fun_time.windows_bridge_orchestrator.close_window",
                   side_effect=lambda hwnd: events.append("close_browser")), \
             patch.object(PhaseProgress, "finish", finished):
            _a_session(manifest_path=manifest_path, ahk_exe="ahk.exe",
                       hotkey_script="hotkeys.ahk", state_dir=tmp_path / "state",
                       project_dir=tmp_path)

        assert events == ["kill:300", "kill:200", "close_browser", "loading screen down"]

    def test_a_part_slow_to_end_does_not_let_the_loading_screen_take_itself_down(
            self, cfg_factory, tmp_path):
        manifest_path = write_windows_bridge_manifest(
            load_config(cfg_factory()), tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME)
        state_dir = tmp_path / "state"
        heard: list[bool] = []

        def the_main_funestra_takes_its_time(pid):
            if pid == 200:
                heard.append(heard_from_again_once_stale(
                    state_dir / PROGRESS_FILENAME, stale_after_s=STALE_TIMEOUT_S))

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence",
                   side_effect=StartupCancelled(launched_pids=[300, 200], rfb_hwnd=0)), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen"), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree",
                   side_effect=the_main_funestra_takes_its_time), \
             patch("fun_time.windows_bridge_orchestrator.close_window"):
            _a_session(manifest_path=manifest_path, ahk_exe="ahk.exe",
                       hotkey_script="hotkeys.ahk", state_dir=state_dir, project_dir=tmp_path)

        assert heard == [True]

    def test_esc_on_a_launch_arriving_from_vr_goes_back_into_vr_offering_no_esc(
        self, cfg_factory, tmp_path,
    ):
        state_dir = _cancel_a_launch_arriving_from_vr(cfg_factory(), tmp_path, word="cancel")

        taken = take_handoff_request(state_dir)
        assert taken is not None, "Esc closed the app instead of going back into VR"
        assert taken.target is VR
        assert taken.cancelable is False

    def test_the_monitors_stay_covered_on_the_way_back_into_vr(self, cfg_factory, tmp_path):
        events: list[str] = []
        real_finish = PhaseProgress.finish

        def launched(cmd, **_kwargs):
            if "transition_screen" in str(cmd):
                events.append("way back screen")
            return MagicMock()

        def finished(self):
            real_finish(self)
            events.append("loading screen down")

        with patch.object(PhaseProgress, "finish", finished):
            state_dir = _cancel_a_launch_arriving_from_vr(
                cfg_factory(), tmp_path, word="cancel", popen=launched)

        assert "way back screen" in events, "the monitors were left bare"
        assert events.index("way back screen") < events.index("loading screen down")
        line = parse_progress(crossing_progress_path(state_dir).read_text(encoding="utf-8"))
        assert (line.message, line.hint, line.done) == (CANCELING, "", False)

    def test_that_loading_screen_runs_the_sibling_checkouts_the_session_names(
        self, cfg_factory, tmp_path,
    ):
        sibling = tmp_path / "sibling_checkout"
        sibling.mkdir()
        launches: dict[str, dict] = {}

        def launched(cmd, **kwargs):
            launches[" ".join(map(str, cmd))] = kwargs
            return MagicMock()

        _cancel_a_launch_arriving_from_vr(
            cfg_factory({"paths": {"sibling_checkouts": [str(sibling)]}}), tmp_path,
            word="cancel", popen=launched)

        (way_back,) = [kwargs for command, kwargs in launches.items()
                       if "transition_screen" in command]
        assert way_back["env"]["PYTHONPATH"].split(os.pathsep)[0] == str(sibling)

    def test_the_quit_chord_on_a_launch_arriving_from_vr_lets_the_headset_go(
        self, cfg_factory, tmp_path,
    ):
        state_dir = _cancel_a_launch_arriving_from_vr(
            cfg_factory(), tmp_path, word="quit",
            before=lambda state_dir: hold_the_headset(state_dir, stop_runtime=True))

        assert not headset_hold_asked(state_dir)
        assert pending_handoff(state_dir) is None

    def test_cancel_flag_after_a_finished_sequence_tears_down_the_full_result(self, cfg_factory, tmp_path):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )
        state_dir = tmp_path / "state"

        def sequence_then_flag(**kwargs):
            state_dir.mkdir(parents=True, exist_ok=True)
            cancel_file_for(state_dir / PROGRESS_FILENAME).write_text("", encoding="utf-8")
            return _fake_startup_result()

        fake_loading_proc = MagicMock()
        fake_loading_proc.wait.return_value = 0
        fake_ahk_proc = MagicMock()
        fake_ahk_proc.wait.return_value = 0

        popen_cmds: list[list] = []

        def fake_popen(cmd, **kwargs):
            popen_cmds.append(list(cmd))
            if "loading_screen" in str(cmd):
                return fake_loading_proc
            return fake_ahk_proc

        killed: list[int] = []

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence", side_effect=sequence_then_flag), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen", side_effect=fake_popen), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree", side_effect=killed.append), \
             patch("fun_time.windows_bridge_orchestrator.close_window"), \
             patch("fun_time.windows_bridge_orchestrator.hud_publisher_for",
                   return_value=None) as mock_priming, \
             patch("fun_time.windows_bridge_orchestrator.DispatchLoopRunner") as mock_runner:
            ended = _a_session(
                manifest_path=manifest_path, ahk_exe="ahk.exe", hotkey_script="hotkeys.ahk",
                state_dir=state_dir, project_dir=tmp_path,
            )

        assert ended == SessionOver(0)
        assert {200, 300, 400, 500, 700} <= set(killed)
        assert (state_dir / "ahk_cmd.txt").read_text(encoding="utf-8") == "exit"
        assert not (state_dir / "bridge_pids.ini").exists()
        mock_runner.assert_not_called()
        mock_priming.assert_called_once()

    def test_a_cancel_after_taking_over_an_open_origenerator_hands_it_back(
        self, cfg_factory, tmp_path,
    ):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )
        state_dir = tmp_path / "state"

        def sequence_then_flag(**kwargs):
            state_dir.mkdir(parents=True, exist_ok=True)
            cancel_file_for(state_dir / PROGRESS_FILENAME).write_text("", encoding="utf-8")
            return replace(_fake_startup_result(), origenerator_taken_over=True)

        fake_proc = MagicMock()
        fake_proc.wait.return_value = 0
        killed: list[int] = []

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence",
                   side_effect=sequence_then_flag), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen",
                   return_value=fake_proc), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree",
                   side_effect=killed.append), \
             patch("fun_time.windows_bridge_orchestrator.close_window"), \
             patch("fun_time.windows_bridge_orchestrator.hud_publisher_for",
                   return_value=None), \
             patch("fun_time.windows_bridge_orchestrator.DispatchLoopRunner"):
            _a_session(
                manifest_path=manifest_path, ahk_exe="ahk.exe", hotkey_script="hotkeys.ahk",
                state_dir=state_dir, project_dir=tmp_path,
            )

        assert 800 not in killed
        channel = Path(LaunchManifest.read(manifest_path).commands.origenerator_cmd_file)
        assert channel.read_text(encoding="utf-8").split() == ["RELEASE"]

    def test_a_force_quit_after_taking_over_an_open_origenerator_closes_it(
        self, cfg_factory, tmp_path,
    ):
        manifest_path = write_windows_bridge_manifest(
            load_config(cfg_factory()), tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME)
        state_dir = tmp_path / "state"

        def sequence_then_the_quit_chord(**kwargs):
            state_dir.mkdir(parents=True, exist_ok=True)
            force_quit_marker_path(state_dir).write_text("force quit", encoding="utf-8")
            cancel_file_for(state_dir / PROGRESS_FILENAME).write_text("quit\n", encoding="utf-8")
            return replace(_fake_startup_result(), origenerator_taken_over=True)

        fake_proc = MagicMock()
        fake_proc.wait.return_value = 0
        closed: list[int] = []
        killed: list[int] = []

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence",
                   side_effect=sequence_then_the_quit_chord), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen",
                   return_value=fake_proc), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree"), \
             patch("fun_time.windows_bridge_orchestrator.close_window"), \
             patch("fun_time.windows_bridge_orchestrator._let_origenerator_save_and_close",
                   side_effect=lambda child: closed.append(child.pid)), \
             patch("fun_time.windows_bridge_orchestrator.kill_recorded_child",
                   side_effect=lambda child: killed.append(child.pid)), \
             patch("fun_time.windows_bridge_orchestrator.hud_publisher_for",
                   return_value=None), \
             patch("fun_time.windows_bridge_orchestrator.DispatchLoopRunner"):
            _a_session(
                manifest_path=manifest_path, ahk_exe="ahk.exe", hotkey_script="hotkeys.ahk",
                state_dir=state_dir, project_dir=tmp_path,
            )

        channel = Path(LaunchManifest.read(manifest_path).commands.origenerator_cmd_file)
        assert not channel.exists()
        assert closed == [800]
        assert killed == [800]

    def test_a_session_that_fails_while_opening_takes_down_everything_it_launched(
        self, cfg_factory, tmp_path,
    ):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )
        state_dir = tmp_path / "state"
        fake_ahk_proc = MagicMock()
        fake_ahk_proc.wait.return_value = 0
        killed: list[int] = []

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence",
                   return_value=_fake_startup_result()), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen",
                   return_value=fake_ahk_proc), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree",
                   side_effect=killed.append), \
             patch("fun_time.windows_bridge_orchestrator.close_window"), \
             patch("fun_time.windows_bridge_orchestrator.DispatchLoopRunner",
                   side_effect=TypeError("a caller the last refactor missed")), \
             pytest.raises(TypeError):
            _a_session(
                manifest_path=manifest_path, ahk_exe="ahk.exe", hotkey_script="hotkeys.ahk",
                state_dir=state_dir, project_dir=tmp_path,
                env=SessionEnvironment(integration=True, show_overlays=False),
            )

        assert set(killed) == {200, 300, 400, 500, 700, 800}
        assert (state_dir / "ahk_cmd.txt").read_text(encoding="utf-8") == "exit"

    def test_stale_cancel_flag_is_cleared_before_startup(self, cfg_factory, tmp_path):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )
        state_dir = tmp_path / "state"
        state_dir.mkdir(parents=True, exist_ok=True)
        stale = cancel_file_for(state_dir / PROGRESS_FILENAME)
        stale.write_text("", encoding="utf-8")

        fake_loading_proc = MagicMock()
        fake_loading_proc.wait.return_value = 0
        fake_ahk_proc = MagicMock()
        fake_ahk_proc.wait.return_value = 0

        popen_cmds: list[list] = []

        def fake_popen(cmd, **kwargs):
            popen_cmds.append(list(cmd))
            if "loading_screen" in str(cmd):
                return fake_loading_proc
            return fake_ahk_proc

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence", return_value=_fake_startup_result()), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen", side_effect=fake_popen), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree"), \
             patch("fun_time.windows_bridge_orchestrator.hud_publisher_for",
                   return_value=None), \
             patch("fun_time.windows_bridge_orchestrator.DispatchLoopRunner"):
            ended = _a_session(
                manifest_path=manifest_path, ahk_exe="ahk.exe", hotkey_script="hotkeys.ahk",
                state_dir=state_dir, project_dir=tmp_path,
            )

        assert ended == SessionOver(0)
        assert not stale.exists()
        assert [c for c in popen_cmds if "ahk.exe" in str(c)]

    def test_a_new_session_never_shows_the_last_ones_dashboard(self, cfg_factory, tmp_path):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )
        snapshot = Path(LaunchManifest.read(manifest_path).commands.dashboard_state_file)
        snapshot.parent.mkdir(parents=True, exist_ok=True)
        snapshot.write_text("[session]\nvr=1\n", encoding="utf-8")
        fake_ahk_proc = MagicMock()
        fake_ahk_proc.wait.return_value = 0
        there_when_startup_ran: list[bool] = []

        def sequence(**kwargs):
            there_when_startup_ran.append(snapshot.exists())
            return _fake_startup_result()

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence", side_effect=sequence), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen", return_value=fake_ahk_proc), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree"), \
             patch("fun_time.windows_bridge_orchestrator.DispatchLoopRunner"):
            _a_session(
                manifest_path=manifest_path, ahk_exe="ahk.exe", hotkey_script="hotkeys.ahk",
                state_dir=tmp_path / "state", project_dir=tmp_path,
                env=SessionEnvironment(integration=True, show_overlays=False),
            )

        assert there_when_startup_ran == [False]

    def test_every_file_a_previous_session_leaves_is_cleared_and_its_state_is_kept(
        self, cfg_factory, tmp_path,
    ):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )
        commands = LaunchManifest.read(manifest_path).commands
        state_dir = tmp_path / "state"
        pids_file, ahk_cmd_file = state_dir / "bridge_pids.ini", state_dir / "ahk_cmd.txt"
        dashboard_cmd_file = Path(commands.dashboard_cmd_file)
        leftovers = [
            pids_file, ahk_cmd_file, dashboard_cmd_file,
            dashboard_cmd_file.with_suffix(".processing"), state_dir / PRESS_PORT_FILENAME,
            state_dir / UNLOGGED_MESSAGE_PORT_FILENAME, Path(commands.dashboard_state_file),
        ]
        state = shared_state_path(state_dir)
        for path in [*leftovers, state]:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("left by the last session", encoding="utf-8")

        clear_last_sessions_leftovers(
            state_dir, commands, pids_file=pids_file, ahk_cmd_file=ahk_cmd_file)

        assert [path for path in leftovers if path.exists()] == []
        assert state.exists()

    def test_a_panel_the_last_session_left_up_does_not_open_over_this_one(
        self, cfg_factory, tmp_path,
    ):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )
        commands = LaunchManifest.read(manifest_path).commands
        state_dir = tmp_path / "state"
        state_dir.mkdir(parents=True, exist_ok=True)
        for name in (REFERENCE_OPEN_FILENAME,):
            write_flag(state_dir / name, True)

        clear_last_sessions_leftovers(
            state_dir, commands,
            pids_file=state_dir / "bridge_pids.ini", ahk_cmd_file=state_dir / "ahk_cmd.txt",
        )

        for name in (REFERENCE_OPEN_FILENAME,):
            assert not read_flag(state_dir / name, default=False), name


class TestHotkeyScriptGoesUpFirst:
    def _run(self, cfg_factory, tmp_path, *, on_ahk_launch=None) -> Path:
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )
        state_dir = tmp_path / "state"

        fake_ahk_proc = MagicMock()
        fake_ahk_proc.wait.return_value = 0
        fake_overlay_proc = MagicMock()
        fake_overlay_proc.wait.return_value = 0

        def fake_popen(cmd, **kwargs):
            if "ahk.exe" in str(cmd):
                if on_ahk_launch is not None:
                    on_ahk_launch()
                return fake_ahk_proc
            return fake_overlay_proc

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence",
                   return_value=_fake_startup_result()), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen", side_effect=fake_popen), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree"):
            _a_session(
                manifest_path=manifest_path,
                ahk_exe="ahk.exe",
                hotkey_script="hotkeys.ahk",
                state_dir=state_dir,
                project_dir=tmp_path,
            )
        return state_dir

    def test_the_script_is_up_before_the_sequence_starts_launching_windows(
        self, cfg_factory, tmp_path
    ):
        calls: list[str] = []

        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )

        fake_proc = MagicMock()
        fake_proc.wait.return_value = 0

        def fake_popen(cmd, **kwargs):
            calls.append("ahk" if "ahk.exe" in str(cmd) else "overlay")
            return fake_proc

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence",
                   side_effect=lambda **kwargs: (calls.append("sequence"), _fake_startup_result())[1]), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen", side_effect=fake_popen), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree"):
            _a_session(
                manifest_path=manifest_path,
                ahk_exe="ahk.exe",
                hotkey_script="hotkeys.ahk",
                state_dir=tmp_path / "state",
                project_dir=tmp_path,
            )

        assert calls.index("ahk") < calls.index("sequence")

    def test_a_dead_sessions_pids_file_is_gone_before_the_script_can_read_it(
        self, cfg_factory, tmp_path
    ):
        state_dir = tmp_path / "state"
        state_dir.mkdir(parents=True, exist_ok=True)
        (state_dir / "bridge_pids.ini").write_text("[pids]\nmain_funestra_pid = 999\n", encoding="utf-8")

        seen: list[bool] = []
        self._run(
            cfg_factory, tmp_path,
            on_ahk_launch=lambda: seen.append((state_dir / "bridge_pids.ini").exists()),
        )

        assert seen == [False]
        assert (state_dir / "bridge_pids.ini").is_file()

    def test_a_retired_state_file_name_is_taken_up_before_the_script_can_open_it(
        self, cfg_factory, tmp_path
    ):
        state_dir = tmp_path / "state"
        state_dir.mkdir(parents=True, exist_ok=True)
        retired = state_dir / f"{RETIRED_PREFIX}_status.txt"
        retired.write_text("", encoding="utf-8")
        taken_up = state_dir / f"{PREFIX}_status.txt"

        seen: list[tuple[bool, bool]] = []
        self._run(
            cfg_factory, tmp_path,
            on_ahk_launch=lambda: seen.append((retired.exists(), taken_up.exists())),
        )

        assert seen == [(False, True)]

    def test_the_scripts_launch_line_is_in_the_log_the_script_appends_to(
        self, cfg_factory, tmp_path
    ):
        self._run(cfg_factory, tmp_path)

        manifest = LaunchManifest.read(tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME)
        the_scripts_log = Path(manifest.runtime.windows_bridge_log_file)
        assert "Launching AHK hotkey script: ahk.exe hotkeys.ahk" in the_scripts_log.read_text(
            encoding="utf-8")


class TestPostLoadingWindowState:
    def test_window_state_reasserted_after_loading_closes(self, cfg_factory, tmp_path):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )

        result_with_hwnds = StartupResult(
            main_funestra_pid=200, portrait_pid=300, landscape_pid=400,
            dashboard_pid=500, audio_pid=700,
                rfb_hwnd=55555,
        )

        fake_ahk_proc = MagicMock()
        fake_ahk_proc.wait.return_value = 0
        fake_loading_proc = MagicMock()
        fake_loading_proc.wait.return_value = 0
        fake_loading_proc.pid = 9999

        def fake_popen(cmd, **kwargs):
            if "loading_screen" in str(cmd):
                return fake_loading_proc
            return fake_ahk_proc

        topmost_calls: list[tuple] = []
        DASH_HWND = 5050
        pid_to_hwnd = {200: 2020, 300: 3030, 400: 4040, 500: DASH_HWND}
        title_to_hwnd = {"Fun Time": DASH_HWND}

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence", return_value=result_with_hwnds), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen", side_effect=fake_popen), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree"), \
             patch("fun_time.windows_bridge_orchestrator.find_window_by_pid", side_effect=lambda pid, **_kw: pid_to_hwnd.get(pid, 0)), \
             patch("fun_time.windows_bridge_sequencer.set_always_on_top", side_effect=lambda h, v, **_kw: topmost_calls.append((h, v))), \
             patch("fun_time.windows_bridge_orchestrator.iter_zorder", return_value=[]), \
             patch("fun_time.windows_bridge_orchestrator.wait_for_window_by_title", side_effect=lambda title, **kw: title_to_hwnd.get(title, 0)):
            _a_session(
                manifest_path=manifest_path,
                ahk_exe="ahk.exe",
                hotkey_script="hotkeys.ahk",
                state_dir=tmp_path / "state",
                project_dir=tmp_path,
            )

        promoted = [h for h, v in topmost_calls if v]
        assert {DASH_HWND, 2020, 3030, 4040, 55555} <= set(promoted), (
            f"Wrong promotions: {topmost_calls}"
        )


class TestMainFunestraObstructionLog:
    def test_names_what_covers_a_main_funestra_that_is_flagged_topmost(self, caplog):
        stack = [
            StackedWindow(hwnd=99, title="Claude", topmost=False, rect=(2560, 2500, 1440, 900)),
            StackedWindow(hwnd=2020, title="Main Funestra", topmost=True, rect=(2560, 2500, 1440, 900)),
        ]
        with patch("fun_time.windows_bridge_orchestrator.iter_zorder", return_value=stack), \
             caplog.at_level("WARNING", logger="fun_time.windows_bridge_orchestrator"):
            _log_window_obstruction("Main Funestra", 2020)
        assert "covered at startup" in caplog.text
        assert "Claude" in caplog.text
        assert "topmost=False" in caplog.text

    def test_quiet_when_main_funestra_is_frontmost(self, caplog):
        stack = [StackedWindow(hwnd=2020, title="Main Funestra", topmost=True, rect=(2560, 2500, 1440, 900))]
        with patch("fun_time.windows_bridge_orchestrator.iter_zorder", return_value=stack), \
             caplog.at_level("INFO", logger="fun_time.windows_bridge_orchestrator"):
            _log_window_obstruction("Main Funestra", 2020)
        assert "frontmost over its rect" in caplog.text
        assert not [r for r in caplog.records if r.levelno >= 30]

    def test_warns_when_main_funestra_unresolved(self, caplog):
        with patch("fun_time.windows_bridge_orchestrator.iter_zorder") as it, \
             caplog.at_level("WARNING", logger="fun_time.windows_bridge_orchestrator"):
            _log_window_obstruction("Main Funestra", 0)
        it.assert_not_called()
        assert "unresolved" in caplog.text

    def test_quiet_when_only_the_loading_overlay_covers_main_funestra(self, caplog):
        stack = [
            StackedWindow(hwnd=1010, title="Fun Time is starting", topmost=True,
                          rect=(0, 0, 4000, 3440)),
            StackedWindow(hwnd=2020, title="Main Funestra", topmost=True, rect=(2560, 2500, 1440, 900)),
        ]
        with patch("fun_time.windows_bridge_orchestrator.iter_zorder", return_value=stack), \
             caplog.at_level("INFO", logger="fun_time.windows_bridge_orchestrator"):
            _log_window_obstruction("Main Funestra", 2020, covers_it_by_design=1010)
        assert "frontmost over its rect" in caplog.text
        assert not [r for r in caplog.records if r.levelno >= 30]

    def test_a_third_window_still_warns_past_the_loading_overlay(self, caplog):
        stack = [
            StackedWindow(hwnd=99, title="Claude", topmost=False, rect=(2560, 2500, 1440, 900)),
            StackedWindow(hwnd=1010, title="Fun Time is starting", topmost=True,
                          rect=(0, 0, 4000, 3440)),
            StackedWindow(hwnd=2020, title="Main Funestra", topmost=True, rect=(2560, 2500, 1440, 900)),
        ]
        with patch("fun_time.windows_bridge_orchestrator.iter_zorder", return_value=stack), \
             caplog.at_level("WARNING", logger="fun_time.windows_bridge_orchestrator"):
            _log_window_obstruction("Main Funestra", 2020, covers_it_by_design=1010)
        assert "covered at startup" in caplog.text
        assert "Claude" in caplog.text
        assert "Fun Time is starting" not in caplog.text


class TestVoiceControlIntegration:
    def test_voice_controller_started_when_enabled(self, cfg_factory, tmp_path):
        path = cfg_factory({"voice_control": {"enabled": True, "model_path": "test-model"}})
        cfg = load_config(path)
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )

        fake_ahk_proc = MagicMock()
        fake_ahk_proc.wait.return_value = 0
        fake_loading_proc = MagicMock()
        fake_loading_proc.wait.return_value = 0

        def fake_popen(cmd, **kwargs):
            if "loading_screen" in str(cmd):
                return fake_loading_proc
            return fake_ahk_proc

        mock_vc = MagicMock()

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence", return_value=_fake_startup_result()), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen", side_effect=fake_popen), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree"), \
             patch("fun_time.windows_bridge_orchestrator.why_unavailable", return_value=""), \
             patch("fun_time.windows_bridge_orchestrator.WhisperReader"), \
             patch("fun_time.windows_bridge_orchestrator.VoiceController", return_value=mock_vc):
            _a_session(
                manifest_path=manifest_path,
                ahk_exe="ahk.exe",
                hotkey_script="hotkeys.ahk",
                state_dir=tmp_path / "state",
                project_dir=tmp_path,
            )

        mock_vc.stop.assert_called_once()

    def test_voice_asked_for_that_cannot_run_is_logged_as_an_error(self, cfg_factory, tmp_path, caplog):
        path = cfg_factory({"voice_control": {"enabled": True, "model_path": "test-model"}})
        cfg = load_config(path)
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )

        fake_ahk_proc = MagicMock()
        fake_ahk_proc.wait.return_value = 0
        fake_loading_proc = MagicMock()
        fake_loading_proc.wait.return_value = 0

        def fake_popen(cmd, **kwargs):
            if "loading_screen" in str(cmd):
                return fake_loading_proc
            return fake_ahk_proc

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence", return_value=_fake_startup_result()), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen", side_effect=fake_popen), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree"), \
             patch("fun_time.windows_bridge_orchestrator.why_unavailable", return_value="No module named vosk"), \
             patch("fun_time.windows_bridge_orchestrator.VoiceController") as mock_vc_class, \
             caplog.at_level(logging.DEBUG, logger="fun_time.windows_bridge_orchestrator"):
            _a_session(
                manifest_path=manifest_path,
                ahk_exe="ahk.exe",
                hotkey_script="hotkeys.ahk",
                state_dir=tmp_path / "state",
                project_dir=tmp_path,
            )

        mock_vc_class.assert_not_called()
        assert [r.levelno for r in caplog.records if "import failed" in r.getMessage()] == [
            logging.ERROR]

    def test_voice_controller_skipped_when_disabled(self, cfg_factory, tmp_path):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )

        fake_ahk_proc = MagicMock()
        fake_ahk_proc.wait.return_value = 0
        fake_loading_proc = MagicMock()
        fake_loading_proc.wait.return_value = 0

        def fake_popen(cmd, **kwargs):
            if "loading_screen" in str(cmd):
                return fake_loading_proc
            return fake_ahk_proc

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence", return_value=_fake_startup_result()), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen", side_effect=fake_popen), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree"), \
             patch("fun_time.windows_bridge_orchestrator.why_unavailable", return_value=""), \
             patch("fun_time.windows_bridge_orchestrator.VoiceController") as mock_vc_class:
            _a_session(
                manifest_path=manifest_path,
                ahk_exe="ahk.exe",
                hotkey_script="hotkeys.ahk",
                state_dir=tmp_path / "state",
                project_dir=tmp_path,
            )

        mock_vc_class.assert_not_called()


class TestOpenEventLog:
    def test_truncates_the_previous_session_and_tails_every_fun_time_logger(self, tmp_path):
        state_dir = tmp_path / "state"
        state_dir.mkdir(exist_ok=True)
        event_log_path(state_dir).write_text('{"ts":1,"level":20,"source":"dash","msg":"stale"}\n',
                                             encoding="utf-8")
        package_logger = logging.getLogger("fun_time")
        original_handlers = list(package_logger.handlers)
        original_level = package_logger.level
        try:
            open_event_log(state_dir)

            assert package_logger.level == logging.DEBUG
            [tail] = [h for h in package_logger.handlers if isinstance(h, QueuedEventLog)]

            logging.getLogger("fun_time.some_module").debug("chatter")
            tail.flush()
            records, _offset = read_events(event_log_path(state_dir))
            assert [r.message for r in records] == ["chatter"]
        finally:
            for handler in package_logger.handlers[:]:
                if handler not in original_handlers:
                    package_logger.removeHandler(handler)
                    handler.close()
            package_logger.setLevel(original_level)

    def test_re_opening_replaces_the_handler_rather_than_stacking_one(self, tmp_path):
        package_logger = logging.getLogger("fun_time")
        original_handlers = list(package_logger.handlers)
        original_level = package_logger.level
        try:
            open_event_log(tmp_path / "one")
            open_event_log(tmp_path / "two")

            installed = [h for h in package_logger.handlers if isinstance(h, QueuedEventLog)]
            assert len(installed) == 1
            assert installed[0].writer.path.parent == tmp_path / "two"
        finally:
            for handler in package_logger.handlers[:]:
                if handler not in original_handlers:
                    package_logger.removeHandler(handler)
                    handler.close()
            package_logger.setLevel(original_level)

    def test_the_orchestrator_logger_is_enrolled_even_though_it_does_not_propagate(self, tmp_path):
        orch_logger = logging.getLogger("fun_time.orchestrator")
        package_logger = logging.getLogger("fun_time")
        original = (list(package_logger.handlers), list(orch_logger.handlers),
                    package_logger.level, orch_logger.level, orch_logger.propagate)
        try:
            orch_logger.propagate = False
            orch_logger.setLevel(logging.INFO)
            open_event_log(tmp_path)

            orch_logger.info("bridge exited")
            [tail] = [h for h in orch_logger.handlers if isinstance(h, QueuedEventLog)]
            tail.flush()

            records, _offset = read_events(event_log_path(tmp_path))
            assert [r.message for r in records] == ["bridge exited"]
        finally:
            for handler in {*package_logger.handlers, *orch_logger.handlers} - {*original[0], *original[1]}:
                handler.close()
            package_logger.handlers[:] = original[0]
            orch_logger.handlers[:] = original[1]
            package_logger.setLevel(original[2])
            orch_logger.setLevel(original[3])
            orch_logger.propagate = original[4]


    @pytest.mark.parametrize(("command", "said"), [
        ("portrait_lock", "Locked portrait satellite"),
        ("origenerator_activate", "Origenerator mode"),
        ("genau_activate", "Switched to genau mode"),
        ("main_latest", "Latest: the Main Funestra"),
    ])
    def test_what_a_dispatched_command_says_reaches_the_bridge_log(self, tmp_path, command, said):
        config = make_config(tmp_path)
        before = {name: (list(logging.getLogger(name).handlers), logging.getLogger(name).level)
                  for name in logging.root.manager.loggerDict if name.startswith("fun_time")}
        try:
            log_into_the_hotkey_scripts_log(tmp_path / "bridge.log")
            dispatch_command(command, BridgeState(origenerator_core_ready=True), config)
            assert said in (tmp_path / "bridge.log").read_text(encoding="utf-8")
        finally:
            for name in logging.root.manager.loggerDict:
                if name.startswith("fun_time"):
                    handlers, level = before.get(name, ([], logging.NOTSET))
                    logging.getLogger(name).handlers[:] = handlers
                    logging.getLogger(name).setLevel(level)

    def test_how_the_headset_was_put_to_sleep_reaches_the_bridge_log(self, tmp_path):
        runtime_logger = logging.getLogger("fun_time_vr")
        original = (list(runtime_logger.handlers), runtime_logger.level)
        try:
            log_into_the_hotkey_scripts_log(tmp_path / "bridge.log")
            logging.getLogger("fun_time_vr.vr_runtime").info("Quitting VR runtime service: Example")
            assert "Quitting VR runtime service: Example" in (
                tmp_path / "bridge.log").read_text(encoding="utf-8")
        finally:
            runtime_logger.handlers[:] = original[0]
            runtime_logger.setLevel(original[1])

    def test_what_the_familys_listener_says_is_this_sessions_record_too(self, tmp_path):
        listener_logger = logging.getLogger("voice_core")
        package_logger = logging.getLogger("fun_time")
        original = (list(package_logger.handlers), list(listener_logger.handlers),
                    package_logger.level, listener_logger.level)
        try:
            listener_logger.setLevel(logging.NOTSET)
            open_event_log(tmp_path)
            logging.getLogger("voice_core.listener").info("Voice command: 'next'")
            log_into_the_hotkey_scripts_log(tmp_path / "bridge.log")
            logging.getLogger("voice_core.listener").info("Voice command: 'skip'")
            [tail] = [h for h in listener_logger.handlers if isinstance(h, QueuedEventLog)]
            tail.flush()

            records, _offset = read_events(event_log_path(tmp_path))
            assert [r.message for r in records] == ["Voice command: 'next'", "Voice command: 'skip'"]
            assert "Voice command: 'skip'" in (tmp_path / "bridge.log").read_text(encoding="utf-8")
        finally:
            for handler in {*package_logger.handlers, *listener_logger.handlers} - {*original[0], *original[1]}:
                if isinstance(handler, QueuedEventLog):
                    handler.close()
            package_logger.handlers[:] = original[0]
            listener_logger.handlers[:] = original[1]
            package_logger.setLevel(original[2])
            listener_logger.setLevel(original[3])


    def test_an_error_logged_with_its_exception_keeps_its_traceback_in_the_bridge_log(
            self, tmp_path):
        failing = logging.getLogger("tests.bridge_log_traceback")
        failing.propagate = False
        handler = _AppendOnWriteHandler(tmp_path / "bridge.log")
        failing.addHandler(handler)
        try:
            try:
                raise ValueError("a stand-in failure")
            except ValueError:
                failing.exception("Dispatch loop error")
        finally:
            failing.removeHandler(handler)

        text = (tmp_path / "bridge.log").read_text(encoding="utf-8")
        assert "Dispatch loop error" in text
        assert "ValueError: a stand-in failure" in text

    def test_a_line_that_cannot_be_written_never_takes_the_app_down(self, tmp_path):
        speaking = logging.getLogger("tests.bridge_log_unwritable")
        speaking.propagate = False
        handler = _AppendOnWriteHandler(tmp_path / "bridge.log")
        speaking.addHandler(handler)
        try:
            with patch("fun_time.windows_bridge_orchestrator.append_line",
                       side_effect=OSError("a stand-in full disk")):
                speaking.error("Dispatch loop error")
        finally:
            speaking.removeHandler(handler)

        assert not (tmp_path / "bridge.log").exists()


class TestStoppingTheHotkeyScript:
    def test_a_script_that_ignores_the_exit_is_killed(self, tmp_path):
        script = MagicMock()
        script.wait.side_effect = subprocess.TimeoutExpired("ahk.exe", 3.0)

        stop_hotkey_script(script, tmp_path / "ahk_cmd.txt")

        assert (tmp_path / "ahk_cmd.txt").read_text(encoding="utf-8") == "exit"
        script.kill.assert_called_once_with()


class TestOrigeneratorGracefulClose:
    def test_teardown_closes_the_window_before_the_kill_sweep(self):
        closed: list[int] = []
        with patch(
            "fun_time.windows_bridge_orchestrator.process_started",
            side_effect=[8000, None],
        ), patch(
            "fun_time.windows_bridge_orchestrator.find_origenerators_window",
            return_value=4242,
        ), patch("fun_time.windows_bridge_orchestrator.close_window",
                 side_effect=closed.append):
            child = ChildProcess(pid=800, created_at=8000)
            _let_origenerator_save_and_close(child)
        assert closed == [4242]

    def test_no_window_means_nothing_to_close(self):
        with patch(
            "fun_time.windows_bridge_orchestrator.find_origenerators_window",
            return_value=0,
        ), patch("fun_time.windows_bridge_orchestrator.close_window") as close:
            _let_origenerator_save_and_close(ChildProcess(pid=800, created_at=8000))
        close.assert_not_called()

    def test_a_session_without_origenerator_skips_the_close(self):
        with patch("fun_time.windows_bridge_orchestrator.close_window") as close:
            _let_origenerator_save_and_close(ChildProcess(pid=0, created_at=0))
            _let_origenerator_save_and_close(None)
        close.assert_not_called()


class TestTheFinishingPassFitsUnderTheLoadingScreen:
    def test_it_cannot_outlast_the_covers_staleness_guard(self):
        budget = (
            4 * POST_LOADING_RESOLVE_TIMEOUT_S
            + SETTLE_PASSES * SETTLE_WAIT_S
        )
        assert budget < STALE_TIMEOUT_S


class TestTheFunestrasStartWhenTheLoadingScreenIsGone:
    def _run(self, cfg_factory, tmp_path):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )
        events: list[str] = []

        fake_ahk_proc = MagicMock()
        fake_ahk_proc.wait.return_value = 0
        fake_loading_proc = MagicMock()
        fake_loading_proc.wait.side_effect = lambda **_kw: events.append("loading screen gone")

        def fake_popen(cmd, **kwargs):
            return fake_loading_proc if "loading_screen" in str(cmd) else fake_ahk_proc

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence",
                   return_value=_fake_startup_result()), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen",
                   side_effect=fake_popen), \
             patch("fun_time.windows_bridge_orchestrator._fix_post_loading_windows",
                   return_value={}), \
             patch("fun_time.windows_bridge_orchestrator.release_the_funestras",
                   side_effect=lambda *_a: events.append("Funestras released")), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree"):
            _a_session(
                manifest_path=manifest_path,
                ahk_exe="ahk.exe",
                hotkey_script="hotkeys.ahk",
                state_dir=tmp_path / "state",
                project_dir=tmp_path,
            )
        return events

    def test_no_video_starts_playing_unseen_under_the_loading_screen(self, cfg_factory, tmp_path):
        events = self._run(cfg_factory, tmp_path)

        assert "Funestras released" in events, "the Funestras were never started"
        assert events.index("loading screen gone") < events.index("Funestras released"), (
            "the Funestras were started while the loading screen was still up"
        )


class TestALoadingScreenSlowerThanTheLaunchsWait:
    SCREEN_PID = 4100
    SCREEN_HWND = 4101

    def test_the_app_is_banded_under_the_screen_once_it_is_up(self, cfg_factory, tmp_path):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )
        banded_under: list[int] = []
        fake_ahk_proc = MagicMock()
        fake_ahk_proc.wait.return_value = 0
        screen = MagicMock(pid=self.SCREEN_PID)

        def fake_popen(cmd, **kwargs):
            return screen if "loading_screen" in str(cmd) else fake_ahk_proc

        def up_by_the_finishing_pass(pid, title, **_kwargs):
            return self.SCREEN_HWND if (pid, title) == (
                self.SCREEN_PID, LOADING_SCREEN_TITLE) else 0

        def the_finishing_pass(_result, *, overlay_hwnd=0, **_kwargs):
            banded_under.append(overlay_hwnd)
            return {}

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence",
                   return_value=_fake_startup_result()), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen",
                   side_effect=fake_popen), \
             patch("fun_time.raising_the_loading_screen.wait_for_window", return_value=0), \
             patch("fun_time.raising_the_loading_screen.find_window_for_process",
                   side_effect=up_by_the_finishing_pass), \
             patch("fun_time.windows_bridge_orchestrator._fix_post_loading_windows",
                   side_effect=the_finishing_pass), \
             patch("fun_time.windows_bridge_orchestrator.release_the_funestras"), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree"):
            _a_session(
                manifest_path=manifest_path,
                ahk_exe="ahk.exe",
                hotkey_script="hotkeys.ahk",
                state_dir=tmp_path / "state",
                project_dir=tmp_path,
            )

        assert banded_under == [self.SCREEN_HWND]


class TestTheRoomOpensOnceVoiceCommandsListen:
    def _run(self, cfg_factory, tmp_path):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )
        state_dir = tmp_path / "state"
        events: list[str] = []

        fake_ahk_proc = MagicMock()
        fake_ahk_proc.wait.return_value = 0
        fake_loading_proc = MagicMock()
        fake_loading_proc.wait.side_effect = lambda **_kw: events.append("loading screen gone")

        def fake_popen(cmd, **kwargs):
            return fake_loading_proc if "loading_screen" in str(cmd) else fake_ahk_proc

        def the_voice_starts(*_args, **_kwargs):
            events.append("voice started")
            controller = MagicMock()

            def waited(_timeout):
                loading_screen_says = parse_progress(
                    (state_dir / PROGRESS_FILENAME).read_text(encoding="utf-8")).message
                events.append(f"waited for voice under {loading_screen_says!r}")
                return True

            controller.done_starting.wait.side_effect = waited
            return controller, MagicMock()

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence",
                   return_value=_fake_startup_result()), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen",
                   side_effect=fake_popen), \
             patch("fun_time.windows_bridge_orchestrator._fix_post_loading_windows",
                   return_value={}), \
             patch("fun_time.windows_bridge_orchestrator.release_the_funestras"), \
             patch("fun_time.windows_bridge_orchestrator.start_voice_control",
                   side_effect=the_voice_starts), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree"):
            _a_session(
                manifest_path=manifest_path,
                ahk_exe="ahk.exe",
                hotkey_script="hotkeys.ahk",
                state_dir=state_dir,
                project_dir=tmp_path,
            )
        return events

    def test_the_loading_screen_comes_down_once_voice_commands_listen_and_says_so_meanwhile(
            self, cfg_factory, tmp_path):
        events = self._run(cfg_factory, tmp_path)

        assert events == [
            "voice started",
            f"waited for voice under {STARTING_VOICE_COMMANDS.message!r}",
            "loading screen gone",
        ]

    def test_the_loading_screen_stays_up_however_long_voice_commands_take_to_listen(self, tmp_path):
        progress_file = tmp_path / PROGRESS_FILENAME
        controller = MagicMock()
        heard = []
        controller.done_starting.wait.side_effect = lambda _timeout: heard.append(
            heard_from_again_once_stale(progress_file, stale_after_s=STALE_TIMEOUT_S)) or True

        wait_for_voice_under_the_loading_screen(controller, progress=PhaseProgress(progress_file))

        assert heard == [True]

    def test_voice_commands_that_never_listen_hold_the_loading_screen_only_until_the_budget(
            self, caplog):
        controller = MagicMock()
        controller.done_starting.wait.return_value = False

        with caplog.at_level(logging.WARNING, logger="fun_time.windows_bridge_orchestrator"):
            wait_for_voice_under_the_loading_screen(controller, progress=NullProgress())

        controller.done_starting.wait.assert_called_once_with(VOICE_START_BUDGET_S)
        assert "Voice commands were not listening after 30s" in caplog.text

    def test_a_session_without_voice_commands_never_says_it_is_starting_them(self):
        progress = MagicMock()

        wait_for_voice_under_the_loading_screen(None, progress=progress)

        progress.announce.assert_not_called()


class TestTheSatellitesAreWaitedForOnceOrigeneratorHasThem:
    def _finish(self, tmp_path, *, drawing: bool) -> list:
        events: list = []
        runner = SimpleNamespace(
            opening=SimpleNamespace(activates=True),
            activate_origenerator=lambda *, wait_for_the_app: events.append(
                "Origenerator took the Satellites"),
            answering=SimpleNamespace(
                state=SimpleNamespace(rfb_mode=RfbMode.RFB),
                config=SimpleNamespace(origenerator=SimpleNamespace(
                    status_file=tmp_path / "origenerator_status.txt"))),
            window_work=SimpleNamespace(windows=SimpleNamespace(
                pids=SimpleNamespace(origenerator=0))),
            satellites_status_files=lambda: [
                tmp_path / "portrait_status.txt", tmp_path / "landscape_status.txt"],
        )

        def wait(status_files, _timeout_s):
            events.append(("waited for", sorted(Path(file).name for file in status_files)))
            return drawing

        with patch.object(windows_bridge_orchestrator, "wait_for_the_satellites_drawing",
                          side_effect=wait, create=True):
            windows_bridge_orchestrator.finish_under_the_loading_screen(
                runner, None, progress=NullProgress())
        return events

    def test_the_loading_screen_stays_up_until_the_satellites_origenerator_took_are_drawing(
            self, tmp_path):
        assert self._finish(tmp_path, drawing=True) == [
            "Origenerator took the Satellites",
            ("waited for", ["landscape_status.txt", "portrait_status.txt"]),
        ], "a Satellite has nothing to draw until Origenerator hands it a list"

    @pytest.mark.real_startup_waits
    def test_a_satellite_that_never_draws_is_said_in_the_log_and_fun_time_opens_anyway(
            self, tmp_path, caplog):
        with caplog.at_level(logging.WARNING, logger="fun_time.windows_bridge_orchestrator"):
            self._finish(tmp_path, drawing=False)

        assert "A Satellite drew nothing within 25s of Origenerator taking it" in caplog.text


class TestARoomLeftInOrigeneratorMode:
    def _run(self, cfg_factory, tmp_path, *, the_app_answers: bool) -> list[str]:
        return self._session(cfg_factory, tmp_path, the_app_answers=the_app_answers)[0]

    def _session(self, cfg_factory, tmp_path, *,
                 the_app_answers: bool) -> tuple[list[str], SessionOver]:
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )
        manifest = LaunchManifest.read(manifest_path)
        state_dir = tmp_path / "state"
        write_shared_state(shared_state_path(state_dir), BridgeState(rfb_mode=RfbMode.ORIGENERATOR))
        if not the_app_answers:
            Path(manifest.commands.origenerator_status_file).unlink()

        events: list[str] = []
        fake_ahk_proc = MagicMock()
        fake_ahk_proc.wait.return_value = 0
        fake_loading_proc = MagicMock()
        fake_loading_proc.wait.side_effect = lambda **_kw: events.append("loading screen gone")

        def fake_popen(cmd, **kwargs):
            return fake_loading_proc if "loading_screen" in str(cmd) else fake_ahk_proc

        def the_post_loading_pass(_result, *, rfb_mode=RfbMode.RFB, **_kwargs):
            events.append(f"post-loading pass with {rfb_mode} in the browser's place")
            return {"rfb": RFB_HWND}

        def a_band(hwnd, on, **_kwargs):
            if hwnd == RFB_HWND:
                events.append("rfb in the band" if on else "rfb out of the band")

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence",
                   return_value=_fake_startup_result()), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen",
                   side_effect=fake_popen), \
             patch("fun_time.windows_bridge_orchestrator._fix_post_loading_windows",
                   side_effect=the_post_loading_pass), \
             patch("fun_time.windows_bridge_sequencer.set_always_on_top", side_effect=a_band), \
             patch("fun_time.windows_bridge_orchestrator.release_the_funestras"), \
             patch("fun_time.runtime_flow.append_command",
                   side_effect=an_app_that_opens_each_slideshow_asked_of_it(
                       build_bridge_config_from_manifest(manifest), events)), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree",
                   side_effect=lambda pid: events.append(f"killed {pid}")):
            over = _a_session(
                manifest_path=manifest_path,
                ahk_exe="ahk.exe",
                hotkey_script="hotkeys.ahk",
                state_dir=state_dir,
                project_dir=tmp_path,
            )
        return events, over

    def test_the_app_is_shown_with_the_browser_under_origenerator(self, cfg_factory, tmp_path):
        events = self._run(cfg_factory, tmp_path, the_app_answers=True)

        assert "post-loading pass with origenerator in the browser's place" in events
        assert "rfb out of the band" in events
        assert "rfb in the band" not in events

    def test_the_bands_are_set_again_once_the_loading_screen_has_gone(self, cfg_factory, tmp_path):
        events = self._run(cfg_factory, tmp_path, the_app_answers=True)

        assert events.index("loading screen gone") < events.index("rfb out of the band")

    def test_the_slideshows_are_asked_for_before_the_loading_screen_comes_down(self, cfg_factory, tmp_path):
        events = self._run(cfg_factory, tmp_path, the_app_answers=True)

        assert "portrait_open_slideshow" in events, "the Satellites were never handed to Origenerator"
        assert events.index("portrait_open_slideshow") < events.index("loading screen gone"), (
            "the mode was taken up after Fun Time was already his"
        )

    def test_the_wait_is_named_on_the_loading_screen_before_the_line_that_fills_the_bar(self):
        source = inspect.getsource(windows_bridge_orchestrator._reveal_the_app)

        assert source.index("before_the_loading_screen_goes()") < source.index('advance("finalizing")')
        assert (source.index('advance("finalizing")')
                < source.index("_fix_post_loading_windows")), (
            "the dashboard shows itself on the full bar, and the pass waits for its window"
        )

    def test_an_app_that_never_answers_stops_fun_time_starting_up_and_says_why(
            self, cfg_factory, tmp_path):
        with patch.object(windows_bridge_orchestrator, "ORIGENERATOR_BOOT_BUDGET_S", 0.05), \
             patch.object(windows_bridge_orchestrator, "ORIGENERATOR_BOOT_POLL_S", 0.01):
            events, over = self._session(cfg_factory, tmp_path, the_app_answers=False)

        assert over == SessionOver(1, why=ORIGENERATOR_NEVER_CAME_UP)
        assert "portrait_open_slideshow" not in events, (
            "the slideshows were asked for with no app to show them")
        assert {"killed 200", "killed 300", "killed 400", "killed 800"} <= set(events), (
            "what the session had launched was left running")

    def test_an_app_that_closed_itself_ends_the_start_without_waiting_out_the_budget(
            self, cfg_factory, tmp_path):
        with sleeps_in(windows_bridge_orchestrator) as slept, \
             patch.object(windows_bridge_orchestrator, "is_process_alive",
                          side_effect=lambda pid: pid != _fake_startup_result().origenerator_pid):
            _events, over = self._session(cfg_factory, tmp_path, the_app_answers=False)

        assert over == SessionOver(1, why=ORIGENERATOR_NEVER_CAME_UP)
        assert slept.call_count == 0, (
            "Fun Time went on waiting for an Origenerator whose process had already gone")

    def test_an_app_that_says_its_start_failed_ends_the_start_with_its_words(self, tmp_path):
        status = tmp_path / "origenerator_status.txt"
        status.write_text("ready=1\ncore_ready=1\nstart_failed=TypeError: example\n",
                          encoding="utf-8")
        runner = SimpleNamespace(
            opening=SimpleNamespace(activates=True),
            answering=SimpleNamespace(state=BridgeState(), config=SimpleNamespace(
                origenerator=SimpleNamespace(status_file=status))),
            window_work=SimpleNamespace(windows=SimpleNamespace(pids=SimpleNamespace(
                origenerator=0))),
            activate_origenerator=lambda *, wait_for_the_app: wait_for_the_app(lambda: False))

        with sleeps_in(windows_bridge_orchestrator) as slept, \
             pytest.raises(OrigeneratorNeverCameUp) as never:
            windows_bridge_orchestrator.activate_origenerator_under_the_loading_screen(
                runner, progress=MagicMock())

        assert never.value.said == "TypeError: example"
        assert slept.call_count == 0, "Fun Time waited on an app that had said it failed"

    def test_the_wait_writes_the_loading_screen_progress_more_often_than_its_staleness_guard(self):
        assert windows_bridge_orchestrator.ORIGENERATOR_BOOT_POLL_S < STALE_TIMEOUT_S


class TestTheSessionEndsOnItsMarker:
    def test_a_marked_end_is_torn_down_and_only_then_is_the_script_stopped(
        self, cfg_factory, tmp_path,
    ):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME
        )
        state_dir = tmp_path / "state"
        ahk_cmd_file = state_dir / "ahk_cmd.txt"
        events: list[str] = []

        def told_to_exit() -> bool:
            return ahk_cmd_file.exists() and ahk_cmd_file.read_text(encoding="utf-8") == "exit"

        class Hotkeys:
            waited_on_while_running = False

            def poll(self):
                return 0 if told_to_exit() else None

            def wait(self, timeout=None):
                if not told_to_exit():
                    Hotkeys.waited_on_while_running = True
                return 0

        def the_user_quits(*_args, **_kwargs):
            (state_dir / SESSION_END_MARKER).write_text("the quit chord", encoding="utf-8")
            return None, None

        with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence",
                   return_value=_fake_startup_result()), \
             patch("fun_time.windows_bridge_orchestrator.subprocess.Popen",
                   return_value=Hotkeys()), \
             patch("fun_time.windows_bridge_orchestrator.start_voice_control",
                   side_effect=the_user_quits), \
             patch("fun_time.windows_bridge_orchestrator.DispatchLoopRunner"), \
             patch("fun_time.windows_bridge_orchestrator.process_started",
                   side_effect=lambda pid: pid * 10), \
             patch("fun_time.windows_bridge_orchestrator.close_window"), \
             patch("fun_time.windows_bridge_orchestrator.kill_process_tree",
                   side_effect=lambda pid: events.append(f"kill:{pid}")):
            _a_session(
                manifest_path=manifest_path, ahk_exe="ahk.exe", hotkey_script="hotkeys.ahk",
                state_dir=state_dir, project_dir=tmp_path,
                env=SessionEnvironment(integration=True, show_overlays=False),
            )

        assert not Hotkeys.waited_on_while_running, "the orchestrator waited for the script to exit"
        assert "kill:300" in events
        assert told_to_exit()


class _RunsAtOnce:
    def __init__(self, *, target, **_kwargs) -> None:
        self._target = target

    def start(self) -> None:
        self._target()


@dataclass(frozen=True)
class Hosting:
    vocabulary: HostedVocabulary = NO_HOSTED_VOCABULARY
    when_said: WhenSaid = NOT_TOLD_WHEN


class TestStartingVoice:
    @staticmethod
    def _prepared(config_path, tmp_path, *, controller=None, verifying_listener=None,
                  hosting=None):
        hosting = hosting or Hosting()
        with patch.object(windows_bridge_orchestrator, "why_unavailable", return_value=""), \
             patch.object(windows_bridge_orchestrator, "WhisperReader",
                          return_value=verifying_listener or MagicMock()), \
             patch.object(windows_bridge_orchestrator, "VoiceController",
                          controller or MagicMock()), \
             patch.object(windows_bridge_orchestrator.threading, "Thread", _RunsAtOnce):
            return windows_bridge_orchestrator.prepare_voice_control(
                str(config_path), dashboard_cmd_file=tmp_path / "dashboard_cmd.txt",
                hosted_cmd_file=tmp_path / "origenerator_cmd.txt",
                hosted_when_said=hosting.when_said,
                ask_the_hosted_app=lambda: hosting.vocabulary, state_dir=tmp_path)

    @classmethod
    def _started(cls, config_path, tmp_path, *, mic_muted=False, runner=None, **preparing):
        runner = runner or MagicMock()
        runner.answering.state = BridgeState(mic_muted=mic_muted)
        prepared = cls._prepared(config_path, tmp_path, **preparing)
        return windows_bridge_orchestrator.start_voice_control(prepared, dispatch_runner=runner)

    def test_voice_starts_listening_as_it_is_prepared_and_acts_on_nothing_until_handed_the_app(
            self, cfg_factory, tmp_path):
        config_path = cfg_factory({"voice_control": {"enabled": True}})
        controller = MagicMock()

        self._prepared(config_path, tmp_path, controller=controller)

        controller.return_value.run.assert_called_once_with()
        controller.return_value.mute.assert_called_once_with()
        controller.return_value.unmute.assert_not_called()

    def test_an_app_left_with_the_mic_on_hears_commands_once_voice_is_handed_the_app(
            self, cfg_factory, tmp_path):
        config_path = cfg_factory({"voice_control": {"enabled": True}})
        controller = MagicMock()

        self._started(config_path, tmp_path, controller=controller, mic_muted=False)

        controller.return_value.unmute.assert_called_once_with()

    def test_the_session_hears_what_the_hosted_app_says_it_answers_and_tells_it_there(
        self, cfg_factory, tmp_path,
    ):
        config_path = cfg_factory({"voice_control": {"enabled": True}})
        controller, runner = MagicMock(), MagicMock()
        hosted = HostedVocabulary(frozenset({"fix alpha"}), frozenset({"request"}), "")

        self._started(config_path, tmp_path, controller=controller,
                      hosting=Hosting(hosted), runner=runner)

        assert controller.call_args.kwargs["hosted"].vocabulary == hosted
        assert controller.call_args.kwargs["hosted"].cmd_file == tmp_path / "origenerator_cmd.txt"

    def test_the_action_names_the_hosted_app_answers_with_are_kept_for_the_reference(
            self, cfg_factory, tmp_path):
        config_path = cfg_factory({"voice_control": {"enabled": True}})
        told = HostedVocabulary(actions_heard_as=(("alpha", ("alpha", "al fa")),))

        self._prepared(config_path, tmp_path, hosting=Hosting(vocabulary=told))

        assert published_actions_heard_as(tmp_path) == {"alpha": ("alpha", "al fa")}

    def test_the_voice_ends_a_line_said_to_the_hosted_app_the_way_the_app_publishes(
        self, cfg_factory, tmp_path,
    ):
        config_path = cfg_factory({"voice_control": {"enabled": True}})
        controller = MagicMock()

        self._prepared(config_path, tmp_path, controller=controller,
                       hosting=Hosting(when_said=WhenSaid(" @{said_at_epoch_seconds}")))

        assert controller.call_args.kwargs["hosted"].when_said == WhenSaid(" @{said_at_epoch_seconds}")

    def test_the_app_hears_as_a_lock_the_words_the_hosted_app_takes_as_its_lock(
        self, cfg_factory, tmp_path,
    ):
        config_path = cfg_factory({"voice_control": {"enabled": True}})
        controller, runner = MagicMock(), MagicMock()
        controller.return_value.hosted = HostedVocabulary(lock_phrases=frozenset({"hold"}))

        self._started(config_path, tmp_path, controller=controller, runner=runner)

        runner.answering.hear_as_a_lock.assert_called_once_with(frozenset({"hold"}))

    def test_a_microphone_that_will_not_open_leaves_a_session_without_voice(
        self, cfg_factory, tmp_path,
    ):
        config_path = cfg_factory({"voice_control": {"enabled": True}})

        voice = self._started(config_path, tmp_path,
                              controller=MagicMock(side_effect=OSError("no microphone")))

        assert voice == (None, None)

    def test_the_configs_word_on_confirming_commands_reaches_the_controller(
        self, cfg_factory, tmp_path,
    ):
        config_path = cfg_factory({"voice_control": {"enabled": True, "confirm_commands": False}})
        controller = MagicMock()

        self._started(config_path, tmp_path, controller=controller)

        assert controller.call_args.kwargs["settings"].confirm_commands is False

    def test_the_session_listens_with_the_verifying_listener_it_started_loading(
        self, cfg_factory, tmp_path,
    ):
        config_path = cfg_factory({"voice_control": {"enabled": True}})
        controller, verifying_listener = MagicMock(), MagicMock()

        self._started(config_path, tmp_path, controller=controller,
                      verifying_listener=verifying_listener)

        assert controller.call_args.kwargs["verifying_listener"] is verifying_listener

    def test_a_session_that_listens_starts_loading_its_verifying_listener_when_voice_is_prepared(
        self, cfg_factory, tmp_path,
    ):
        config_path = cfg_factory({"voice_control": {"enabled": True}})
        verifying_listener = MagicMock()

        self._prepared(config_path, tmp_path, verifying_listener=verifying_listener)

        verifying_listener.load_ahead.assert_called_once_with()

    @pytest.mark.parametrize(("enabled", "unavailable"), [(False, ""), (True, "No module named vosk")])
    def test_a_session_that_will_not_listen_loads_no_verifying_listener(
        self, cfg_factory, tmp_path, enabled, unavailable,
    ):
        config_path = cfg_factory({"voice_control": {"enabled": enabled}})

        with patch.object(windows_bridge_orchestrator, "why_unavailable", return_value=unavailable), \
             patch.object(windows_bridge_orchestrator, "WhisperReader") as verifying_listener:
            prepared = windows_bridge_orchestrator.prepare_voice_control(
                str(config_path), dashboard_cmd_file=tmp_path / "dashboard_cmd.txt",
                hosted_cmd_file=None, state_dir=tmp_path)

        assert prepared is None
        verifying_listener.assert_not_called()

    def test_a_session_with_voice_off_never_pays_to_import_the_speech_libraries(
            self, cfg_factory, tmp_path):
        config_path = cfg_factory({"voice_control": {"enabled": False}})

        with patch.object(windows_bridge_orchestrator, "why_unavailable") as asked:
            windows_bridge_orchestrator.prepare_voice_control(
                str(config_path), dashboard_cmd_file=tmp_path / "dashboard_cmd.txt",
                hosted_cmd_file=None, state_dir=tmp_path)

        asked.assert_not_called()

    def test_a_session_prepares_voice_while_the_app_comes_up_and_listens_with_it(
        self, cfg_factory, tmp_path,
    ):
        cfg = load_config(cfg_factory())
        manifest_path = write_windows_bridge_manifest(
            cfg, tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME)
        state_dir = tmp_path / "state"
        ahk_cmd_file = state_dir / "ahk_cmd.txt"
        prepared = object()
        order: list[object] = []
        the_app_came_up = threading.Event()

        def voice_is_prepared(_config_path, **_asking):
            order.append("voice prepared" if the_app_came_up.wait()
                         else "the app waited on voice")
            return prepared

        class Hotkeys:
            def poll(self):
                return 0 if ahk_cmd_file.exists() and ahk_cmd_file.read_text(
                    encoding="utf-8") == "exit" else None

            def wait(self, timeout=None):
                return 0

        def the_app_comes_up(**_kwargs):
            order.append("Fun Time comes up")
            the_app_came_up.set()
            return _fake_startup_result()

        def voice_starts(voice, **_kwargs):
            order.append(voice)
            (state_dir / SESSION_END_MARKER).write_text("the quit chord", encoding="utf-8")
            return None, None

        with patch.object(windows_bridge_orchestrator, "prepare_voice_control",
                          side_effect=voice_is_prepared), \
             patch.object(windows_bridge_orchestrator, "run_startup_sequence",
                          side_effect=the_app_comes_up), \
             patch.object(windows_bridge_orchestrator.subprocess, "Popen", return_value=Hotkeys()), \
             patch.object(windows_bridge_orchestrator, "start_voice_control",
                          side_effect=voice_starts), \
             patch.object(windows_bridge_orchestrator, "DispatchLoopRunner"), \
             patch.object(windows_bridge_orchestrator, "process_started",
                          side_effect=lambda pid: pid * 10), \
             patch.object(windows_bridge_orchestrator, "close_window"), \
             patch.object(windows_bridge_orchestrator, "kill_process_tree"):
            _a_session(
                manifest_path=manifest_path, ahk_exe="ahk.exe", hotkey_script="hotkeys.ahk",
                state_dir=state_dir, project_dir=tmp_path,
                env=SessionEnvironment(integration=True, show_overlays=False),
            )

        assert order == ["Fun Time comes up", "voice prepared", prepared]

    def test_an_app_left_with_the_mic_off_opens_with_it_off(self, cfg_factory, tmp_path):
        config_path = cfg_factory({"voice_control": {"enabled": True}})
        controller = MagicMock()

        self._started(config_path, tmp_path, controller=controller, mic_muted=True)

        controller.return_value.unmute.assert_not_called()


class TestTheHudPublisherASessionStarts:
    @staticmethod
    def _started(cfg_factory) -> tuple[MagicMock, Path]:
        manifest_path = write_windows_bridge_manifest(load_config(cfg_factory({})))

        with patch("fun_time.windows_bridge_orchestrator.HudPublisher") as publisher:
            windows_bridge_orchestrator.hud_publisher_for(
                LaunchManifest.read(manifest_path), dashboard_enabled=True)
        return publisher, manifest_path

    def test_it_publishes_the_osr2_part_where_the_dashboard_reads_it(self, cfg_factory, tmp_path):
        publisher, manifest_path = self._started(cfg_factory)

        assert publisher.call_args.args[0][DASHBOARD_OSR2_PART] == osr2_part_path(
            load_dashboard_app_config(manifest_path).state_dir)


def test_the_reveal_seats_the_secondary_monitor_for_the_crown_the_app_came_back_with(
        cfg_factory, tmp_path, monkeypatch):
    manifest = LaunchManifest.read(write_windows_bridge_manifest(
        load_config(cfg_factory()), tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME))
    write_shared_state(shared_state_path(Path(manifest.commands.state_dir)),
                       BridgeState(crowned=Crown.MAIN))
    status = Path(manifest.commands.main_funestra_status_file)
    status.parent.mkdir(parents=True, exist_ok=True)
    status.write_text("video=C:/fixtures/scene one.mp4\nportrait=1\n", encoding="utf-8")
    monkeypatch.setenv("FUN_TIME_FAKE_MONITORS", "0,0,2560,1392;2560,0,1440,3440")

    with patch("fun_time.fun_time_windows.window_rect", return_value=None), \
         patch("fun_time.fun_time_windows.is_window_minimized", return_value=False), \
         patch("fun_time.fun_time_windows.place_window") as place:
        seat_the_secondary_monitor(manifest, {"portrait": 3001, "main_funestra": 2001})

    assert sorted(call.args for call in place.call_args_list) == [
        (2001, 2560, 940, 1440, 2500), (3001, 2560, 0, 1440, 940)]


def test_the_desktop_rooms_loop_is_handed_the_secondary_monitor_to_arrange(
        cfg_factory, tmp_path, monkeypatch):
    manifest_path = write_windows_bridge_manifest(
        load_config(cfg_factory()), tmp_path / WINDOWS_BRIDGE_MANIFEST_FILENAME)
    monkeypatch.setenv("FUN_TIME_FAKE_MONITORS", "0,0,2560,1392;2560,0,1440,3440")
    fake_proc = MagicMock()
    fake_proc.wait.return_value = 0

    with patch("fun_time.windows_bridge_orchestrator.run_startup_sequence",
               side_effect=lambda **kwargs: _fake_startup_result()), \
         patch("fun_time.windows_bridge_orchestrator.subprocess.Popen", return_value=fake_proc), \
         patch("fun_time.windows_bridge_orchestrator.kill_process_tree"), \
         patch("fun_time.windows_bridge_orchestrator.serve_loopback"), \
         patch("fun_time.windows_bridge_orchestrator.DispatchLoopRunner") as runner:
        _a_session(
            manifest_path=manifest_path, ahk_exe="ahk.exe", hotkey_script="hotkeys.ahk",
            state_dir=tmp_path / "state", project_dir=tmp_path,
            env=SessionEnvironment(integration=True, show_overlays=False),
        )

    rects = runner.call_args.args[3].secondary_rects(majority=Crown.MAIN)
    assert (rects.portrait.height, rects.main.height) == (940, 2500)


class _AJobThatRemembersBeingFreed:
    freed = False

    def let_its_processes_outlive_it(self) -> None:
        self.freed = True


def _origenerator_tied_to_fun_time(monkeypatch, pid: int) -> _AJobThatRemembersBeingFreed:
    job = _AJobThatRemembersBeingFreed()
    monkeypatch.setattr(ending_with_fun_time, "tie_to_this_process", lambda part: job)
    ending_with_fun_time.tie_to_fun_time(SimpleNamespace(pid=pid))
    return job


def test_an_origenerator_parked_for_the_next_start_is_freed_to_outlive_fun_time(tmp_path, monkeypatch):
    job = _origenerator_tied_to_fun_time(monkeypatch, 6060)

    with patch("fun_time.windows_bridge_orchestrator.find_origenerators_window", return_value=1), \
         patch("fun_time.windows_bridge_orchestrator.hide_window"):
        windows_bridge_orchestrator.see_the_hosted_app_out(
            tmp_path, windows_bridge_orchestrator.ChildProcess(pid=6060, created_at=1),
            tmp_path / "origenerator_cmd.txt", keep=True, taken_over=False)

    assert job.freed


def test_an_origenerator_closed_with_fun_time_stays_tied_to_it(tmp_path, monkeypatch):
    job = _origenerator_tied_to_fun_time(monkeypatch, 6060)

    with patch("fun_time.windows_bridge_orchestrator.find_origenerators_window", return_value=0):
        windows_bridge_orchestrator.see_the_hosted_app_out(
            tmp_path, windows_bridge_orchestrator.ChildProcess(pid=6060, created_at=1),
            tmp_path / "origenerator_cmd.txt", keep=False, taken_over=False)

    assert not job.freed
