from __future__ import annotations

import contextlib
import ctypes
import ctypes.wintypes as wt
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from app_support.clocks import per_test_clock_s
from app_support.integration_runs import read_runs
from app_support.subprocess_utils import hidden_subprocess_kwargs
from app_support.threading_utils import wait_until
from app_support.win32_loader import load_dll

from fun_time.process_tree import kill_process_tree
from fun_time.win32_process import is_process_alive
from tests.child_reports import (
    A_STARVED_CHILDS_START_S,
    StartedProcess,
    all_gone_within,
    pid_written_to,
    running,
)
from tests.git_repo import git
from tests.integration import conftest as integration_conftest
from tests.integration import hidden_desktop, run_clock
from tests.integration.coverage_map import Picked
from tests.integration.hidden_desktop import (
    _child_environment,
    _close_process_handles,
    _environment_as_the_venvs_launcher_sets_it,
    _launch_on_desktop,
    _repo_root,
    build_run_argv,
    create_run_job,
    main,
)
from tests.integration.line_record import RUN_RECORD_ENV
from tests.integration.main_verifier import measured_run_environment, measured_sources
from tests.integration.run_clock import keep_time_by
from tests.integration.run_pulse import Pulse, PulseWatch
from tests.integration.session_lock import Place, SingleInstanceLock, Waiting, hold_integration_lock
from tests.made_up_clocks import StarvedRun
from tests.thread_state import TIME_TO_END_S


def _a_folder_no_teardown_removes_under_a_dying_child() -> str:
    return str(_repo_root())


def _run_in_a_run_job_until_its_report_is_whole(probe: str) -> None:
    with create_run_job() as job:
        pi = _launch_on_desktop(subprocess.list2cmdline([sys.executable, "-c", probe]),
                                None, _a_folder_no_teardown_removes_under_a_dying_child(), job)
        try:
            hidden_desktop._wait_for_the_run(pi.hProcess, ceiling_s=A_STARVED_CHILDS_START_S)
        finally:
            _close_process_handles(pi)


def test_a_hidden_desktop_launch_is_muted_however_the_caller_leaves_the_environment():
    assert _child_environment(None)["FUN_TIME_MUTE_AUDIO"] == "1"
    assert _child_environment({})["FUN_TIME_MUTE_AUDIO"] == "1"
    assert _child_environment({"FUN_TIME_MUTE_AUDIO": "0"})["FUN_TIME_MUTE_AUDIO"] == "1"


def test_a_hidden_desktop_launch_keeps_the_environment_it_was_handed():
    child = _child_environment({"PATH": "x", "FUN_TIME_RUN_INTEGRATION": "1"})
    assert child["PATH"] == "x"
    assert child["FUN_TIME_RUN_INTEGRATION"] == "1"


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 process creation")
def test_a_launched_child_sees_the_mute_switch_though_the_caller_set_no_environment(tmp_path):
    report = tmp_path / "mute.txt"
    _run_in_a_run_job_until_its_report_is_whole(f"import os, pathlib; pathlib.Path({str(report)!r})"
                                                ".write_text(os.environ.get('FUN_TIME_MUTE_AUDIO', 'unset'))")

    assert report.read_text() == "1"


def test_a_run_nobody_measures_starts_its_processes_on_the_path_it_was_handed():
    assert _child_environment({"PYTHONPATH": "x"})["PYTHONPATH"] == "x"
    assert "PYTHONPATH" not in _child_environment({})


def test_a_measured_run_puts_the_startup_that_keeps_coverage_saved_ahead_of_the_path_it_was_handed():
    child = _child_environment({"COVERAGE_PROCESS_START": "coveragerc", "PYTHONPATH": "x"})

    assert child["PYTHONPATH"].split(os.pathsep) == [str(hidden_desktop.MEASURED_PROCESS_STARTUP), "x"]


def _saved_so_far(data_file: Path, measured: Path, copy: Path) -> frozenset[str]:
    shutil.rmtree(copy, ignore_errors=True)
    if not data_file.parent.exists():
        return frozenset()
    try:
        shutil.copytree(data_file.parent, copy)
    except shutil.Error:
        return frozenset()
    return measured_sources(copy / data_file.name, measured, frozenset({"ran.py"}))


def test_a_process_a_measured_run_ends_without_warning_keeps_what_it_ran(tmp_path):
    measured = tmp_path / "measured"
    measured.mkdir()
    (measured / "ran.py").write_text("def it():\n    return 1\n", encoding="utf-8")
    data_file = tmp_path / "data" / ".coverage"
    rcfile = tmp_path / "coveragerc"
    rcfile.write_text(f"[run]\nsource = {measured}\ndata_file = {data_file}\nparallel = true\n",
                      encoding="utf-8")
    probe = subprocess.Popen(
        [sys.executable, "-c",
         f"import sys, time; sys.path.insert(0, {str(measured)!r}); import ran; ran.it(); time.sleep(600)"],
        cwd=_repo_root(), env=_child_environment(measured_run_environment(rcfile)),
        **hidden_subprocess_kwargs())
    try:
        deadline = time.monotonic() + A_STARVED_CHILDS_START_S
        while not _saved_so_far(data_file, measured, tmp_path / "read while it runs"):
            assert time.monotonic() < deadline, "nothing the probe ran was saved while it ran"
            time.sleep(0.25)
    finally:
        probe.kill()
        probe.wait()

    assert measured_sources(data_file, measured, frozenset({"ran.py"})) == {"ran.py"}


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 process creation")
def test_a_run_stays_below_normal_priority_though_a_process_in_it_raises_itself(tmp_path):
    report = tmp_path / "priority.txt"
    probe = (
        "import ctypes, ctypes.wintypes as wt, pathlib\n"
        "kernel32 = ctypes.WinDLL('kernel32')\n"
        "kernel32.SetPriorityClass.argtypes = [wt.HANDLE, wt.DWORD]\n"
        "kernel32.GetPriorityClass.argtypes = [wt.HANDLE]\n"
        "me = wt.HANDLE(-1)\n"
        f"kernel32.SetPriorityClass(me, {subprocess.ABOVE_NORMAL_PRIORITY_CLASS})\n"
        f"pathlib.Path({str(report)!r}).write_text(str(kernel32.GetPriorityClass(me)))\n"
    )
    _run_in_a_run_job_until_its_report_is_whole(probe)

    assert int(report.read_text()) == subprocess.BELOW_NORMAL_PRIORITY_CLASS


def test_argv_runs_pytest_on_the_integration_dir():
    argv = build_run_argv([])
    assert argv[1:3] == ["-m", "pytest"]
    assert "tests/integration/" in argv


def test_argv_appends_caller_args_after_the_defaults():
    argv = build_run_argv(["-k", "smoke", "-x"])
    assert argv[-3:] == ["-k", "smoke", "-x"]


def test_a_run_naming_a_test_file_runs_that_file_alone():
    argv = build_run_argv(["tests/integration/test_x.py", "-x"])

    assert argv[1:] == ["-m", "pytest", "tests/integration/test_x.py", "-x"]


@pytest.mark.parametrize("spelled", [str(_repo_root() / "tests" / "integration" / "test_x.py"),
                                     "tests\\integration\\test_x.py::test_y"])
def test_a_test_named_by_any_path_to_it_is_run_alone(spelled):
    assert "tests/integration/" not in build_run_argv([spelled])


@pytest.mark.parametrize("leave_out", ["--deselect", "--ignore", "--ignore-glob"])
def test_a_test_named_only_to_be_left_out_leaves_the_rest_of_the_suite_to_run(leave_out):
    argv = build_run_argv([leave_out, "tests/integration/test_x.py"])

    assert argv[1:] == ["-m", "pytest", "tests/integration/", leave_out, "tests/integration/test_x.py"]


_PICKS_NOTHING = Picked()


@dataclass
class RunsSeen:
    ceilings: list[float] = field(default_factory=list)
    places: list[dict] = field(default_factory=list)
    told: list[str | None] = field(default_factory=list)
    bases: list[str] = field(default_factory=list)


@contextlib.contextmanager
def _runs_launched_into(launched: list[tuple[str, str]], *, changed_files=(), exit_codes=(),
                        picked: Picked = _PICKS_NOTHING, seen: RunsSeen | None = None):
    seen = seen or RunsSeen()
    codes = iter(exit_codes)

    def needs(base):
        seen.bases.append(base)
        return picked

    def changed(base, root):
        seen.bases.append(base)
        return list(changed_files)

    def hold(**place):
        seen.places.append(place)
        return contextlib.nullcontext()

    def launch(cmdline, desktop, cwd, job, environment=None):
        launched.append((cmdline, str(environment["__PYVENV_LAUNCHER__"])))
        seen.told.append(environment.get(RUN_RECORD_ENV))
        return SimpleNamespace(hProcess=None)

    def wait(process, ceiling_s, pulse):
        seen.ceilings.append(ceiling_s)
        return next(codes, 0)

    with (patch.object(hidden_desktop, "hold_integration_lock", hold),
          patch.object(hidden_desktop, "files_with_a_changed_test", changed),
          patch.object(hidden_desktop, "_launch_on_desktop", launch),
          patch.object(hidden_desktop, "_close_process_handles", lambda pi: None),
          patch.object(hidden_desktop, "_wait_for_the_run", wait),
          patch.object(hidden_desktop, "what_this_change_needs", needs),
          patch.object(hidden_desktop, "HIDDEN_DESKTOP_NAME", f"FunTimeIntegrationUnit{os.getpid()}")):
        yield


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 desktops and jobs")
def test_every_run_records_when_it_joined_the_line_got_the_machine_and_how_it_ended(tmp_path, monkeypatch):
    monkeypatch.setenv("FUN_TIME_LINE_RECORDS", str(tmp_path))
    with _runs_launched_into([], exit_codes=[1]):
        hidden_desktop.run_on_hidden_desktop(["-k", "test_x"])

    [written] = tmp_path.glob("*.json")
    record = json.loads(written.read_text(encoding="utf-8"))
    assert (record["what"], record["short"], record["exit_code"]) == (["-k", "test_x"], True, 1)
    assert record["joined"] <= record["got_the_machine"] <= record["ended"]


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 desktops and jobs")
def test_every_run_records_the_claude_session_that_asked_for_it(tmp_path, monkeypatch):
    monkeypatch.setenv("FUN_TIME_LINE_RECORDS", str(tmp_path))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "5e55-10n")
    with _runs_launched_into([], exit_codes=[0]):
        hidden_desktop.run_on_hidden_desktop(["-k", "test_x"])

    [written] = tmp_path.glob("*.json")
    assert json.loads(written.read_text(encoding="utf-8"))["session"] == "5e55-10n"


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 desktops and jobs")
def test_the_tests_a_run_starts_are_told_which_written_down_run_is_theirs(tmp_path, monkeypatch):
    monkeypatch.setenv("FUN_TIME_LINE_RECORDS", str(tmp_path))
    seen = RunsSeen()
    with _runs_launched_into([], seen=seen):
        hidden_desktop.run_on_hidden_desktop(["-k", "test_x"])

    [written] = tmp_path.glob("*.json")
    assert seen.told == [str(written)]
    assert RUN_RECORD_ENV not in os.environ


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 desktops and jobs")
def test_a_run_whose_tests_could_not_be_started_still_writes_down_that_it_ended(tmp_path, monkeypatch):
    monkeypatch.setenv("FUN_TIME_LINE_RECORDS", str(tmp_path))

    def refuse(*args, **kwargs):
        raise OSError("the hidden desktop's tests could not be started")

    with (_runs_launched_into([]), patch.object(hidden_desktop, "_launch_on_desktop", refuse),
          pytest.raises(OSError, match="the hidden desktop's tests could not be started")):
        hidden_desktop.run_on_hidden_desktop(["-k", "test_x"])

    [written] = read_runs(tmp_path)
    assert (written.ended is not None, written.exit_code) == (True, None)


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 desktops and jobs")
@pytest.mark.parametrize(("args", "short"), [
    (["-k", "test_x"], True), (["-ktest_x"], True), (["tests/integration/test_x.py"], True),
    ([], False), (["-x", "--maxfail", "1"], False),
    (["--deselect", "tests/integration/test_x.py::test_y"], False)])
def test_a_run_narrowed_below_the_whole_suite_waits_in_line_as_a_short_run(args, short):
    seen = RunsSeen()
    with _runs_launched_into([], seen=seen):
        hidden_desktop.run_on_hidden_desktop(args)

    assert [place["short"] for place in seen.places] == [short]


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 desktops and jobs")
@pytest.mark.parametrize("told", [True, False], ids=["told it is for production", "not told"])
def test_a_run_the_main_verifier_says_is_for_production_goes_first_in_line(monkeypatch, told):
    if told:
        monkeypatch.setenv(hidden_desktop.FOR_PRODUCTION_ENV, "1")
    else:
        monkeypatch.delenv(hidden_desktop.FOR_PRODUCTION_ENV, raising=False)
    seen = RunsSeen()
    with _runs_launched_into([], seen=seen):
        hidden_desktop.run_on_hidden_desktop([])

    assert [place["for_production"] for place in seen.places] == [told]


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 desktops and jobs")
def test_repeat_changed_runs_each_file_holding_a_changed_test_whole_once_in_this_venv_and_nothing_more():
    files = ["tests/integration/test_a.py", "tests/integration/test_b.py"]
    launched: list[tuple[str, str]] = []
    seen = RunsSeen()
    with _runs_launched_into(launched, changed_files=files, seen=seen):
        hidden_desktop.run_on_hidden_desktop(["--repeat-changed"])

    assert launched == [(subprocess.list2cmdline(build_run_argv([*files, "-x"])), sys.executable)]
    assert [place["short"] for place in seen.places] == [True]


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 desktops and jobs")
def test_the_files_repeat_changed_runs_whole_stop_at_their_first_failure():
    launched: list[tuple[str, str]] = []
    with _runs_launched_into(launched, changed_files=["tests/integration/test_a.py"]):
        hidden_desktop.run_on_hidden_desktop(["--repeat-changed"])

    assert "-x" in launched[0][0].split()


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 desktops and jobs")
def test_a_changed_test_that_fails_beside_the_rest_of_its_file_fails_the_run():
    with _runs_launched_into([], changed_files=["tests/integration/test_a.py"], exit_codes=[1]):
        assert hidden_desktop.run_on_hidden_desktop(["--repeat-changed"]) == 1


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 desktops and jobs")
def test_repeat_changed_names_the_files_it_runs_whole(capsys):
    with _runs_launched_into([], changed_files=["tests/integration/test_a.py"]):
        hidden_desktop.run_on_hidden_desktop(["--repeat-changed"])

    assert "whole, once: tests/integration/test_a.py" in capsys.readouterr().err


def test_a_branch_that_changed_no_integration_test_runs_nothing_and_passes(capsys):
    launched: list[tuple[str, str]] = []
    seen = RunsSeen()
    with _runs_launched_into(launched, seen=seen):
        code = hidden_desktop.run_on_hidden_desktop(["--repeat-changed"])

    assert (code, launched, seen.places) == (0, [], [])
    assert "no integration test was added or changed" in capsys.readouterr().err


def test_the_files_run_whole_are_the_integration_files_holding_a_test_the_branch_changed(tmp_path):
    repo = tmp_path / "repo"
    (repo / "tests" / "integration").mkdir(parents=True)
    git(repo, "-c", "init.defaultBranch=main", "init")
    tests = {"tests/integration/test_a.py": "def test_one():\n    assert True\n",
             "tests/integration/test_b.py": "def test_two():\n    assert True\n\n\ndef test_three():\n    assert True\n",
             "tests/test_unit.py": "def test_four():\n    assert True\n"}
    for path, source in tests.items():
        (repo / path).write_text(source, encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-m", "Before")
    for path in ("tests/integration/test_b.py", "tests/test_unit.py"):
        (repo / path).write_text(tests[path].replace("True", "1"), encoding="utf-8")
    (repo / "tests/integration/test_c.py").write_text("def test_five():\n    assert True\n", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-m", "After")

    assert hidden_desktop.files_with_a_changed_test("main~1", repo) == [
        "tests/integration/test_b.py", "tests/integration/test_c.py"]


def test_the_waiting_message_says_where_the_run_stands_in_line(capsys):
    hidden_desktop._announce_waiting(Waiting(12.0, Place.AHEAD_OF_FULL_RUNS))
    hidden_desktop._announce_waiting(Waiting(20.0, Place.AFTER_THE_FULL_RUN_GOING_NEXT))
    hidden_desktop._announce_waiting(Waiting(25.0, Place.BEHIND_OTHER_FULL_RUNS))
    hidden_desktop._announce_waiting(Waiting(30.0, Place.GIVING_WAY_TO_SHORT_RUNS))
    hidden_desktop._announce_waiting(Waiting(40.0, Place.GOING_NEXT))
    hidden_desktop._announce_waiting(Waiting(50.0, Place.FIRST_IN_LINE))

    short, short_after_a_full, full_behind, full, full_going_next, for_production = (
        capsys.readouterr().err.splitlines())
    assert ("this run is the main verifier's and goes ahead of every run waiting (50s elapsed)"
            in for_production)
    assert "this short run waits for it, ahead of any full run (12s elapsed)" in short
    assert ("this short run waits for it, then for the full run that goes next (20s elapsed)"
            in short_after_a_full)
    assert ("this full run waits for it, and for the full runs that joined the line before it "
            "(25s elapsed)" in full_behind)
    assert "lets short runs go first until they have held the line for 20 minutes (30s elapsed)" in full
    assert "this full run waits for it, and short runs now wait for this one (40s elapsed)" in full_going_next


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 named mutexes")
def test_the_waiting_message_reads_what_the_line_reports():
    name = rf"Global\fun_time_test_lock_{uuid.uuid4().hex}"
    blocker = SingleInstanceLock(name)
    assert blocker.acquire(timeout=1.0)
    announced = threading.Event()

    def announce(waiting: Waiting) -> None:
        hidden_desktop._announce_waiting(waiting)
        announced.set()

    def wait_in_line() -> None:
        with hold_integration_lock(name=name, notify_every_s=0.05, notify=announce):
            pass

    waiter = threading.Thread(target=wait_in_line, daemon=True)
    waiter.start()
    try:
        assert announced.wait(timeout=10)
    finally:
        blocker.close()
        waiter.join(timeout=10)


def test_the_wait_in_line_is_never_charged_to_a_tests_time_limit():
    events: list[str] = []

    class _Lock:
        def __enter__(self):
            events.append("lock")
            return self

        def __exit__(self, *exc):
            events.append("unlock")

    def fake_launch(*_args, **_kwargs):
        events.append("pytest")
        raise _StopTheRun

    with patch.object(hidden_desktop, "hold_integration_lock", lambda **_kw: _Lock()), \
         patch.object(hidden_desktop, "_launch_on_desktop", fake_launch), \
         pytest.raises(_StopTheRun):
        hidden_desktop.run_on_hidden_desktop([])

    assert events == ["lock", "pytest", "unlock"]


class _StopTheRun(Exception):
    pass


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 process creation")
def test_a_run_that_never_decides_an_exit_code_is_ended_at_the_ceiling_with_its_children():
    with _launches_recorded() as launched, _timed_by_the_wall():
        assert hidden_desktop._run_the_suite(_python("-c", "import time; time.sleep(60)"),
                                             sys.executable, 1) == hidden_desktop.WEDGED_EXIT_CODE

    assert _wait_until_dead(launched[0])


def test_a_run_starved_of_the_processor_is_never_ended_as_wedged():
    still_running = iter([True] * 50_000 + [False])
    keep_time_by(StarvedRun())
    try:
        with patch.object(hidden_desktop, "_exit_code", lambda _process: (
                hidden_desktop.STILL_ACTIVE if next(still_running) else 0)), \
             patch.object(hidden_desktop, "_kernel32") as kernel32:
            kernel32.WaitForSingleObject.return_value = 0
            assert hidden_desktop._wait_for_the_run(object(), ceiling_s=0.01) == 0
    finally:
        keep_time_by(run_clock.WALL)


def test_a_script_run_where_nothing_is_focused_is_waited_on_in_the_seconds_the_run_could_run():
    still_running = iter([True] * 50_000 + [False])
    keep_time_by(StarvedRun())
    try:
        with patch.object(hidden_desktop, "_user32"), \
             patch.object(hidden_desktop, "create_run_job"), \
             patch.object(hidden_desktop, "_launch_on_desktop"), \
             patch.object(hidden_desktop, "_close_process_handles"), \
             patch.object(hidden_desktop, "_exit_code", lambda _process: (
                 hidden_desktop.STILL_ACTIVE if next(still_running) else 0)), \
             patch.object(hidden_desktop, "_kernel32") as kernel32:
            kernel32.WaitForSingleObject.return_value = hidden_desktop.WAIT_TIMEOUT
            assert hidden_desktop.run_where_nothing_is_focused(
                ["AutoHotkey64.exe", "made_up.ahk"], timeout_seconds=0.01) == 0
    finally:
        keep_time_by(run_clock.WALL)


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 desktops")
def test_nothing_has_the_focus_on_the_desktop_the_script_runs_on():
    asks_which_window_has_the_focus = ("import ctypes; raise SystemExit(0 if "
                                       "ctypes.windll.user32.GetForegroundWindow() == 0 else 1)")

    assert hidden_desktop.run_where_nothing_is_focused([sys.executable, "-c", asks_which_window_has_the_focus]) == 0


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 desktops and jobs")
def test_a_script_that_stops_on_that_desktop_is_ended_at_its_timeout_with_its_job():
    with _launches_recorded() as launched, pytest.raises(TimeoutError):
        hidden_desktop.run_where_nothing_is_focused(_python("-c", "import time; time.sleep(60)"),
                                                    timeout_seconds=1)

    assert _wait_until_dead(launched[0])


@contextlib.contextmanager
def _a_window_of_this_process(title: str):
    user32 = load_dll("user32", use_last_error=True)
    user32.CreateWindowExW.restype = wt.HWND
    user32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int,
                                       ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
    user32.DestroyWindow.argtypes = [wt.HWND]
    hwnd = user32.CreateWindowExW(0, "STATIC", title, 0, 0, 0, 0, 0, None, None, None, None)
    if not hwnd:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield
    finally:
        user32.DestroyWindow(hwnd)


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 desktops")
def test_a_window_lookup_sees_only_the_desktop_it_is_made_from():
    title = f"made up window {uuid.uuid4()}"
    looks_it_up = (f"from fun_time.win32 import find_window_by_title; raise SystemExit(0 if "
                   f"find_window_by_title({title!r}, exact=True, include_hidden=True) == 0 else 1)")

    with _a_window_of_this_process(title):
        from_this_desktop = subprocess.run([sys.executable, "-c", looks_it_up], cwd=_repo_root(), check=False,
                                           **hidden_subprocess_kwargs()).returncode
        from_another = hidden_desktop.run_where_nothing_is_focused([sys.executable, "-c", looks_it_up])

    assert (from_this_desktop, from_another) == (1, 0)


def test_the_runner_counts_the_runs_job_as_the_run_and_everything_else_as_other_work():
    asked: list[str] = []
    the_runs_job = SimpleNamespace(busy_seconds=lambda: asked.append("the run's job") or 0.0)

    with hidden_desktop._the_runs_own_time(the_runs_job):
        run_clock.now()

    assert asked
    assert run_clock.now() == pytest.approx(run_clock.WALL.seconds(), abs=1.0)


def test_a_test_past_its_own_time_limit_is_stopped_by_it_long_before_the_runs_ceiling(pytestconfig):
    stopped_by_its_own_limit_within_s = (per_test_clock_s(pytestconfig.getini("addopts"))
                                         + integration_conftest.SECONDS_A_STOPPED_TEST_HAS_TO_END)

    assert 2 * stopped_by_its_own_limit_within_s < hidden_desktop.ONE_TEST_CEILING_S


def _python(*python_args: str) -> list[str]:
    return [build_run_argv([])[0], *python_args]


def _timed_by_the_wall():
    return patch.object(hidden_desktop, "_the_runs_own_time", lambda _job: contextlib.nullcontext())


@contextlib.contextmanager
def _launches_recorded():
    launched: list[int] = []

    def launch_and_record(*args, **kwargs):
        pi = _launch_on_desktop(*args, **kwargs)
        launched.append(pi.dwProcessId)
        return pi

    with patch.object(hidden_desktop, "HIDDEN_DESKTOP_NAME", f"FunTimeIntegrationUnit{os.getpid()}"), \
         patch.object(hidden_desktop, "_launch_on_desktop", launch_and_record):
        yield launched


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 process creation")
def test_the_process_a_run_waits_on_is_the_interpreter_itself_running_in_this_venv(tmp_path):
    report = tmp_path / "interpreter.json"
    probe = (f"import json, os, pathlib, sys; pathlib.Path({str(report)!r})"
             ".write_text(json.dumps([os.getpid(), sys.prefix]))")
    with _launches_recorded() as launched:
        assert hidden_desktop._run_the_suite(_python("-c", probe), sys.executable,
                                             hidden_desktop.ONE_TEST_CEILING_S) == 0

    assert json.loads(report.read_text()) == [launched[0], sys.prefix]


_kernel32 = load_dll("kernel32", use_last_error=True)

EXCEPTION_DEBUG_EVENT = 1
CREATE_PROCESS_DEBUG_EVENT = 3
EXIT_PROCESS_DEBUG_EVENT = 5
LOAD_DLL_DEBUG_EVENT = 6
EXCEPTION_BREAKPOINT = 0x80000003
DBG_CONTINUE = 0x00010002
DBG_EXCEPTION_NOT_HANDLED = 0x80010001


class _DebugEventDetail(ctypes.Union):
    _fields_ = [("hFile", wt.HANDLE), ("ExceptionCode", wt.DWORD), ("_rest", ctypes.c_ubyte * 160)]


class _DEBUG_EVENT(ctypes.Structure):
    _fields_ = [("dwDebugEventCode", wt.DWORD), ("dwProcessId", wt.DWORD),
                ("dwThreadId", wt.DWORD), ("u", _DebugEventDetail)]


_kernel32.DebugActiveProcess.argtypes = [wt.DWORD]
_kernel32.DebugActiveProcess.restype = wt.BOOL
_kernel32.DebugActiveProcessStop.argtypes = [wt.DWORD]
_kernel32.DebugActiveProcessStop.restype = wt.BOOL
_kernel32.WaitForDebugEvent.argtypes = [ctypes.POINTER(_DEBUG_EVENT), wt.DWORD]
_kernel32.WaitForDebugEvent.restype = wt.BOOL
_kernel32.ContinueDebugEvent.argtypes = [wt.DWORD, wt.DWORD, wt.DWORD]
_kernel32.ContinueDebugEvent.restype = wt.BOOL
_kernel32.CloseHandle.argtypes = [wt.HANDLE]
_kernel32.CloseHandle.restype = wt.BOOL


def _answer(event: _DEBUG_EVENT) -> None:
    handled = (event.dwDebugEventCode != EXCEPTION_DEBUG_EVENT
               or event.u.ExceptionCode == EXCEPTION_BREAKPOINT)
    _kernel32.ContinueDebugEvent(event.dwProcessId, event.dwThreadId,
                                 DBG_CONTINUE if handled else DBG_EXCEPTION_NOT_HANDLED)


@contextlib.contextmanager
def _held_in_its_exit_as_a_stuck_driver_holds_one(pid: int, release: Path):
    if not _kernel32.DebugActiveProcess(pid):
        raise ctypes.WinError(ctypes.get_last_error())
    event = _DEBUG_EVENT()
    unanswered = False
    try:
        release.touch()
        while True:
            if not _kernel32.WaitForDebugEvent(ctypes.byref(event), 30_000):
                raise ctypes.WinError(ctypes.get_last_error())
            unanswered = True
            if event.dwDebugEventCode in (CREATE_PROCESS_DEBUG_EVENT, LOAD_DLL_DEBUG_EVENT) \
                    and event.u.hFile:
                _kernel32.CloseHandle(event.u.hFile)
            if event.dwDebugEventCode == EXIT_PROCESS_DEBUG_EVENT:
                break
            _answer(event)
            unanswered = False
        yield
    finally:
        if unanswered:
            _answer(event)
        _kernel32.DebugActiveProcessStop(pid)


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 debugging")
def test_a_run_ends_on_the_code_pytest_decided_though_windows_never_finishes_taking_it_down(
        tmp_path, capsys):
    pid_file, release = tmp_path / "pid", tmp_path / "release"
    stand_in = tmp_path / "stand_in.py"
    stand_in.write_text(
        "import os, pathlib, time\n"
        f"pathlib.Path({str(pid_file)!r}).write_text(str(os.getpid()))\n"
        f"while not pathlib.Path({str(release)!r}).exists():\n"
        "    time.sleep(0.02)\n"
        "os._exit(3)\n",
        encoding="utf-8",
    )
    ended: list[int] = []
    with _launches_recorded():
        run = threading.Thread(target=lambda: ended.append(hidden_desktop._run_the_suite(
            _python(str(stand_in)), sys.executable, hidden_desktop.ONE_TEST_CEILING_S)), daemon=True)
        run.start()
        try:
            with _held_in_its_exit_as_a_stuck_driver_holds_one(pid_written_to(pid_file), release):
                run.join(timeout=30)
                assert ended == [3]
        finally:
            run.join(timeout=30)

    assert "Windows has not finished taking its process down" in capsys.readouterr().err


def test_main_hands_its_own_args_to_the_run_and_exits_on_its_verdict():
    with (
        patch.object(hidden_desktop, "run_on_hidden_desktop", return_value=0) as run,
        patch.object(sys, "argv", ["hidden_desktop", "-k", "main_funestra"]),
        pytest.raises(SystemExit) as exit_info,
    ):
        main()

    assert exit_info.value.code == 0
    run.assert_called_once_with(["-k", "main_funestra"])


def _wait_until_dead(pid: int, timeout: float = 5.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not is_process_alive(pid):
            return True
        time.sleep(0.1)
    return False


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 job objects")
def test_a_process_launched_into_the_run_job_dies_when_the_job_closes(tmp_path):
    cmdline = subprocess.list2cmdline(_python("-c", "import time; time.sleep(60)"))
    with create_run_job() as job:
        pi = _launch_on_desktop(cmdline, None, str(tmp_path), job)
        try:
            assert is_process_alive(pi.dwProcessId), "child should be running, not left suspended"
            launched = StartedProcess.of(pi.dwProcessId)
        finally:
            _close_process_handles(pi)

    assert all_gone_within([launched], TIME_TO_END_S)


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 job objects")
def test_a_broker_started_inside_a_run_outlives_it_as_the_service_others_use(tmp_path):
    pid_file = tmp_path / "broker_pid.txt"
    spawn_broker = (
        "import pathlib, subprocess;"
        "from funestra.broker import launch_kwargs;"
        "from tests.child_reports import THE_INTERPRETER_NOT_A_VENVS_LAUNCHER;"
        "p = subprocess.Popen([THE_INTERPRETER_NOT_A_VENVS_LAUNCHER, '-c', 'import time; time.sleep(60)'],"
        " **launch_kwargs());"
        f"pathlib.Path({str(pid_file)!r}).write_text(str(p.pid));"
        "import time; time.sleep(60)"
    )
    with create_run_job() as job:
        pi = _launch_on_desktop(subprocess.list2cmdline(_python("-c", spawn_broker)), None,
                                _a_folder_no_teardown_removes_under_a_dying_child(), job,
                                _environment_as_the_venvs_launcher_sets_it(sys.executable))
        try:
            run = StartedProcess.of(pi.dwProcessId)
            broker = StartedProcess.of(pid_written_to(pid_file))
        finally:
            _close_process_handles(pi)

    try:
        assert all_gone_within([run], TIME_TO_END_S), "the run itself must still be killed"
        assert running(broker), "the broker must break away from the run's job"
    finally:
        if running(broker):
            kill_process_tree(broker.pid)


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 desktops and jobs")
def test_a_run_of_what_a_change_needs_runs_the_tests_the_coverage_map_picks_as_a_short_run():
    picked = Picked(files=frozenset({"tests/integration/test_b.py", "tests/integration/test_a.py"}))
    launched: list[tuple[str, str]] = []
    seen = RunsSeen()
    with _runs_launched_into(launched, seen=seen, picked=picked):
        hidden_desktop.run_on_hidden_desktop(["--changed"])

    files = ["tests/integration/test_a.py", "tests/integration/test_b.py"]
    assert launched == [(subprocess.list2cmdline(build_run_argv([*files, "-x"])), sys.executable)]
    assert [place["short"] for place in seen.places] == [True]


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 desktops and jobs")
def test_a_run_of_what_a_change_needs_writes_down_that_it_is_one_with_the_tests_it_picked(tmp_path, monkeypatch):
    monkeypatch.setenv("FUN_TIME_LINE_RECORDS", str(tmp_path))
    picked = Picked(files=frozenset({"tests/integration/test_b.py", "tests/integration/test_a.py"}))
    with _runs_launched_into([], picked=picked):
        hidden_desktop.run_on_hidden_desktop(["--changed"])

    [written] = read_runs(tmp_path)
    assert written.what == ["--changed", "tests/integration/test_a.py", "tests/integration/test_b.py"]


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 desktops and jobs")
def test_a_change_the_coverage_map_cannot_place_runs_the_whole_suite_in_line_as_a_full_run():
    launched: list[tuple[str, str]] = []
    seen = RunsSeen()
    with _runs_launched_into(launched, seen=seen, picked=Picked(because="launch.vbs")):
        hidden_desktop.run_on_hidden_desktop(["--changed"])

    assert launched == [(subprocess.list2cmdline(build_run_argv(["-x"])), sys.executable)]
    assert [place["short"] for place in seen.places] == [False]


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 desktops and jobs")
@pytest.mark.parametrize("picked", [Picked(files=frozenset({"tests/integration/test_a.py"})),
                                    Picked(because="launch.vbs")])
def test_a_run_of_what_a_change_needs_stops_at_its_first_failure(picked):
    launched: list[tuple[str, str]] = []
    with _runs_launched_into(launched, picked=picked):
        hidden_desktop.run_on_hidden_desktop(["--changed"])

    assert "-x" in launched[0][0].split()


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 desktops and jobs")
def test_a_change_no_integration_test_runs_starts_nothing_and_says_so(capsys):
    launched: list[tuple[str, str]] = []
    with _runs_launched_into(launched):
        code = hidden_desktop.run_on_hidden_desktop(["--changed"])

    assert (code, launched) == (0, [])
    assert "no integration test runs what this change touched" in capsys.readouterr().err


class _WoundByHand:
    def __init__(self) -> None:
        self.at = [0.0]

    def seconds(self) -> float:
        return self.at[0]


@pytest.fixture
def made_up_time():
    clock = _WoundByHand()
    keep_time_by(clock)
    yield clock.at
    keep_time_by(run_clock.WALL)


def test_a_pulse_that_stops_changing_has_stopped_once_the_limit_has_gone_by(tmp_path, made_up_time):
    pulse = tmp_path / "pulse"
    pulse.write_text("1\ntests/integration/test_x.py::test_y", encoding="utf-8")
    watch = PulseWatch(pulse, stopped_after_s=300)

    assert not watch.has_stopped()
    made_up_time[0] = 299.0
    assert not watch.has_stopped()
    made_up_time[0] = 300.0
    assert watch.has_stopped()
    assert watch.last_test() == "tests/integration/test_x.py::test_y"


def test_a_pulse_that_changes_starts_its_limit_over(tmp_path, made_up_time):
    pulse = tmp_path / "pulse"
    pulse.write_text("1\n", encoding="utf-8")
    watch = PulseWatch(pulse, stopped_after_s=300)
    assert not watch.has_stopped()

    made_up_time[0] = 299.0
    pulse.write_text("2\n", encoding="utf-8")
    assert not watch.has_stopped()
    made_up_time[0] = 300.0

    assert not watch.has_stopped()


def test_a_run_that_has_not_pulsed_yet_or_has_finished_pulsing_has_not_stopped(tmp_path, made_up_time):
    pulse = tmp_path / "pulse"
    watch = PulseWatch(pulse, stopped_after_s=300)
    made_up_time[0] = 1000.0
    assert not watch.has_stopped()

    pulse.write_text("1\n", encoding="utf-8")
    assert not watch.has_stopped()
    pulse.unlink()
    made_up_time[0] = 2000.0

    assert not watch.has_stopped()


def test_a_pulse_keeps_changing_names_the_test_it_is_on_and_is_gone_once_stopped(tmp_path):
    path = tmp_path / "pulse"
    pulse = Pulse(path, every_s=0.01)
    try:
        pulse.on_test("the_test")
        seen = set()
        deadline = time.monotonic() + TIME_TO_END_S
        while len(seen) < 2 and time.monotonic() < deadline:
            with contextlib.suppress(OSError):
                text = path.read_text(encoding="utf-8")
                if text.endswith("the_test"):
                    seen.add(text)
    finally:
        pulse.stop()

    assert len(seen) == 2
    assert not path.exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 process creation")
def test_a_run_stuck_in_native_code_holding_pythons_lock_is_ended_long_before_its_ceiling(capsys):
    stuck_in_native_code = (
        "import ctypes, os, pathlib, time\n"
        "from tests.integration.run_pulse import PULSE_ENV, Pulse\n"
        "pulse = Pulse(pathlib.Path(os.environ[PULSE_ENV]), every_s=0.01)\n"
        "pulse.on_test('the_stuck_test')\n"
        "time.sleep(0.2)\n"
        "ctypes.PyDLL('kernel32').Sleep(600_000)\n"
    )
    with _launches_recorded() as launched, _timed_by_the_wall():
        assert hidden_desktop._run_the_suite(_python("-c", stuck_in_native_code), sys.executable,
                                             A_STARVED_CHILDS_START_S,
                                             stopped_after_s=1.0) == hidden_desktop.WEDGED_EXIT_CODE

    assert _wait_until_dead(launched[0])
    assert "the_stuck_test" in capsys.readouterr().err


def _a_run_that_goes_on_to(tests: list[str], pulse: Path, made_up_time: list[float], seconds_each: float):
    still_to_start = iter(tests)

    def one_poll(_process):
        made_up_time[0] += seconds_each
        if (test := next(still_to_start, None)) is None:
            return 0
        pulse.write_text(f"{made_up_time[0]}\n{test}", encoding="utf-8")
        return hidden_desktop.STILL_ACTIVE

    return patch.object(hidden_desktop, "_exit_code", one_poll)


def test_a_run_that_keeps_starting_tests_runs_on_past_the_ceiling_to_its_end(tmp_path, made_up_time):
    pulse = tmp_path / "pulse"
    with _a_run_that_goes_on_to([f"test_{n}" for n in range(10)], pulse, made_up_time, seconds_each=60), \
         patch.object(hidden_desktop, "_kernel32") as kernel32:
        kernel32.WaitForSingleObject.return_value = 0
        assert hidden_desktop._wait_for_the_run(object(), ceiling_s=180, pulse=PulseWatch(pulse)) == 0


def test_a_run_held_on_one_test_past_the_ceiling_is_ended_naming_that_test(tmp_path, made_up_time, capsys):
    pulse = tmp_path / "pulse"
    with _a_run_that_goes_on_to(["test_one", "test_two", *["test_held"] * 10], pulse, made_up_time,
                                seconds_each=60), \
         patch.object(hidden_desktop, "_kernel32"):
        code = hidden_desktop._wait_for_the_run(object(), ceiling_s=180, pulse=PulseWatch(pulse))

    assert code == hidden_desktop.WEDGED_EXIT_CODE
    assert "test_held" in capsys.readouterr().err


def test_a_pulse_names_a_test_before_the_test_can_stop_it(tmp_path):
    path = tmp_path / "pulse"
    pulse = Pulse(path, every_s=3600)
    try:
        pulse.on_test("the_test")

        assert path.read_text(encoding="utf-8").endswith("the_test")
    finally:
        pulse.stop()


def test_a_test_that_lets_go_in_time_meets_its_own_clock_before_the_pulse_is_called_stopped(pytestconfig):
    assert per_test_clock_s(pytestconfig.getini("addopts")) < hidden_desktop.STOPPED_AFTER_S


@pytest.mark.parametrize(("args", "base"), [
    (["-x", "--changed"], "origin/main"), (["--changed", "-x"], "origin/main"), (["-x", "--changed", "abc"], "abc")])
def test_a_stop_flag_beside_changed_still_runs_what_the_change_needs(args, base):
    seen = RunsSeen()
    with _runs_launched_into([], seen=seen):
        assert hidden_desktop.run_on_hidden_desktop(args) == 0

    assert seen.bases == [base]


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 desktops and jobs")
def test_a_stop_flag_before_repeat_changed_still_runs_the_files_changed_since_its_base():
    launched: list[tuple[str, str]] = []
    seen = RunsSeen()
    with _runs_launched_into(launched, changed_files=["tests/integration/test_a.py"], seen=seen):
        hidden_desktop.run_on_hidden_desktop(["-x", "--repeat-changed", "abc"])

    assert seen.bases == ["abc"]
    assert len(launched) == 1


def test_a_mode_flag_after_other_arguments_is_refused_without_joining_the_line():
    seen = RunsSeen()
    with _runs_launched_into([], seen=seen):
        code = hidden_desktop.run_on_hidden_desktop(["-k", "test_x", "--changed"])

    assert code == hidden_desktop.REFUSED_EXIT_CODE
    assert seen.places == []


def test_asking_for_help_prints_the_usage_without_joining_the_line(capsys):
    seen = RunsSeen()
    with _runs_launched_into([], seen=seen):
        code = hidden_desktop.run_on_hidden_desktop(["--help"])

    assert code == 0
    assert seen.places == []
    assert "--repeat-changed" in capsys.readouterr().out


def test_help_names_every_way_to_run(capsys):
    assert hidden_desktop.run_on_hidden_desktop([hidden_desktop.HELP_FLAG]) == 0

    said = capsys.readouterr().out
    assert hidden_desktop.CHANGED_FLAG in said
    assert hidden_desktop.REPEAT_CHANGED_FLAG in said


def test_a_run_given_the_machine_waits_while_a_production_funestra_plays_and_says_so_once():
    answers, said = [True, True, False], []

    hidden_desktop.wait_while_a_funestra_plays(
        is_live=lambda: answers.pop(0), say=lambda: said.append(True),
        wait=lambda done, interval: wait_until(done, interval=interval, sleep=lambda _s: None))

    assert (said, answers) == ([True], [])


def test_a_run_given_the_machine_with_no_funestra_playing_goes_at_once():
    said = []

    hidden_desktop.wait_while_a_funestra_plays(is_live=lambda: False, wait=lambda *a, **k: said.append("waited"),
                                               say=lambda: said.append("said"))

    assert said == []
