from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from app_support import haglio_settings, kino_folder

from fun_time.gallery import (
    CONTRACT_FILE,
    Gallery,
    GalleryFlips,
    GalleryKeptOffTheLoop,
    ai_videos_of_the_library,
    favorite_in_the_gallery,
    gallery_database_in,
    the_librarys_gallery,
    the_librarys_origenerator,
    what_fun_time_reads,
)
from tests.disk_looks import DiskLooks
from tests.made_up_gallery import (
    DATABASE,
    a_row,
    a_video_from_a_start_image,
    made_up_gallery,
    made_up_origenerator,
)
from tests.made_up_genau import the_library_is_reorganized


def _kino_copy(tmp_path: Path, name: str) -> Path:
    return tmp_path / "kino" / "2D" / "AI" / "portrait" / "made up site" / name


def test_a_video_is_known_by_the_row_that_made_it(tmp_path):
    gallery = Gallery.read(made_up_gallery(
        tmp_path, a_row("gen-1", "alpha_00007_.mp4", favorite=1, web_url="https://example.com/a",
                        params={"positive_prompt": "made up words", "model": "Made Up"}),
        a_row("gen-2", "beta_00007_.mp4", favorite=0)))

    favorite = _kino_copy(tmp_path, "alpha_00007__topaz.mp4")
    assert gallery.is_favorite(favorite)
    assert gallery.page_of(favorite) == "https://example.com/a"
    assert {key: gallery.record_of(favorite)["video"][key] for key in ("prompt", "model")} == {
        "prompt": "made up words", "model": "Made Up"}
    assert not gallery.is_favorite(_kino_copy(tmp_path, "beta_00007__topaz.mp4"))


def test_a_gallery_kept_off_the_loop_answers_from_its_last_look_and_rereads_only_a_changed_one(
        tmp_path):
    database = made_up_gallery(
        tmp_path, a_row("gen-1", "alpha_00007_.mp4", web_url="https://example.com/a"))
    reads, stamp = [], [1.0]
    kept = GalleryKeptOffTheLoop(database, read=lambda path: reads.append(path) or Gallery.read(path),
                                 changed_at=lambda _path: stamp[0],
                                 what_it_reads=lambda _path: stamp[0])

    kept.look()
    kept.look()
    page = kept.latest().page_of(_kino_copy(tmp_path, "alpha_00007__topaz.mp4"))
    stamp[0] = 2.0
    kept.look()

    assert (page, reads) == ("https://example.com/a", [database, database])


def test_a_write_that_leaves_what_fun_time_reads_alone_is_not_read_again(tmp_path):
    database = made_up_gallery(tmp_path, a_row("gen-1", "alpha_00007_.mp4"))
    reads, stamp = [], [1.0]
    kept = GalleryKeptOffTheLoop(database, read=lambda path: reads.append(path) or Gallery.read(path),
                                 changed_at=lambda _path: stamp[0])
    kept.look()

    for written_at in (2.0, 3.0, 4.0):
        stamp[0] = written_at
        kept.look()

    assert reads == [database]


@pytest.mark.parametrize("change", [
    "UPDATE generations SET favorite = 1",
    "UPDATE generations SET web_url = 'https://example.com/b'",
    "UPDATE generations SET watch_locks = 2",
    "INSERT INTO generations (prompt_id, output_files) VALUES ('gen-2', '[]')",
])
def test_a_change_to_what_fun_time_reads_is_seen_without_reading_every_row(tmp_path, change):
    database = made_up_gallery(tmp_path, a_row("gen-1", "alpha_00007_.mp4", favorite=0,
                                               watch_locks=1))
    before = what_fun_time_reads(database)

    connection = sqlite3.connect(database)
    connection.execute(change)
    connection.commit()
    connection.close()

    assert what_fun_time_reads(database) != before


def test_a_gallery_kept_off_the_loop_reads_it_at_once_when_asked_before_its_first_look(tmp_path):
    database = made_up_gallery(tmp_path, a_row("gen-1", "alpha_00007_.mp4", favorite=1))
    kept = GalleryKeptOffTheLoop(database, changed_at=lambda _path: 1.0)

    assert kept.latest().is_favorite(_kino_copy(tmp_path, "alpha_00007__topaz.mp4"))


def test_a_video_no_row_made_is_no_favorite_with_no_page_or_prompt(tmp_path):
    gallery = Gallery.read(made_up_gallery(tmp_path, a_row("gen-1", "alpha_00007_.mp4", favorite=1)))

    stranger = _kino_copy(tmp_path, "gamma_00001__topaz.mp4")
    assert (gallery.is_favorite(stranger), gallery.page_of(stranger), gallery.record_of(stranger)) \
        == (False, "", {})


def test_a_row_counts_what_was_watched_of_its_video(tmp_path):
    gallery = Gallery.read(made_up_gallery(
        tmp_path, a_row("gen-1", "alpha_00007_.mp4", watch_completions=3, watch_locks=1),
        a_row("gen-2", "beta_00007_.mp4")))

    watched = gallery.record_of(_kino_copy(tmp_path, "alpha_00007__topaz.mp4"))["watch"]
    assert {field: watched[field] for field in ("completions", "skips", "locks")} == {
        "completions": 3, "skips": 0, "locks": 1}


def test_an_ai_video_made_from_a_start_image_carries_that_images_record(tmp_path):
    rows = a_video_from_a_start_image(
        "alpha_00007_.mp4", "frame one.png", video={"positive_prompt": "made up motion"},
        image={"positive_prompt": "made up still", "negative_prompt": "made up not",
               "seed": 42}, recipe_category="Made Up Act", shape="portrait")
    gallery = Gallery.read(made_up_gallery(tmp_path, *rows))

    record = gallery.record_of(_kino_copy(tmp_path, "alpha_00007__topaz.mp4"))

    assert record["source_image"] == {"positive_prompt": "made up still",
                                      "negative_prompt": "made up not", "seed": 42}
    assert (record["video"]["prompt"], record["video"]["action"], record["video"]["orientation"]) \
        == ("made up motion", "Made Up Act", "portrait")


def test_an_older_gallery_without_the_optional_columns_still_reads(tmp_path):
    db_path = tmp_path / "older.db"
    connection = sqlite3.connect(db_path)
    connection.execute("CREATE TABLE generations (prompt_id, output_files, positive_prompt, seed)")
    connection.execute("INSERT INTO generations VALUES (?, ?, ?, ?)",
                       ("gen-1", json.dumps([{"filename": "alpha_00007_.mp4"}]), "words", 7))
    connection.commit()
    connection.close()

    assert not Gallery.read(db_path).is_favorite(_kino_copy(tmp_path, "alpha_00007_.mp4"))


def test_no_gallery_or_a_missing_one_knows_no_video(tmp_path):
    for gallery in (Gallery.read(None), Gallery.read(tmp_path / "nowhere.db")):
        assert not gallery.is_favorite(_kino_copy(tmp_path, "alpha_00007_.mp4"))


def _settings_with_projects_in(tmp_path: Path, monkeypatch) -> Path:
    projects = tmp_path / "projects"
    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps({**haglio_settings.load(), "project_roots": [str(projects)]}),
                        encoding="utf-8")
    monkeypatch.setenv(haglio_settings.SETTINGS_ENV, str(settings))
    return projects


def test_the_librarys_origenerator_is_the_one_in_the_haglio_projects(tmp_path, monkeypatch):
    projects = _settings_with_projects_in(tmp_path, monkeypatch)
    (projects / "origenerator").mkdir(parents=True)

    assert the_librarys_origenerator() == projects / "origenerator"


def test_the_gallery_is_where_its_origenerator_says_it_keeps_it(tmp_path):
    checkout = made_up_origenerator(tmp_path)

    assert gallery_database_in(checkout) == checkout / DATABASE


def test_an_origenerator_that_publishes_no_gallery_has_none(tmp_path):
    (tmp_path / "bare").mkdir()
    (tmp_path / "odd").mkdir()
    (tmp_path / "odd" / CONTRACT_FILE).write_text("[]", encoding="utf-8")

    assert [gallery_database_in(place) for place in (None, tmp_path / "bare", tmp_path / "odd")] == [
        None, None, None]


def test_a_favorite_is_asked_of_the_command_origenerator_publishes_for_it(tmp_path):
    checkout = made_up_origenerator(tmp_path)
    started = []

    favorite_in_the_gallery(tmp_path / "scene one.mp4", checkout,
                            popen=lambda argv, **kwargs: started.append((argv, kwargs["cwd"])))

    assert started == [([str(checkout / ".venv/Scripts/python.exe"), "-m",
                         "origenerator.ai_video_records", "favorite", "--video",
                         str(tmp_path / "scene one.mp4"), "--on"], str(checkout))]


def test_no_favorite_is_asked_of_an_origenerator_that_publishes_no_way_to_record_one(tmp_path):
    started = []
    (tmp_path / "bare").mkdir()

    for checkout in (None, tmp_path / "bare"):
        favorite_in_the_gallery(tmp_path / "scene one.mp4", checkout,
                                popen=lambda *args, **kwargs: started.append(args))

    assert started == []


def test_the_librarys_ai_videos_are_the_ones_in_kinos_and_genaus_ai_folders(genaus_folder):
    kino = kino_folder.kino_dir()
    wanted = [kino_folder.upscales_in(kino) / "portrait" / "made up site" / "scene one.mp4",
              genaus_folder / "flicks" / "2D" / "AI" / "scene two.mp4"]
    unwanted = [kino / "2D" / "non_AI" / "scene three.mp4",
                genaus_folder / "flicks" / "2D" / "non_AI" / "scene four.mp4",
                genaus_folder / "flicks" / "VR" / "scene five.mp4",
                genaus_folder / "flicks" / "2D" / "AI" / "scene six.partial.mp4",
                genaus_folder / "flicks" / "2D" / "AI" / "scene two [conflicted 2].mp4",
                genaus_folder / "flicks" / "2D" / "AI" / "notes.txt"]
    for video in (*wanted, *unwanted):
        video.parent.mkdir(parents=True, exist_ok=True)
        video.write_bytes(b"")

    assert sorted(ai_videos_of_the_library()) == sorted(wanted)


def test_a_reorganized_librarys_ai_videos_are_the_enhanced_and_original_items_a_model_made(
        tmp_path, monkeypatch):
    items = the_library_is_reorganized(monkeypatch, tmp_path / "library") / "items"
    made_by_a_model = "2D/portrait/AI/origenerator/A_Workflow"
    wanted = [items / "enhanced/videos" / made_by_a_model / "scene one.mp4",
              items / "originals/videos" / made_by_a_model / "scene two.mp4",
              items / "originals/flicks" / made_by_a_model / "scene three.mp4"]
    unwanted = [items / "originals/videos/2D/landscape/non_AI/full/other/scene four.mp4",
                items / "trash/videos" / made_by_a_model / "scene five.mp4",
                items / "inbox/videos/2D/unspecified_geometry/AI/origenerator/A_Workflow/scene six.mp4",
                items / "originals/images" / made_by_a_model / "picture one.png",
                items / "enhanced/videos" / made_by_a_model / "scene seven.partial.mp4"]
    for video in (*wanted, *unwanted):
        video.parent.mkdir(parents=True, exist_ok=True)
        video.write_bytes(b"")

    assert sorted(ai_videos_of_the_library()) == sorted(wanted)


def test_listing_many_ai_videos_looks_at_each_folder_and_at_no_video_by_itself(
        genaus_folder, monkeypatch):
    site = kino_folder.upscales_in(kino_folder.kino_dir()) / "portrait" / "made up site"
    site.mkdir(parents=True)
    for number in range(5):
        (site / f"scene {number}.mp4").write_bytes(b"")
    looks = DiskLooks(monkeypatch, under=kino_folder.upscales_in(kino_folder.kino_dir()))

    found = ai_videos_of_the_library()

    assert (len(found), set(looks.made)) == (5, {"scandir", "isdir"})


def test_an_origenerator_that_cannot_be_started_leaves_the_favorite_unasked(tmp_path, caplog):
    def refuses(*_args, **_kwargs):
        raise FileNotFoundError("no interpreter there")

    favorite_in_the_gallery(tmp_path / "scene one.mp4", made_up_origenerator(tmp_path), popen=refuses)

    assert "could not be asked to record favorite" in caplog.text


def _an_ai_flick(tmp_path: Path) -> Path:
    return tmp_path / "genau" / "flicks" / "2D" / "AI" / "alpha_00007_.mp4"


def test_an_ai_flicks_flip_is_kept_in_the_gallery_and_a_non_ai_flicks_is_not(tmp_path):
    flips = GalleryFlips(Gallery([a_row("gen-1", "alpha_00007_.mp4", genau_flipped=1)]))

    assert flips.keeps(_an_ai_flick(tmp_path))
    assert flips.is_flipped(_an_ai_flick(tmp_path))
    assert not flips.keeps(tmp_path / "genau" / "flicks" / "2D" / "non_AI" / "scene one.mp4")


def test_a_flip_is_asked_of_origenerator_and_shown_at_once(tmp_path):
    checkout = made_up_origenerator(tmp_path)
    started = []
    flips = GalleryFlips(Gallery([a_row("gen-1", "alpha_00007_.mp4")], checkout=checkout),
                         popen=lambda argv, **_kwargs: started.append(argv[3:]))
    flick = _an_ai_flick(tmp_path)

    flips.keep(flick, True)
    shown_flipped = flips.is_flipped(flick)
    flips.keep(flick, False)

    assert (shown_flipped, flips.is_flipped(flick)) == (True, False)
    assert started == [["flipped", "--video", str(flick), "--on"],
                       ["flipped", "--video", str(flick), "--off"]]


def test_the_librarys_gallery_knows_the_origenerator_it_was_read_from(tmp_path, monkeypatch):
    checkout = made_up_origenerator(tmp_path)
    monkeypatch.setattr("fun_time.gallery.the_librarys_origenerator", lambda: checkout)

    assert the_librarys_gallery().checkout == checkout
