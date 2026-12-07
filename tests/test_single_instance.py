from __future__ import annotations

import ast
import threading
from pathlib import Path
from uuid import uuid4

from shared_ui.preview import Preview
from shared_ui.second_copy import END_OTHER_AND_RETRY
from shared_ui.testing import asked_to_end_the_other_copy

from fun_time import preview_marker, single_instance
from fun_time.project_paths import PROJECT_ICON
from fun_time.single_instance import (
    MUTEX_ORCHESTRATOR,
    claim_the_session,
    claim_the_session_or_end_the_other,
    end_the_other_copy_if_asked,
    let_the_session_go,
)
from tests.mutex_handles import (
    a_handle_windows_keeps_the_name_alive_for,
    close_the_handle,
)


class TestClaimingTheSession:
    def _a_name(self) -> str:
        return f"Local\\FunTimeTest.{uuid4().hex}"

    def test_a_name_nobody_holds_is_claimed(self):
        claimed = claim_the_session(self._a_name())

        assert claimed
        let_the_session_go(claimed)

    def test_a_name_a_live_session_holds_is_refused(self):
        name = self._a_name()
        first = claim_the_session(name)

        assert _claimed_from_a_thread_that_does_not_own_it(name) is None

        let_the_session_go(first)

    def test_windows_grants_a_held_name_again_to_the_thread_that_owns_it(self):
        name = self._a_name()
        first = claim_the_session(name)

        again = claim_the_session(name)

        assert again
        let_the_session_go(again)
        let_the_session_go(first)

    def test_the_name_is_free_again_once_that_session_lets_go(self):
        name = self._a_name()
        let_the_session_go(claim_the_session(name))

        second = claim_the_session(name)

        assert second
        let_the_session_go(second)

    def test_a_name_left_behind_by_a_session_nothing_is_playing_from_is_claimed(self):
        name = self._a_name()
        kept_alive = a_handle_windows_keeps_the_name_alive_for(name)

        claimed = claim_the_session(name)

        assert claimed
        let_the_session_go(claimed)
        close_the_handle(kept_alive)

    def test_a_claim_owns_the_name_once_so_one_let_go_frees_it(self):
        name = self._a_name()
        claimed = claim_the_session(name)
        kept_alive_by = a_handle_windows_keeps_the_name_alive_for(name)

        let_the_session_go(claimed)

        assert _claimed_from_a_thread_that_does_not_own_it(name) is not None
        close_the_handle(kept_alive_by)

    def test_letting_go_of_an_abandoned_name_releases_it_which_closing_alone_does_not(self):
        name = self._a_name()
        wedged = _abandoned_by_a_dead_owner(name)

        let_the_session_go(claim_the_session(name))

        assert _claimed_from_a_thread_that_does_not_own_it(name) is not None
        close_the_handle(wedged)

    def test_asking_after_an_abandoned_name_takes_it_until_it_is_let_go(self):
        name = self._a_name()
        wedged = _abandoned_by_a_dead_owner(name)

        asked = claim_the_session(name)

        assert asked
        assert _claimed_from_a_thread_that_does_not_own_it(name) is None
        let_the_session_go(asked)
        close_the_handle(wedged)


def _claimed_from_a_thread_that_does_not_own_it(name: str) -> int | None:
    answer: list[int | None] = []
    thread = threading.Thread(target=lambda: answer.append(claim_the_session(name)))
    thread.start()
    thread.join()
    let_the_session_go(answer[0])
    return answer[0]


def _abandoned_by_a_dead_owner(name: str) -> int:
    claimed: list[int | None] = []
    owner = threading.Thread(target=lambda: claimed.append(claim_the_session(name)))
    owner.start()
    owner.join()
    handle = claimed[0]
    assert handle, "the owner thread could not claim the name to abandon"
    return handle


def test_the_mutex_name_is_the_one_every_running_session_was_started_under():
    assert MUTEX_ORCHESTRATOR == "Global\\FunTime.Orchestrator"


class TestEndingTheOtherCopy:
    def test_it_asks_in_the_familys_yellow_triangle_window_under_fun_times_icon(self):
        with asked_to_end_the_other_copy(return_value=False) as asked:
            claimed = end_the_other_copy_if_asked(rf"Local\FunTimeTest.{uuid4().hex}", "Some message")

        (title, text), how = asked.call_args
        assert (title, text, how["action"], how["icon"]) == ("Fun Time", "Some message", END_OTHER_AND_RETRY,
                                                             PROJECT_ICON)
        assert claimed is None

    def test_a_session_alone_is_never_asked(self):
        asked, before = [], []

        claimed = claim_the_session_or_end_the_other("the name", "Some message", log=lambda _said: None,
                                                     before_asking=lambda: before.append(True),
                                                     claim=lambda _name: 42,
                                                     ask=lambda *question: asked.append(question))

        assert (claimed, asked, before) == (42, [], [])

    def test_a_second_copy_lets_the_launcher_go_then_asks_with_its_own_words(self):
        steps = []

        claimed = claim_the_session_or_end_the_other(
            "the name", "Some message", log=steps.append,
            before_asking=lambda: steps.append("launcher told"), claim=lambda _name: None,
            ask=lambda name, said: steps.append((name, said)) or 7)

        assert claimed == 7
        assert steps == ["Another copy of Fun Time is already running", "launcher told", ("the name", "Some message"),
                         "Ended the other copy of Fun Time; starting in its place"]

    def test_a_second_copy_told_to_leave_the_other_running_says_so_and_claims_nothing(self):
        logged = []

        claimed = claim_the_session_or_end_the_other("the name", "Some message", log=logged.append,
                                                     before_asking=lambda: None, claim=lambda _name: None,
                                                     ask=lambda _name, _said: None)

        assert claimed is None
        assert logged[-1] == "Left the other copy of Fun Time running; exiting"

    def test_asking_whether_it_is_alone_does_not_drag_in_qt(self):
        module = ast.parse(Path(single_instance.__file__).read_text(encoding="utf-8"))
        at_the_top = [
            name
            for node in module.body
            if isinstance(node, (ast.Import, ast.ImportFrom))
            for name in ([node.module] if isinstance(node, ast.ImportFrom)
                         else [alias.name for alias in node.names])
        ]

        assert not [name for name in at_the_top if name and name.startswith("shared_ui")]


def test_a_branch_sessions_question_is_marked_as_the_preview(monkeypatch, tmp_path):
    monkeypatch.setenv(preview_marker.FLAG, "1")
    monkeypatch.setattr(preview_marker, "preview_of", lambda checkout: Preview(feature="the new crossing"))
    monkeypatch.setattr(preview_marker, "INKED_ICON_FOLDER", tmp_path)
    with asked_to_end_the_other_copy(return_value=False) as asked:
        end_the_other_copy_if_asked(rf"Local\FunTimeTest.{uuid4().hex}", "Some message")

    assert asked.call_args.args[0] == "Fun Time — preview of the new crossing"
    assert asked.call_args.kwargs["icon"].parent == tmp_path
