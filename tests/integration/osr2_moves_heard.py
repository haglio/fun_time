from __future__ import annotations

from funestra.tcode import POSITION_MAX
from funestra.testing import FakeOsr2

from .run_clock import OnTimeClock

HeardLine = tuple[float, str, str]


def moves_heard_on_time(heard: list[HeardLine], on_time: OnTimeClock) -> dict[str, list[float]]:
    osr2 = FakeOsr2()
    speeds: dict[str, list[float]] = {}
    known_since_rest = False
    at_rest_from = float("inf")
    heard_before: float | None = None
    for at, sender, line in heard:
        command = line.strip()
        held = heard_before is None or on_time.held_between(heard_before, at)
        known_since_rest = not held and (known_since_rest or at >= at_rest_from)
        if known_since_rest:
            nearest = _nearest_the_osr2_could_have_stood(
                osr2, _target(command), max(heard_before, at - on_time.slack_s), at + on_time.slack_s)
            speeds.setdefault(sender, []).append(nearest / _interval_s(command))
        osr2.at(at).send(command)
        at_rest_from = at + _interval_s(command)
        heard_before = at
    return speeds


def _nearest_the_osr2_could_have_stood(osr2: FakeOsr2, target: float,
                                       earliest: float, latest: float) -> float:
    lowest, highest = sorted(osr2.at(moment).height for moment in (earliest, latest))
    return max(0.0, lowest - target, target - highest)


def _target(command: str) -> float:
    return int(command.removeprefix("L0").split("I")[0]) * 100 / POSITION_MAX


def _interval_s(command: str) -> float:
    return max(1, int(command.split("I")[1])) / 1000
