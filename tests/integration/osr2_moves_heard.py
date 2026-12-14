from __future__ import annotations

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
        held = heard_before is None or on_time.held_between(heard_before, at)
        known_since_rest = not held and (known_since_rest or at >= at_rest_from)
        if known_since_rest:
            could_stand = _heights_the_osr2_could_have_stood_between(
                osr2, max(heard_before, at - on_time.slack_s), at + on_time.slack_s)
        osr2.at(at).send(line.strip())
        if known_since_rest:
            speeds.setdefault(sender, []).append(_distance(could_stand, osr2.heading_to) / osr2.lasts_s)
        at_rest_from = at + osr2.lasts_s
        heard_before = at
    return speeds


def _heights_the_osr2_could_have_stood_between(osr2: FakeOsr2, earliest: float,
                                               latest: float) -> tuple[float, float]:
    lowest, highest = sorted(osr2.at(moment).height for moment in (earliest, latest))
    return lowest, highest


def _distance(could_stand: tuple[float, float], target: float) -> float:
    lowest, highest = could_stand
    return max(0.0, lowest - target, target - highest)
