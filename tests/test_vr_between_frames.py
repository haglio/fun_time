from __future__ import annotations

import pytest

from fun_time_vr.between_frames import BetweenFrames


def _is_open(between_frames: BetweenFrames) -> bool:
    return between_frames.wait_for_an_opening(longest_s=0.0)


def test_work_beside_the_frame_loop_waits_while_a_frame_is_drawn_and_goes_on_after_it():
    between_frames = BetweenFrames()
    before = _is_open(between_frames)

    with between_frames.drawing():
        during = _is_open(between_frames)

    assert (before, during, _is_open(between_frames)) == (True, False, True)


def test_a_frame_that_fails_holds_nothing_up_after_it():
    between_frames = BetweenFrames()

    with pytest.raises(RuntimeError), between_frames.drawing():
        raise RuntimeError("the graphics driver went away")

    assert _is_open(between_frames)
