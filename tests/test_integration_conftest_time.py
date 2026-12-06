from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest
import pytest_timeout

from tests.integration import conftest as integration_conftest
from tests.integration import run_clock
from tests.integration.run_clock import RunClock, keep_time_by


class _Frozen:
    def __init__(self) -> None:
        self.at = 0.0

    def seconds(self) -> float:
        return self.at


@pytest.fixture
def frozen():
    clock = _Frozen()
    keep_time_by(clock)
    yield clock
    keep_time_by(run_clock.WALL)


def _settings(timeout: float) -> pytest_timeout.Settings:
    return pytest_timeout.Settings(timeout=timeout, method="thread", func_only=False,
                                   disable_debugger_detection=False)


def test_a_test_times_out_on_the_seconds_the_run_could_run(frozen, monkeypatch):
    timed_out = threading.Event()
    monkeypatch.setattr(integration_conftest, "_stop_the_test",
                        lambda _item, _settings, _thread: timed_out.set())
    item = SimpleNamespace()

    assert integration_conftest.pytest_timeout_set_timer(item, _settings(240.0)) is True
    try:
        assert not timed_out.wait(1.5)
        frozen.at = 240.0
        assert timed_out.wait(5.0)
    finally:
        item.cancel_timeout()


def _a_config(cleanups: list) -> SimpleNamespace:
    return SimpleNamespace(add_cleanup=cleanups.append, stash=pytest.Stash())


def test_a_run_on_the_hidden_desktop_keeps_time_by_a_clock_of_its_own(monkeypatch):
    cleanups = []
    monkeypatch.setattr(integration_conftest, "on_hidden_desktop", lambda: True)
    integration_conftest.pytest_configure(_a_config(cleanups))
    try:
        assert isinstance(run_clock._TheRun.clock, RunClock)
    finally:
        for cleanup in cleanups:
            cleanup()

    assert run_clock._TheRun.clock is run_clock.WALL


def test_a_run_says_how_much_of_its_time_it_could_run_before_its_process_is_ended(monkeypatch, capsys):
    cleanups = []
    monkeypatch.setattr(integration_conftest, "on_hidden_desktop", lambda: True)
    monkeypatch.setattr(integration_conftest, "clear_run_roots", lambda: None)
    config = _a_config(cleanups)
    integration_conftest.pytest_configure(config)
    try:
        integration_conftest.pytest_sessionfinish(SimpleNamespace(config=config), 0)
        said = capsys.readouterr().err
    finally:
        for cleanup in cleanups:
            cleanup()

    assert "[integration] the run could run for" in said


def test_a_run_off_the_hidden_desktop_keeps_the_walls_time(monkeypatch):
    monkeypatch.setattr(integration_conftest, "on_hidden_desktop", lambda: False)

    integration_conftest.pytest_configure(_a_config([]))

    assert run_clock._TheRun.clock is run_clock.WALL


class _TheTestThread:
    def __init__(self, item, settings, *, blocked_until: threading.Event | None = None) -> None:
        self.timer_set = threading.Event()
        self.stopped_with: list[integration_conftest.RanPastItsTimeLimit] = []
        self.done = threading.Event()
        self._item, self._settings, self._blocked_until = item, settings, blocked_until
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        try:
            integration_conftest.pytest_timeout_set_timer(self._item, self._settings)
            self.timer_set.set()
            if self._blocked_until is not None:
                self._blocked_until.wait()
            for _ in range(10**9):
                pass
        except integration_conftest.RanPastItsTimeLimit as stopped:
            self.stopped_with.append(stopped)
        finally:
            self.done.set()


def test_a_test_past_its_time_fails_with_a_message_and_the_run_goes_on(frozen, monkeypatch):
    ended_the_run = threading.Event()
    monkeypatch.setattr(integration_conftest.pytest_timeout, "timeout_timer",
                        lambda _item, _settings: ended_the_run.set())
    item = SimpleNamespace(nodeid="tests/integration/test_made_up.py::test_one")
    test = _TheTestThread(item, _settings(240.0))
    test.timer_set.wait()

    frozen.at = 240.0

    test.done.wait()
    item.cancel_timeout()
    [stopped] = test.stopped_with
    assert "test_made_up.py::test_one ran past its 240 s time limit" in str(stopped)
    assert not ended_the_run.is_set()


def test_a_test_that_cannot_be_stopped_still_ends_the_run(frozen, monkeypatch):
    ended_the_run = threading.Event()
    monkeypatch.setattr(integration_conftest.pytest_timeout, "timeout_timer",
                        lambda _item, _settings: ended_the_run.set())
    monkeypatch.setattr(integration_conftest, "SECONDS_A_STOPPED_TEST_HAS_TO_END", 0)
    stuck = threading.Event()
    item = SimpleNamespace(nodeid="tests/integration/test_made_up.py::test_two")
    test = _TheTestThread(item, _settings(240.0), blocked_until=stuck)
    test.timer_set.wait()

    frozen.at = 240.0

    ended_the_run.wait()
    stuck.set()
    test.done.wait()
    item.cancel_timeout()
