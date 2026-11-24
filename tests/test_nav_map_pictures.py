from __future__ import annotations

from pathlib import Path

from fun_time.nav_map_pictures import MOST_PICTURES_KEPT, NavMapPictures


class _ByHand:
    def __init__(self) -> None:
        self.jobs: list = []

    def __call__(self, *, target, name=None) -> None:
        self.jobs.append(target)

    def run_one_pass(self, pictures: NavMapPictures) -> None:
        pictures.make_what_was_asked_for()


def _pictures(tmp_path: Path, made: list[Path]) -> tuple[NavMapPictures, _ByHand]:
    def make(video: Path, folder: Path, *, height: int) -> Path | None:
        made.append(video)
        if video.stem == "unplayable":
            return None
        picture = folder / f"{video.stem}.png"
        folder.mkdir(parents=True, exist_ok=True)
        picture.write_bytes(b"png")
        return picture

    worker = _ByHand()
    return NavMapPictures(tmp_path / "pictures", make=make, start=worker), worker


def test_a_video_has_no_picture_until_its_first_frame_has_been_read_off_the_loop(tmp_path):
    made: list[Path] = []
    pictures, worker = _pictures(tmp_path, made)
    video = tmp_path / "made up.mp4"

    before = pictures.picture_of(video)
    worker.run_one_pass(pictures)

    assert (before, made) == ("", [video])
    assert pictures.picture_of(video) == str(tmp_path / "pictures" / "made up.png")


def test_a_video_asked_for_on_every_pass_is_read_once(tmp_path):
    made: list[Path] = []
    pictures, worker = _pictures(tmp_path, made)
    video = tmp_path / "made up.mp4"

    for _pass in range(5):
        pictures.picture_of(video)
    worker.run_one_pass(pictures)
    pictures.picture_of(video)

    assert made == [video]


def test_a_video_with_no_first_frame_stays_without_a_picture_and_is_not_read_again(tmp_path):
    made: list[Path] = []
    pictures, worker = _pictures(tmp_path, made)
    video = tmp_path / "unplayable.mp4"

    pictures.picture_of(video)
    worker.run_one_pass(pictures)
    pictures.picture_of(video)
    worker.run_one_pass(pictures)

    assert (pictures.picture_of(video), made) == ("", [video])


def test_one_reader_works_through_every_video_asked_for(tmp_path):
    pictures, worker = _pictures(tmp_path, [])

    pictures.picture_of(tmp_path / "one.mp4")
    pictures.picture_of(tmp_path / "two.mp4")

    assert len(worker.jobs) == 1


def test_the_folder_keeps_only_the_newest_pictures(tmp_path):
    folder = tmp_path / "pictures"
    folder.mkdir()
    for index in range(MOST_PICTURES_KEPT + 3):
        (folder / f"{index:05}.png").write_bytes(b"png")

    NavMapPictures(folder, make=lambda *_a, **_k: None, start=_ByHand())

    assert len(list(folder.iterdir())) == MOST_PICTURES_KEPT
