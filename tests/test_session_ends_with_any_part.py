from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from fun_time import funestra_deaths
from fun_time.funestra_deaths import the_part_that_closed
from fun_time.session_end import SessionEnd, mark_session_end, wait_for_the_session_to_end
from fun_time.windows_bridge_orchestrator import ChildProcess


def _app(**up):
    return {key: ChildProcess(pid=pid, created_at=pid * 100) for key, pid in up.items()}


def _born(*living: int):
    return {pid: pid * 100 for pid in living}.get


def test_an_app_with_every_part_up_has_none_closed():
    app = _app(portrait_pid=30, origenerator_pid=40)

    assert the_part_that_closed(app, created_at=_born(30, 40)) is None


def test_the_part_that_closed_is_named_as_he_knows_it():
    app = _app(portrait_pid=30, origenerator_pid=40)

    assert the_part_that_closed(app, created_at=_born(30)) == "Origenerator Core"


def test_a_pid_windows_has_handed_to_another_program_is_a_part_that_closed():
    app = _app(audio_pid=60)

    assert the_part_that_closed(app, created_at={60: 1}.get) == "the audio companion"


def test_a_part_the_session_never_launched_never_closes():
    app = {"origenerator_pid": ChildProcess(pid=0, created_at=0)}

    assert the_part_that_closed(app, created_at=_born()) is None


class _StillRunning:
    def poll(self):
        return None

    def wait(self):
        return 0


def test_no_session_carries_on_with_satellites_showing_a_dead_origenerator(tmp_path, monkeypatch):
    monkeypatch.setattr(funestra_deaths, "process_started", _born(30))

    ended = wait_for_the_session_to_end(
        _StillRunning(), tmp_path, parts=_app(portrait_pid=30, origenerator_pid=40),
        poll_s=0)

    assert ended.closed == "Origenerator Core"
    assert ended.exit_code != 0


class _Ended(_StillRunning):
    def poll(self):
        return 0


def test_a_process_whose_end_ends_the_session_is_named_as_what_ended_it(tmp_path):
    ended = wait_for_the_session_to_end(
        _StillRunning(), tmp_path, parts={}, ending_it={"funestras": _Ended()}, poll_s=0)

    assert (ended.by, ended.exit_code) == ("funestras", 0)


def _ended_by_a_hotkey_script_that_left(tmp_path: Path, exit_code: int) -> SessionEnd:
    return wait_for_the_session_to_end(
        SimpleNamespace(poll=lambda: exit_code, wait=lambda: exit_code), tmp_path, parts={}, poll_s=0.0)


@pytest.mark.parametrize("exit_code", [0, 0xC0000005])
def test_a_hotkey_script_that_closes_itself_is_named_like_any_part(tmp_path: Path, exit_code: int):
    ended = _ended_by_a_hotkey_script_that_left(tmp_path, exit_code)

    assert (ended.by, ended.exit_code, ended.closed) == ("part", 1, "the program behind its hotkeys")


def test_a_hotkey_script_that_said_what_was_wrong_itself_is_not_said_again(tmp_path: Path):
    assert _ended_by_a_hotkey_script_that_left(tmp_path, 2).closed is None


def test_a_hotkey_script_leaving_a_session_asked_to_end_closed_nothing_by_itself(tmp_path: Path):
    mark_session_end(tmp_path, "the quit chord")

    assert _ended_by_a_hotkey_script_that_left(tmp_path, 0).closed is None
