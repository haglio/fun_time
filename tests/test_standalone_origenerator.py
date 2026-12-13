from __future__ import annotations

import pytest
from app_support import origenerator_handoff as handoff

from fun_time.standalone_origenerator import (
    OpenOrigenerator,
    claim_the_osr2,
    off_the_screen_for_this_start,
    the_open_origenerator,
)
from tests.git_checkouts import a_worktree_of


def _offer(checkout, *, starting=False):
    handoff.offer_this_process(checkout / "state", starting=starting)


def test_no_offer_is_no_open_app(tmp_path):
    assert the_open_origenerator(tmp_path) is None


def test_an_open_app_is_the_process_its_offer_names(tmp_path):
    _offer(tmp_path)

    assert the_open_origenerator(tmp_path) == OpenOrigenerator(
        handoff.this_process().pid, starting=False, place=tmp_path / "state")


def test_an_app_still_starting_says_so_in_its_offer(tmp_path):
    _offer(tmp_path, starting=True)

    assert the_open_origenerator(tmp_path).starting


def test_an_open_app_is_taken_over_through_the_checkout_its_offer_stood_in(tmp_path):
    _offer(tmp_path)

    assert the_open_origenerator(tmp_path).checkout == tmp_path


def test_a_hosted_worktree_finds_the_one_copy_its_library_allows(tmp_path):
    everyday = tmp_path / "origenerator"
    worktree = a_worktree_of(everyday, everyday / ".claude" / "worktrees" / "my-branch")
    _offer(everyday)

    assert the_open_origenerator(worktree) == OpenOrigenerator(
        handoff.this_process().pid, starting=False, place=everyday / "state")


def test_a_session_hosting_a_worktree_claims_the_osr2_in_its_primary_checkout_too(tmp_path):
    primary = tmp_path / "origenerator"
    worktree = a_worktree_of(primary, primary / ".claude" / "worktrees" / "my-branch")

    claim_the_osr2(worktree)

    assert [handoff.a_session_claims_the_osr2(checkout / "state")
            for checkout in (worktree, primary)] == [True, True]


@pytest.mark.parametrize("opens_fun_time", [True, False])
def test_only_a_start_that_opens_fun_time_sends_an_open_app_off_the_screen(tmp_path, opens_fun_time):
    started = off_the_screen_for_this_start(tmp_path, opens_fun_time=opens_fun_time)
    told = handoff.the_session_starting_in(tmp_path / "state")
    started.let_it_back()

    assert told == (handoff.this_process() if opens_fun_time else None)
    assert handoff.the_session_starting_in(tmp_path / "state") is None
