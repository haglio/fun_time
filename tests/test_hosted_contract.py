from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import pytest
from shared_ui.message_shape import answering_what_he_said

from fun_time.hosted_contract import (
    ACTIONS_HEARD_AS_FILE,
    CONTRACT_FILE,
    HostedVocabulary,
    WhenSaid,
    gallery_names_file,
    publish_actions_heard_as,
    published_actions_heard_as,
    the_args_it_declares,
    what_it_answers_by_voice,
    when_said_of,
    with_when_said,
)


def _a_checkout_declaring(tmp_path: Path, **groups) -> Path:
    tmp_path.mkdir(parents=True, exist_ok=True)
    contract = {"required_flags": [], "region_flags": {}, "player_flags": {},
                "headset_flags": [], **groups}
    (tmp_path / CONTRACT_FILE).write_text(json.dumps(contract), encoding="utf-8")
    return tmp_path


def test_a_flag_the_checkout_does_not_declare_is_left_off_with_its_value(tmp_path):
    checkout = _a_checkout_declaring(tmp_path, required_flags=["--fun-time", "--x"])

    assert the_args_it_declares(checkout, ["--fun-time", "--x", "1", "--frames-file", "f.bin"]) == [
        "--fun-time", "--x", "1"]


@pytest.mark.parametrize(("group", "flag"), [
    ("region_flags", "--portrait-x"),
    ("player_flags", "--landscape-playlist"),
    ("headset_flags", "--frames-file"),
    ("message_flags", "--portrait-message-file"),
    ("loading_flags", "--loading-port"),
    ("genau_flags", "--genau-cmd-file"),
])
def test_a_flag_it_declares_in_any_group_is_sent(tmp_path, group, flag):
    declared = ([flag] if group in ("headset_flags", "loading_flags", "genau_flags")
                else {"a side": [flag]})
    checkout = _a_checkout_declaring(tmp_path, **{group: declared})

    assert the_args_it_declares(checkout, [flag, "7"]) == [flag, "7"]


def test_what_was_left_off_is_logged_with_the_checkout_that_did_not_declare_it(tmp_path, caplog):
    checkout = _a_checkout_declaring(tmp_path, required_flags=["--fun-time"])

    with caplog.at_level("WARNING", logger="fun_time.hosted_contract"):
        the_args_it_declares(checkout, ["--fun-time", "--frames-file", "f.bin", "--input-file", "i"])

    assert "--frames-file, --input-file" in caplog.text
    assert str(checkout) in caplog.text


def test_a_checkout_that_publishes_no_contract_is_sent_every_flag(tmp_path):
    assert the_args_it_declares(tmp_path, ["--fun-time", "--frames-file", "f.bin"]) == [
        "--fun-time", "--frames-file", "f.bin"]


def test_a_contract_from_before_the_headset_declares_none_of_its_flags(tmp_path):
    (tmp_path / CONTRACT_FILE).write_text(json.dumps({
        "required_flags": ["--fun-time"], "region_flags": {}, "player_flags": {}}),
        encoding="utf-8")

    assert the_args_it_declares(tmp_path, ["--fun-time", "--frames-file", "f.bin"]) == ["--fun-time"]


def _answering(stdout: str, asked: list):
    def run(argv, **kwargs):
        asked.append((argv, kwargs))
        return subprocess.CompletedProcess(argv, 0, stdout=stdout, stderr="")
    return run


def test_the_app_is_asked_what_it_answers_by_voice_through_the_module_its_contract_names(
        tmp_path):
    checkout = _a_checkout_declaring(tmp_path, spoken_phrases_module="fabricated.voice")
    asked: list = []
    answer = json.dumps({"phrases": ["fix alpha", "request"], "openers": ["request"],
                         "speech_hint": "Fabricated hint."})

    heard = what_it_answers_by_voice(checkout, python_exe="fabricated-python.exe",
                                     launch_kwargs={"cwd": str(checkout)},
                                     run=_answering(answer, asked))

    assert heard == HostedVocabulary(frozenset({"fix alpha", "request"}),
                                     frozenset({"request"}), "Fabricated hint.")
    assert [(argv, kwargs["cwd"]) for argv, kwargs in asked] == [
        (["fabricated-python.exe", "-m", "fabricated.voice"], str(checkout))]


def test_the_phrases_its_lock_answers_are_heard_where_it_names_them(tmp_path):
    checkout = _a_checkout_declaring(tmp_path, spoken_phrases_module="fabricated.voice")
    answer = json.dumps({"phrases": ["hold", "fix alpha"], "openers": [], "speech_hint": "",
                         "lock_phrases": ["hold"]})

    heard = what_it_answers_by_voice(checkout, python_exe="fabricated-python.exe",
                                     launch_kwargs={}, run=_answering(answer, []))

    assert heard.lock_phrases == frozenset({"hold"})


def test_an_app_whose_contract_names_no_such_module_is_heard_saying_nothing(tmp_path, caplog):
    checkout = _a_checkout_declaring(tmp_path)
    asked: list = []

    with caplog.at_level("WARNING", logger="fun_time.hosted_contract"):
        heard = what_it_answers_by_voice(checkout, python_exe="fabricated-python.exe",
                                         launch_kwargs={}, run=_answering("", asked))

    assert heard == HostedVocabulary()
    assert asked == []
    assert str(checkout) in caplog.text


def _failing_with(error: Exception):
    def run(argv, **kwargs):
        raise error
    return run


@pytest.mark.parametrize("run", [
    _answering("not an answer", []),
    _answering(json.dumps({"phrases": ["fix alpha"]}), []),
    _failing_with(subprocess.TimeoutExpired(["python"], 30)),
    _failing_with(subprocess.CalledProcessError(1, ["python"])),
    _failing_with(OSError("no such interpreter")),
])
def test_an_app_that_cannot_answer_is_heard_saying_nothing(tmp_path, caplog, run):
    checkout = _a_checkout_declaring(tmp_path, spoken_phrases_module="fabricated.voice")

    with caplog.at_level("WARNING", logger="fun_time.hosted_contract"):
        heard = what_it_answers_by_voice(checkout, python_exe="fabricated-python.exe",
                                         launch_kwargs={}, run=run)

    assert heard == HostedVocabulary()
    assert str(checkout) in caplog.text


def test_a_line_for_something_said_carries_when_it_was_said_by_the_wall_clock():
    on_the_wall, said_two_seconds_ago = time.time() - 2.0, time.monotonic() - 2.0

    line = with_when_said("portrait_lock", said_two_seconds_ago, WhenSaid(" @{said_at_epoch_seconds}"))

    command, _, stamp = line.partition(" @")
    assert command == "portrait_lock"
    assert float(stamp) == pytest.approx(on_the_wall, abs=0.1)


@pytest.mark.parametrize(("spoken_at", "suffix"), [
    (None, " @{said_at_epoch_seconds}"),
    (12.0, ""),
])
def test_a_line_goes_as_it_is_with_no_time_or_to_an_app_that_takes_none(spoken_at, suffix):
    assert with_when_said("portrait_lock", spoken_at, WhenSaid(suffix)) == "portrait_lock"


def test_a_line_answering_what_he_said_says_so_after_its_time():
    with answering_what_he_said():
        line = with_when_said("portrait_media_videos", 12.0,
                              WhenSaid(" @{said_at_epoch_seconds}", " heard"))

    assert line.startswith("portrait_media_videos @")
    assert line.endswith(" heard")


def test_a_line_answering_what_he_said_says_so_though_it_goes_with_no_time():
    with answering_what_he_said():
        line = with_when_said("portrait_lock_off", None, WhenSaid(" @{said_at_epoch_seconds}", " heard"))

    assert line == "portrait_lock_off heard"


@pytest.mark.parametrize("line", ["GO_TO|C:/made up/one.png", "PORTRAIT_SAY:next"])
def test_a_line_carrying_words_or_a_file_never_says_he_said_it(line):
    with answering_what_he_said():
        assert with_when_said(line, None, WhenSaid(" @{said_at_epoch_seconds}", " heard")) == line


def test_a_line_pressed_carries_its_time_and_no_word_that_he_said_it():
    line = with_when_said("portrait_media_videos", 12.0,
                          WhenSaid(" @{said_at_epoch_seconds}", " heard"))

    assert not line.endswith(" heard")


def test_a_line_carries_its_time_and_that_he_said_it_in_the_suffixes_the_app_publishes(tmp_path):
    checkout = _a_checkout_declaring(tmp_path, said_at_suffix=" @{said_at_epoch_seconds}",
                                     heard_suffix=" heard")

    assert when_said_of(checkout) == WhenSaid(" @{said_at_epoch_seconds}", " heard")


def test_an_app_that_publishes_no_suffix_is_sent_no_time(tmp_path):
    assert when_said_of(_a_checkout_declaring(tmp_path)) == WhenSaid()
    assert when_said_of(tmp_path / "no checkout here") == WhenSaid()


def test_every_action_a_video_can_have_is_heard_in_the_forms_the_app_names(tmp_path):
    checkout = _a_checkout_declaring(tmp_path, spoken_phrases_module="fabricated.voice")
    answer = json.dumps({"phrases": [], "openers": [], "speech_hint": "",
                         "labels_heard_as": {"alpha": ["alpha"], "beta gamma": ["beta gamma", "bait a"]}})

    heard = what_it_answers_by_voice(checkout, python_exe="fabricated-python.exe",
                                     launch_kwargs={}, run=_answering(answer, []))

    assert heard.actions_heard_as == (("alpha", ("alpha",)), ("beta gamma", ("beta gamma", "bait a")))


def test_a_phrase_is_written_as_the_app_writes_it_and_as_heard_when_the_app_says_nothing(tmp_path):
    checkout = _a_checkout_declaring(tmp_path, spoken_phrases_module="fabricated.voice")
    told = {"phrases": [], "openers": [], "speech_hint": ""}

    def heard(answer: dict) -> HostedVocabulary:
        return what_it_answers_by_voice(checkout, python_exe="fabricated-python.exe",
                                        launch_kwargs={}, run=_answering(json.dumps(answer), []))

    assert heard({**told, "written_as": {"al fa": "Alpha"}}).written_as == (("al fa", "Alpha"),)
    assert heard(told).written_as == ()


def test_the_action_names_a_session_was_told_are_read_back_from_its_state_folder(tmp_path):
    publish_actions_heard_as(tmp_path, HostedVocabulary(actions_heard_as=(("alpha", ("alpha", "al fa")),)))

    assert published_actions_heard_as(tmp_path) == {"alpha": ("alpha", "al fa")}


def test_a_state_folder_no_session_has_told_of_action_names_names_none(tmp_path):
    assert published_actions_heard_as(tmp_path) == {}


def test_a_list_of_action_names_that_is_no_list_of_names_names_none(tmp_path):
    (tmp_path / ACTIONS_HEARD_AS_FILE).write_text("null", encoding="utf-8")

    assert published_actions_heard_as(tmp_path) == {}


def test_the_gallery_names_are_read_where_the_app_says_its_production_checkout_keeps_them(
        tmp_path):
    checkout = _a_checkout_declaring(tmp_path / "a preview", gallery_names_file="state/names.json")

    assert gallery_names_file(checkout, primary_of=lambda _checkout: tmp_path / "production") == (
        tmp_path / "production" / "state" / "names.json")


@pytest.mark.parametrize("declared", [{}, None])
def test_an_app_that_keeps_no_gallery_names_has_none_to_read(tmp_path, declared):
    checkout = _a_checkout_declaring(tmp_path, **declared) if declared is not None else tmp_path

    assert gallery_names_file(checkout) is None
    assert gallery_names_file("") is None
