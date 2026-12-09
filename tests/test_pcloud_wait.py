from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fun_time import orchestrator
from fun_time.overlay_progress import STARTING_PCLOUD, STARTUP_PHASES


class _Progress:
    def __init__(self, *, cancelled: bool = False) -> None:
        self.announced: list[str] = []
        self.cancelled = cancelled

    def announce(self, phase: str) -> None:
        self.announced.append(phase)


def test_starting_pcloud_is_a_step_of_the_loading_screen():
    assert STARTING_PCLOUD in STARTUP_PHASES
    assert STARTING_PCLOUD.message == "Starting pCloud..."


def _a_start(bring_up):
    progress = _Progress()
    with patch.object(orchestrator, "the_library_folders", return_value=[]), \
            patch.object(orchestrator, "require_the_library_folders"), \
            patch.object(orchestrator, "bring_up_pcloud", side_effect=bring_up):
        ended = orchestrator.end_unless_the_library_answers(
            SimpleNamespace(), progress, log=MagicMock(), uncover=MagicMock())
    return ended, progress


def test_the_loading_screen_says_so_while_pcloud_is_being_started():
    def starting(folders, *, on_starting, log, canceled):
        on_starting()
        return True

    ended, progress = _a_start(starting)

    assert ended is None
    assert progress.announced == [STARTING_PCLOUD.key]


def test_folders_that_answer_add_no_step():
    ended, progress = _a_start(lambda folders, **_: True)

    assert ended is None
    assert progress.announced == []


def test_the_wait_ends_when_the_loading_screen_is_canceled():
    seen: list[bool] = []

    def waiting(folders, *, on_starting, log, canceled):
        seen.append(canceled())
        return False

    progress = _Progress(cancelled=True)
    with patch.object(orchestrator, "the_library_folders", return_value=[]), \
            patch.object(orchestrator, "bring_up_pcloud", side_effect=waiting):
        ended = orchestrator.end_unless_the_library_answers(
            SimpleNamespace(), progress, log=MagicMock(), uncover=MagicMock())

    assert ended == 0
    assert seen == [True]
