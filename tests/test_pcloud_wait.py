from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app_support.pcloud.running import bring_up_pcloud
from app_support.testing import link_the_vr_videos_to_pcloud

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


def test_a_drive_that_answers_nothing_behind_a_link_inside_a_library_folder_has_pcloud_restarted_first(tmp_path: Path):
    link_the_vr_videos_to_pcloud(tmp_path)
    videos = tmp_path / "items/originals/videos"
    config = SimpleNamespace(paths=SimpleNamespace(
        main_funestra_library_dirs=[videos], flat_flicks_dirs=[], genau_sounds=videos))
    pcloud, progress = MagicMock(), _Progress()
    a_stuck_drive_then_one_that_answers = MagicMock(side_effect=[None, True])
    on_this_computer = partial(bring_up_pcloud, app=pcloud, drives=[tmp_path / "pcloud"],
                               look=a_stuck_drive_then_one_that_answers)

    with patch.object(orchestrator, "bring_up_pcloud", on_this_computer):
        ended = orchestrator.end_unless_the_library_answers(
            config, progress, log=MagicMock(), uncover=MagicMock())

    assert ended is None
    assert progress.announced == [STARTING_PCLOUD.key]
    pcloud.restart.assert_called_once_with()
