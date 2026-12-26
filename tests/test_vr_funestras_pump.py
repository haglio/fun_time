from __future__ import annotations

import logging
import threading

import pytest

from fun_time_vr.between_frames import BetweenFrames
from fun_time_vr.funestras import _close_channels, _pump_channels
from fun_time_vr.perf import FramePerf


class _Recorder(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@pytest.fixture
def recorded_funestra_log():
    logger = logging.getLogger("fun_time_vr.funestras")
    handler = _Recorder()
    before, logger.propagate = logger.propagate, False
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    yield handler
    logger.removeHandler(handler)
    logger.propagate = before


class _Unit:
    def __init__(self, raises=None, close_raises=None) -> None:
        self.turns = 0
        self.closed = 0
        self._raises = raises
        self._close_raises = close_raises

    def pump(self, _stop, _now) -> None:
        self.turns += 1
        fault = self._raises(self.turns) if self._raises else None
        if fault is not None:
            raise fault

    def close(self) -> None:
        self.closed += 1
        if self._close_raises is not None:
            raise self._close_raises


class _Stopper:
    def __init__(self, stop: threading.Event, turns: int) -> None:
        self._stop = stop
        self._turns = turns
        self.turns = 0

    def pump(self, _stop, _now) -> None:
        self.turns += 1
        if self.turns >= self._turns:
            self._stop.set()


def _run(units, *, turns):
    stop = threading.Event()
    _pump_channels([*units, _Stopper(stop, turns)], stop,
                   FramePerf(logger=logging.getLogger("fun_time_vr.funestras")),
                   between_frames=BetweenFrames())


class _AFrameAlwaysBeingDrawn:
    def __init__(self, journal: list, *, for_ms: float) -> None:
        self.t = 100.0
        self._journal = journal
        self._for_ms = for_ms

    def wait_for_an_opening(self) -> bool:
        self._journal.append("wait")
        self.t += self._for_ms / 1000
        return True

    def clock(self) -> float:
        return self.t


class _KeepsWhenItWasPumped(_Unit):
    def __init__(self, journal: list) -> None:
        super().__init__()
        self._journal = journal

    def pump(self, stop, now) -> None:
        super().pump(stop, now)
        self._journal.append(now)


def test_each_unit_waits_for_the_frame_being_drawn_before_its_own_turn():
    journal: list = []
    frame = _AFrameAlwaysBeingDrawn(journal, for_ms=10.0)
    stop = threading.Event()
    noted: list[tuple[str, float]] = []
    perf = FramePerf(logger=logging.getLogger("fun_time_vr.funestras"))
    perf.note = lambda stage, ms: noted.append((stage, ms))

    _pump_channels([_KeepsWhenItWasPumped(journal), _KeepsWhenItWasPumped(journal),
                    _Stopper(stop, 1)],
                   stop, perf, between_frames=frame, clock=frame.clock)

    assert journal == ["wait", pytest.approx(100.01), "wait", pytest.approx(100.02), "wait"]
    assert noted == [("pump", 0.0)], "the time a unit is held is not time it took"


class TestOneUnitsFaultIsNotTheOthers:
    def test_the_worker_whose_pumps_tick_the_osr2_outlives_a_units_fault(self, recorded_funestra_log):
        broken = _Unit(raises=lambda _turn: RuntimeError("channel is wedged"))
        healthy = _Unit()

        _run([broken, healthy], turns=4)

        assert broken.turns == 4, "the broken unit is tried again every turn"
        assert healthy.turns == 4, "and the one after it never missed a turn"
        assert [r.levelno for r in recorded_funestra_log.records] == [logging.ERROR]

    def test_repeats_are_counted_rather_than_traced_again(self, recorded_funestra_log):
        _run([_Unit(raises=lambda _turn: OSError(13, "Access is denied"))], turns=6)

        traced = [r for r in recorded_funestra_log.records if r.exc_info is not None]
        assert len(traced) == 1, "six identical faults, one traceback"

    def test_a_different_fault_gets_its_own_traceback(self, recorded_funestra_log):
        def two_kinds(turn):
            return OSError("gone") if turn <= 2 else ValueError("different")

        _run([_Unit(raises=two_kinds)], turns=5)

        traced = [r for r in recorded_funestra_log.records if r.exc_info is not None]
        assert len(traced) == 2

    def test_a_unit_that_comes_right_closes_its_run_out(self, recorded_funestra_log):
        def only_at_first(turn):
            return OSError("gone") if turn <= 3 else None

        _run([_Unit(raises=only_at_first)], turns=5)

        messages = [r.getMessage() for r in recorded_funestra_log.records]
        assert messages[0] == "_Unit.pump failed"
        assert messages[-1] == "...and 2 more _Unit.pump failures like it: gone"

    def test_the_fault_says_which_unit_it_was(self, recorded_funestra_log):
        class _Panel(_Unit):
            pass

        _run([_Panel(raises=lambda _turn: OSError("gone"))], turns=2)

        assert recorded_funestra_log.records[0].getMessage() == "_Panel.pump failed"

    def test_two_units_of_one_class_keep_their_own_runs(self, recorded_funestra_log):
        class _Side(_Unit):
            def __init__(self, screen_name, raises=None):
                super().__init__(raises)
                self.screen_name = screen_name

        broken = _Side("portrait", raises=lambda _turn: OSError("gone"))
        healthy = _Side("landscape")

        _run([broken, healthy], turns=4)

        traced = [r for r in recorded_funestra_log.records if r.exc_info is not None]
        assert len(traced) == 1
        assert traced[0].getMessage() == "_Side[portrait].pump failed"


class TestTheTeardownClosesTheWholeList:
    def test_a_unit_that_cannot_close_does_not_keep_the_others_open(
        self, recorded_funestra_log,
    ):
        broken = _Unit(close_raises=RuntimeError("mpv is already gone"))
        healthy = _Unit()

        _close_channels([broken, healthy])

        assert healthy.closed == 1, "the unit after the broken one was still closed"
        traced = [r for r in recorded_funestra_log.records if r.exc_info is not None]
        assert len(traced) == 1

    def test_the_one_the_hold_still_needs_is_left_open(self):
        loading_screen = _Unit()
        other = _Unit()

        _close_channels([other, loading_screen], keep=loading_screen)

        assert loading_screen.closed == 0
        assert other.closed == 1

    def test_everything_is_closed_when_nothing_is_kept(self):
        units = [_Unit(), _Unit(), _Unit()]

        _close_channels(units)

        assert [unit.closed for unit in units] == [1, 1, 1]
