from __future__ import annotations

import pytest

from tests.integration.osr2_moves_heard import moves_heard_on_time


class _OnTime:
    def __init__(self, *, held_from: float = 0.0, held_until: float = 0.0,
                 slack: float = 0.0) -> None:
        self.slack_s = slack
        self._held = (held_from, held_until)

    def held_between(self, start: float, end: float) -> bool:
        began, ended = self._held
        return began < end and ended > start


_NEVER_HELD = _OnTime()


def test_a_move_heard_on_time_after_the_osr2_came_to_rest_is_judged_by_its_travel_over_its_interval():
    heard = [(0.0, "main", "L00000I100"), (1.0, "main", "L05000I250")]

    assert moves_heard_on_time(heard, _NEVER_HELD) == {
        "main": [pytest.approx(200, rel=0.01)]}


def test_the_first_move_heard_is_not_judged_since_nothing_says_where_the_osr2_stood():
    assert moves_heard_on_time(
        [(0.0, "main", "L09999I10")], _NEVER_HELD) == {}


def test_a_move_heard_while_the_osr2_was_still_on_its_way_is_judged_from_where_it_had_reached():
    heard = [(0.0, "main", "L00000I100"), (1.0, "main", "L05000I250"),
             (1.125, "main", "L00000I50")]

    assert moves_heard_on_time(heard, _NEVER_HELD) == {
        "main": [pytest.approx(200, rel=0.01), pytest.approx(500, rel=0.01)]}


def test_a_move_heard_before_the_osr2_was_ever_heard_to_come_to_rest_is_not_judged():
    heard = [(0.0, "main", "L00000I1000"), (0.1, "main", "L09000I50")]

    assert moves_heard_on_time(heard, _NEVER_HELD) == {}


def test_moves_heard_after_the_run_was_held_are_not_judged_until_the_osr2_is_heard_at_rest_again():
    heard = [(0.0, "main", "L00000I100"), (1.0, "main", "L05000I250"),
             (1.1, "main", "L09000I10"), (1.105, "main", "L00000I20"),
             (3.0, "main", "L04000I100")]

    assert moves_heard_on_time(heard, _OnTime(held_from=1.05, held_until=1.08)) == {
        "main": [pytest.approx(200, rel=0.01), pytest.approx(400, rel=0.01)]}


def test_a_move_heard_at_rest_just_after_the_run_was_held_is_not_judged_either():
    heard = [(0.0, "main", "L00000I100"), (1.0, "main", "L09000I10")]

    assert moves_heard_on_time(heard, _OnTime(held_from=0.5, held_until=0.6)) == {}


def test_a_move_is_judged_from_the_nearest_place_the_osr2_could_have_been_within_the_runs_slack():
    heard = [(0.0, "main", "L00000I100"), (1.0, "main", "L05000I250"),
             (1.24, "main", "L05000I5")]

    assert moves_heard_on_time(heard, _OnTime(slack=0.02)) == {
        "main": [pytest.approx(200, rel=0.01), 0.0]}
