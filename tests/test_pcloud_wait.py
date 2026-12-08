from pathlib import Path

from fun_time.overlay_progress import STARTUP_PHASES, WAITING_FOR_PCLOUD
from fun_time.pcloud_wait import wait_for_pcloud


class _Progress:
    def __init__(self, *, cancelled_after_checks: int | None = None) -> None:
        self.announced: list[str] = []
        self._checks = 0
        self._cancelled_after = cancelled_after_checks

    def announce(self, phase: str) -> None:
        self.announced.append(phase)

    @property
    def cancelled(self) -> bool:
        self._checks += 1
        return self._cancelled_after is not None and self._checks > self._cancelled_after


class _DriveComingUp:
    def __init__(self, drive: Path, *, after_sleeps: int) -> None:
        self._drive = drive
        self._left = after_sleeps
        self.sleeps = 0

    def __call__(self, _seconds: float) -> None:
        self.sleeps += 1
        self._left -= 1
        if self._left == 0:
            self._drive.mkdir()


def _never_sleeps(_seconds: float) -> None:
    raise AssertionError("waited when nothing was missing")


def test_waiting_for_pcloud_is_a_step_of_the_loading_screen():
    assert WAITING_FOR_PCLOUD in STARTUP_PHASES
    assert WAITING_FOR_PCLOUD.message == "Waiting for pCloud..."


def test_carries_on_at_once_when_every_folder_is_there(tmp_path: Path):
    progress = _Progress()

    assert wait_for_pcloud([tmp_path], progress, log=lambda *_: None,
                           drive=tmp_path / "no_drive", sleep=_never_sleeps)
    assert progress.announced == []


def test_carries_on_at_once_when_the_drive_answers_though_a_folder_is_missing(tmp_path: Path):
    progress = _Progress()

    assert wait_for_pcloud([tmp_path / "gone"], progress, log=lambda *_: None,
                           drive=tmp_path, sleep=_never_sleeps)
    assert progress.announced == []


def test_shows_the_step_and_waits_until_the_drive_answers(tmp_path: Path):
    drive = tmp_path / "P"
    progress = _Progress()
    coming_up = _DriveComingUp(drive, after_sleeps=3)

    assert wait_for_pcloud([drive / "videos"], progress, log=lambda *_: None,
                           drive=drive, sleep=coming_up)
    assert progress.announced == [WAITING_FOR_PCLOUD.key]
    assert coming_up.sleeps == 3


def test_a_cancel_on_the_loading_screen_ends_the_wait(tmp_path: Path):
    drive = tmp_path / "P"
    progress = _Progress(cancelled_after_checks=2)
    coming_up = _DriveComingUp(drive, after_sleeps=100)

    assert not wait_for_pcloud([drive / "videos"], progress, log=lambda *_: None,
                               drive=drive, sleep=coming_up)
    assert coming_up.sleeps == 2
