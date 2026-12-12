from __future__ import annotations

import threading

from app_support.bell import LISTENERS_PER_PATH, bell_name

from fun_time.command_bell import wait_out_the_tick
from tests.ahk_script import function_source, script_text


class WoundClock:
    def __init__(self) -> None:
        self.now = 50.0

    def __call__(self) -> float:
        return self.now


class RingsThenFallsQuiet:
    def __init__(self, clock: WoundClock, rings: int) -> None:
        self._clock = clock
        self._rings = rings
        self.waits: list[float] = []

    def wait(self, timeout: float) -> bool:
        self.waits.append(round(timeout, 3))
        if self._rings:
            self._rings -= 1
            self._clock.now += 0.01
            return True
        self._clock.now += timeout
        return False


def test_a_command_written_between_ticks_is_answered_at_once_and_the_tick_still_waits_out():
    clock = WoundClock()
    bell = RingsThenFallsQuiet(clock, rings=2)
    answered: list[float] = []

    wait_out_the_tick(bell=bell, stop=threading.Event(), clock=clock,
                      answer=lambda: answered.append(round(clock.now, 3)), tick_s=0.05)

    assert (answered, bell.waits) == ([50.01, 50.02], [0.05, 0.04, 0.03])


def test_a_quiet_tick_answers_nothing_and_waits_once():
    clock = WoundClock()
    bell = RingsThenFallsQuiet(clock, rings=0)
    answered: list[float] = []

    wait_out_the_tick(bell=bell, stop=threading.Event(), clock=clock,
                      answer=lambda: answered.append(clock.now), tick_s=0.05)

    assert (answered, bell.waits) == ([], [0.05])


def test_a_loop_told_to_stop_waits_no_longer():
    clock = WoundClock()
    bell = RingsThenFallsQuiet(clock, rings=5)
    stop = threading.Event()
    stop.set()

    wait_out_the_tick(bell=bell, stop=stop, clock=clock, answer=lambda: None, tick_s=0.05)

    assert bell.waits == []


def test_the_hotkey_script_rings_the_bell_by_the_same_name_after_each_command_it_writes():
    queued = function_source("QueueCommand")
    appends = function_source("AppendCommand")
    rings = function_source("RingTheBellOf")
    names = function_source("BellNameOf")

    assert "AppendWithRetry" not in queued
    assert appends.index("AppendWithRetry") < appends.index("RingTheBellOf(path)")
    assert "BellNameOf(path, A_Index - 1)" in rings
    assert "loop LISTENERS_PER_PATH" in rings
    assert f"LISTENERS_PER_PATH := {LISTENERS_PER_PATH}" in script_text()
    assert r'"Local\Haglio_" . RegExReplace(StrLower(path), "[^a-z0-9]", "_")' in names
    assert 'name . "_" . listener' in names
    assert bell_name("C:/s/cmd.txt", 2).endswith("_2")


def test_the_hotkey_script_waits_on_the_bell_for_its_own_commands():
    script = script_text()

    assert 'CreateEventW", "Ptr", 0, "Int", 0, "Int", 0, "Str", BellNameOf(AHK_CMD_FILE)' in script
    assert "WaitForSingleObject" in function_source("ProcessAhkCommandWhenRung")
