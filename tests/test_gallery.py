from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

import pytest
from app_support import bell, haglio_settings
from app_support.recorded_geometry import RECORDED_GEOMETRY

from fun_time.gallery import (
    ASKED_FOR_S,
    CONTRACT_FILE,
    Gallery,
    GalleryFlips,
    GalleryKeptOffTheLoop,
    favorite_in_the_gallery,
    gallery_database_in,
    the_librarys_gallery,
    the_librarys_origenerator,
    what_fun_time_reads,
)
from tests.made_up_gallery import (
    DATABASE,
    a_row,
    a_video_from_a_start_image,
    made_up_gallery,
    made_up_origenerator,
)


def _kino_copy(tmp_path: Path, name: str) -> Path:
    return tmp_path / "kino" / "2D" / "AI" / "portrait" / "made up site" / name


def test_a_video_is_known_by_the_row_that_made_it(tmp_path):
    gallery = Gallery.read(made_up_gallery(
        tmp_path, a_row("gen-1", "alpha_00007_.mp4", favorite=1,
                        params={"positive_prompt": "made up words", "model": "Made Up"}),
        a_row("gen-2", "beta_00007_.mp4", favorite=0)))

    favorite = _kino_copy(tmp_path, "alpha_00007__topaz.mp4")
    assert gallery.is_favorite(favorite)
    assert {key: gallery.record_of(favorite)["video"][key] for key in ("prompt", "model")} == {
        "prompt": "made up words", "model": "Made Up"}
    assert not gallery.is_favorite(_kino_copy(tmp_path, "beta_00007__topaz.mp4"))


def test_a_gallery_kept_off_the_loop_answers_from_its_last_look_and_rereads_only_a_changed_one(
        tmp_path):
    database = made_up_gallery(
        tmp_path, a_row("gen-1", "alpha_00007_.mp4", favorite=1))
    reads, stamp = [], [1.0]
    kept = GalleryKeptOffTheLoop(database, read=lambda path: reads.append(path) or Gallery.read(path),
                                 what_it_reads=lambda _path: stamp[0])

    kept.look()
    kept.look()
    favorite = kept.latest().is_favorite(_kino_copy(tmp_path, "alpha_00007__topaz.mp4"))
    stamp[0] = 2.0
    kept.look()

    assert (favorite, reads) == (True, [database, database])


def test_a_write_that_leaves_what_fun_time_reads_alone_is_not_read_again(tmp_path):
    database = made_up_gallery(tmp_path, a_row("gen-1", "alpha_00007_.mp4"))
    reads = []
    kept = GalleryKeptOffTheLoop(database, read=lambda path: reads.append(path) or Gallery.read(path))

    for _told in range(4):
        kept.look()

    assert reads == [database]


@pytest.mark.parametrize("change", [
    "UPDATE generations SET favorite = 1",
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
    kept = GalleryKeptOffTheLoop(database)

    assert kept.latest().is_favorite(_kino_copy(tmp_path, "alpha_00007__topaz.mp4"))


def test_a_favorite_the_gallery_never_wrote_stops_counting_after_a_while(tmp_path):
    database = made_up_gallery(tmp_path, a_row("gen-1", "alpha_00007_.mp4", favorite=0))
    now = [0.0]
    kept = GalleryKeptOffTheLoop(database, clock=lambda: now[0])
    video = _kino_copy(tmp_path, "alpha_00007__topaz.mp4")

    kept.asked_for(video, True)

    assert kept.is_favorite(video)
    now[0] = ASKED_FOR_S
    assert not kept.is_favorite(video)


def test_a_write_to_the_gallery_is_heard_the_moment_origenerator_rings_for_it(tmp_path):
    database = made_up_gallery(tmp_path, a_row("gen-1", "alpha_00007_.mp4"))
    told = threading.Event()
    listening = GalleryKeptOffTheLoop(database).listen(told.set)
    try:
        bell.ring(database)

        told.wait()
    finally:
        listening.close()


def test_a_video_no_row_made_is_no_favorite_with_no_prompt(tmp_path):
    gallery = Gallery.read(made_up_gallery(tmp_path, a_row("gen-1", "alpha_00007_.mp4", favorite=1)))

    stranger = _kino_copy(tmp_path, "gamma_00001__topaz.mp4")
    assert (gallery.is_favorite(stranger), gallery.record_of(stranger)) == (False, {})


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
    assert (record["video"]["prompt"], record["video"]["action"], record["video"][RECORDED_GEOMETRY]) \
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


def test_a_video_is_in_the_group_of_versions_its_row_names(tmp_path):
    gallery = Gallery.read(made_up_gallery(
        tmp_path, a_row("gen-1", "alpha_00007_.mp4", params={"version_group": "video one"}),
        a_row("gen-2", "beta_00007_.mp4")))

    assert (gallery.version_group_of(_kino_copy(tmp_path, "alpha_00007__topaz.mp4")),
            gallery.version_group_of(_kino_copy(tmp_path, "beta_00007__topaz.mp4")),
            gallery.version_group_of(_kino_copy(tmp_path, "gamma_00001__topaz.mp4"))) == (
        "video one", None, None)


def test_a_cut_steps_to_the_file_of_the_full_video_its_row_was_cut_from(tmp_path):
    full = tmp_path / "videos" / "full" / "video one.mp4"
    cut = tmp_path / "videos" / "cuts" / "video one cut.mp4"
    gallery = Gallery.read(made_up_gallery(
        tmp_path,
        {"prompt_id": "full", "source": "non_ai", "params_json": "{}",
         "output_files": json.dumps([{"filename": full.name, "library_path": str(full)}])},
        {"prompt_id": "cut", "source": "non_ai", "params_json": "{}", "trimmed_from": "full",
         "output_files": json.dumps([{"filename": cut.name, "library_path": str(cut)}])}))

    assert (gallery.full_video_of(cut), gallery.full_video_of(full)) == (full, None)
