from __future__ import annotations

from pathlib import Path

from funestra.first_frames import first_frame_of, middle_frame_of

from fun_time.nav_map_thumbnails import (
    NavMapLibrary,
    NavMapThumbnails,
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
        thumbnail = folder / f"{video.stem}.png"
        folder.mkdir(parents=True, exist_ok=True)
        thumbnail.write_bytes(b"png")
        return thumbnail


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


def _thumbnails(tmp_path: Path) -> tuple[NavMapThumbnails, _Maker, OnThisThread]:
    maker, reader = _Maker(), OnThisThread()
    return NavMapThumbnails(tmp_path / "thumbnails", make=maker, start=reader), maker, reader


def test_a_video_has_no_thumbnail_until_its_first_frame_has_been_read_off_the_loop(tmp_path):
    thumbnails, _maker, reader = _thumbnails(tmp_path)
    video = tmp_path / "made up.mp4"

    before = thumbnails.thumbnail_of(video)
    reader.run()

    assert before == ""
    assert thumbnails.thumbnail_of(video) == str(tmp_path / "thumbnails" / "made up.png")


def test_a_video_asked_for_on_every_pass_is_read_once(tmp_path):
    thumbnails, maker, reader = _thumbnails(tmp_path)
    video = tmp_path / "made up.mp4"

    for _pass in range(5):
        thumbnails.thumbnail_of(video)
    reader.run()
    thumbnails.thumbnail_of(video)

    assert maker.made == [video]


def test_a_video_with_no_first_frame_stays_without_a_thumbnail_and_is_not_read_again(tmp_path):
    thumbnails, maker, reader = _thumbnails(tmp_path)
    video = tmp_path / "unplayable.mp4"

    thumbnails.thumbnail_of(video)
    reader.run()
    thumbnails.thumbnail_of(video)
    reader.run()

    assert (thumbnails.thumbnail_of(video), maker.made) == ("", [video])


def test_one_reader_works_through_every_video_asked_for_while_it_reads(tmp_path):
    thumbnails, maker, reader = _thumbnails(tmp_path)

    thumbnails.thumbnail_of(tmp_path / "one.mp4")
    thumbnails.thumbnail_of(tmp_path / "two.mp4")
    reader.run()

    assert (reader.started, len(maker.made)) == (1, 2)


def test_a_reader_that_has_finished_is_started_again_for_the_next_video(tmp_path):
    thumbnails, _maker, reader = _thumbnails(tmp_path)
    thumbnails.thumbnail_of(tmp_path / "one.mp4")
    reader.run()

    thumbnails.thumbnail_of(tmp_path / "two.mp4")

    assert reader.started == 2


def test_thumbnails_made_on_an_earlier_run_are_all_kept(tmp_path):
    folder = tmp_path / "thumbnails"
    folder.mkdir()
    for index in range(2003):
        (folder / f"{index:05}.png").write_bytes(b"png")

    NavMapThumbnails(folder, make=_Maker(), start=OnThisThread())

    assert len(list(folder.iterdir())) == 2003


def test_every_video_of_the_library_gets_its_thumbnail_made_ahead_behind_what_is_on_screen(tmp_path):
    maker, reader = _Maker(), OnThisThread()
    library = [tmp_path / "one.mp4", tmp_path / "two.mp4"]
    thumbnails = NavMapThumbnails(tmp_path / "thumbnails", make=maker, start=reader,
                              library=lambda: library)

    thumbnails.thumbnail_of(tmp_path / "on screen.mp4")
    reader.run()

    assert maker.made == [tmp_path / "on screen.mp4", *library]
    assert thumbnails.thumbnail_of(library[1]) == str(tmp_path / "thumbnails" / "two.png")
    assert reader.started == 1


def test_the_library_ahead_is_every_video_under_a_folder_and_nothing_else(tmp_path):
    (tmp_path / "deeper").mkdir()
    for name in ("one.mp4", "deeper/two.mkv", "notes.txt", "deeper/cover.png"):
        (tmp_path / name).write_bytes(b"made up")

    assert sorted(videos_under(tmp_path)) == [tmp_path / "deeper" / "two.mkv", tmp_path / "one.mp4"]


def test_a_missing_folder_has_no_videos(tmp_path):
    assert list(videos_under(tmp_path / "not there")) == []


def test_the_nav_map_keeps_its_thumbnails_in_fun_times_own_folder_of_the_library(monkeypatch):
    monkeypatch.setenv("HAGLIO_SETTINGS", "example")

    library = the_nav_map_library()

    assert library.thumbnails_dir == Path("C:/path/to/library-root/app_data/fun_time/nav_map_thumbnails")


def test_the_nav_map_reads_ahead_through_the_videos_and_flicks_kino_and_genau_play(monkeypatch):
    monkeypatch.setenv("HAGLIO_SETTINGS", "example")

    library = the_nav_map_library()

    root = Path("C:/path/to/library-root/items")
    assert (library.kino_folders, library.genau_folders) == (
        (root / "enhanced/videos", root / "originals/videos"),
        (root / "enhanced/flicks", root / "originals/flicks"))


def test_kino_takes_its_thumbnails_from_the_middle_of_a_video_and_genau_from_the_start(tmp_path):
    for folder, name in (("kino", "full.mp4"), ("genau", "loop clip.mp4")):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / name).write_bytes(b"made up")
    reader, grabbed = OnThisThread(), []

    def make(video, folder, *, height, grab):
        grabbed.append((video.name, grab))

    kinos, genaus = NavMapLibrary(tmp_path / "thumbnails", (tmp_path / "kino",),
                                   (tmp_path / "genau",)).thumbnails(make=make, start=reader)
    reader.run()

    assert sorted(grabbed, key=str) == sorted([("full.mp4", middle_frame_of),
                                               ("loop clip.mp4", first_frame_of)], key=str)
    assert isinstance(kinos, NavMapThumbnails)
    assert isinstance(genaus, NavMapThumbnails)

