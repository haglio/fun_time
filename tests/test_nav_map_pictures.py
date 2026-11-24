from __future__ import annotations

from pathlib import Path

from fun_time.nav_map_pictures import MOST_PICTURES_KEPT, NavMapPictures


class _Maker:
    def __init__(self) -> None:
        self.made: list[Path] = []

    def __call__(self, video: Path, folder: Path, *, height: int) -> Path | None:
        self.made.append(video)
        if video.stem == "unplayable":
            return None
        picture = folder / f"{video.stem}.png"
        folder.mkdir(parents=True, exist_ok=True)
        picture.write_bytes(b"png")
        return picture


class OnThisThread:
    def __init__(self) -> None:
        self.started = 0
        self.held: list = []

    def __call__(self, *, target, name=None) -> None:
        self.started += 1
        self.held.append(target)

    def run(self) -> None:
        while self.held:
            self.held.pop(0)()


def _pictures(tmp_path: Path) -> tuple[NavMapPictures, _Maker, OnThisThread]:
    maker, reader = _Maker(), OnThisThread()
    return NavMapPictures(tmp_path / "pictures", make=maker, start=reader), maker, reader


def test_a_video_has_no_picture_until_its_first_frame_has_been_read_off_the_loop(tmp_path):
    pictures, _maker, reader = _pictures(tmp_path)
    video = tmp_path / "made up.mp4"

    before = pictures.picture_of(video)
    reader.run()

    assert before == ""
    assert pictures.picture_of(video) == str(tmp_path / "pictures" / "made up.png")


def test_a_video_asked_for_on_every_pass_is_read_once(tmp_path):
    pictures, maker, reader = _pictures(tmp_path)
    video = tmp_path / "made up.mp4"

    for _pass in range(5):
        pictures.picture_of(video)
    reader.run()
    pictures.picture_of(video)

    assert maker.made == [video]


def test_a_video_with_no_first_frame_stays_without_a_picture_and_is_not_read_again(tmp_path):
    pictures, maker, reader = _pictures(tmp_path)
    video = tmp_path / "unplayable.mp4"

    pictures.picture_of(video)
    reader.run()
    pictures.picture_of(video)
    reader.run()

    assert (pictures.picture_of(video), maker.made) == ("", [video])


def test_one_reader_works_through_every_video_asked_for_while_it_reads(tmp_path):
    pictures, maker, reader = _pictures(tmp_path)

    pictures.picture_of(tmp_path / "one.mp4")
    pictures.picture_of(tmp_path / "two.mp4")
    reader.run()

    assert (reader.started, len(maker.made)) == (1, 2)


def test_a_reader_that_has_finished_is_started_again_for_the_next_video(tmp_path):
    pictures, _maker, reader = _pictures(tmp_path)
    pictures.picture_of(tmp_path / "one.mp4")
    reader.run()

    pictures.picture_of(tmp_path / "two.mp4")

    assert reader.started == 2


def test_the_folder_keeps_only_the_newest_pictures(tmp_path):
    folder = tmp_path / "pictures"
    folder.mkdir()
    for index in range(MOST_PICTURES_KEPT + 3):
        (folder / f"{index:05}.png").write_bytes(b"png")

    NavMapPictures(folder, make=_Maker(), start=OnThisThread())

    assert len(list(folder.iterdir())) == MOST_PICTURES_KEPT
