from __future__ import annotations

from pathlib import Path

from funestra.first_frames import first_frame_of, middle_frame_of

from fun_time.nav_map_pictures import (
    NavMapLibrary,
    NavMapPictures,
    the_nav_map_library,
    videos_under,
)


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


def test_pictures_made_on_an_earlier_run_are_all_kept(tmp_path):
    folder = tmp_path / "pictures"
    folder.mkdir()
    for index in range(2003):
        (folder / f"{index:05}.png").write_bytes(b"png")

    NavMapPictures(folder, make=_Maker(), start=OnThisThread())

    assert len(list(folder.iterdir())) == 2003


def test_every_video_of_the_library_gets_its_picture_made_ahead_behind_what_is_on_screen(tmp_path):
    maker, reader = _Maker(), OnThisThread()
    library = [tmp_path / "one.mp4", tmp_path / "two.mp4"]
    pictures = NavMapPictures(tmp_path / "pictures", make=maker, start=reader,
                              library=lambda: library)

    pictures.picture_of(tmp_path / "on screen.mp4")
    reader.run()

    assert maker.made == [tmp_path / "on screen.mp4", *library]
    assert pictures.picture_of(library[1]) == str(tmp_path / "pictures" / "two.png")
    assert reader.started == 1


def test_the_library_ahead_is_every_video_under_a_folder_and_nothing_else(tmp_path):
    (tmp_path / "deeper").mkdir()
    for name in ("one.mp4", "deeper/two.mkv", "notes.txt", "deeper/cover.png"):
        (tmp_path / name).write_bytes(b"made up")

    assert sorted(videos_under(tmp_path)) == [tmp_path / "deeper" / "two.mkv", tmp_path / "one.mp4"]


def test_a_missing_folder_has_no_videos(tmp_path):
    assert list(videos_under(tmp_path / "not there")) == []


def test_the_nav_map_keeps_its_pictures_in_fun_times_own_folder_of_the_library(monkeypatch):
    monkeypatch.setenv("HAGLIO_SETTINGS", "example")

    library = the_nav_map_library()

    assert library.pictures_dir == Path("C:/path/to/library-root/app_data/fun_time/nav_map_pictures")
    assert library.kino_dir == Path("C:/path/to/library-root/videos/videos/kino")
    assert library.genau_dir == Path("C:/path/to/library-root/videos/videos/genau")


def test_kino_pictures_its_videos_from_the_middle_and_genau_its_own_from_the_start(tmp_path):
    for folder, name in (("kino", "full.mp4"), ("genau", "loop clip.mp4")):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / name).write_bytes(b"made up")
    reader, grabbed = OnThisThread(), []

    def make(video, folder, *, height, grab):
        grabbed.append((video.name, grab))

    kinos, genaus = NavMapLibrary(tmp_path / "pictures", tmp_path / "kino",
                                   tmp_path / "genau").pictures(make=make, start=reader)
    reader.run()

    assert sorted(grabbed, key=str) == sorted([("full.mp4", middle_frame_of),
                                               ("loop clip.mp4", first_frame_of)], key=str)
    assert isinstance(kinos, NavMapPictures)
    assert isinstance(genaus, NavMapPictures)

