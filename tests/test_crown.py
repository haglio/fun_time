from __future__ import annotations

from funestra.modes import MainMode

from fun_time.crown import Crown, majority, majority_now
from fun_time.funestra_status import GenauStatus, read_genau_status, read_main_funestra_status
from fun_time.shared_state import BridgeState


def test_the_crowned_main_funestra_playing_a_portrait_video_takes_most_of_the_screen():
    assert majority(Crown.MAIN, main_portrait=True, held=Crown.PORTRAIT) is Crown.MAIN


def test_the_crowned_main_funestra_playing_a_landscape_video_leaves_most_to_the_portrait_funestra():
    assert majority(Crown.MAIN, main_portrait=False, held=Crown.MAIN) is Crown.PORTRAIT


def test_the_crowned_portrait_funestra_keeps_most_of_the_screen_whatever_the_main_funestra_plays():
    assert majority(Crown.PORTRAIT, main_portrait=True, held=Crown.MAIN) is Crown.PORTRAIT
    assert majority(Crown.PORTRAIT, main_portrait=None, held=Crown.MAIN) is Crown.PORTRAIT


def test_an_orientation_not_known_for_a_moment_leaves_the_monitor_as_it_is():
    assert majority(Crown.MAIN, main_portrait=None, held=Crown.MAIN) is Crown.MAIN
    assert majority(Crown.MAIN, main_portrait=None, held=Crown.PORTRAIT) is Crown.PORTRAIT


def test_in_genau_mode_the_crown_follows_the_orientation_of_genaus_flick(tmp_path):
    main_funestra_status = tmp_path / "main_player_status.txt"
    main_funestra_status.write_text("portrait=0\n", encoding="utf-8")
    genau_status = tmp_path / "genau_status.txt"
    genau_status.write_text("portrait=1\n", encoding="utf-8")
    state = BridgeState(main_mode=MainMode.GENAU, crowned=Crown.MAIN)

    assert majority_now(state, lambda: read_main_funestra_status(main_funestra_status), lambda: read_genau_status(genau_status)) is Crown.MAIN


def test_in_kino_mode_the_crown_follows_the_orientation_of_the_main_funestras_video(tmp_path):
    main_funestra_status = tmp_path / "main_player_status.txt"
    main_funestra_status.write_text("portrait=1\n", encoding="utf-8")
    genau_status = tmp_path / "genau_status.txt"
    genau_status.write_text("portrait=0\n", encoding="utf-8")
    state = BridgeState(main_mode=MainMode.KINO, crowned=Crown.MAIN)

    assert majority_now(state, lambda: read_main_funestra_status(main_funestra_status), lambda: read_genau_status(genau_status)) is Crown.MAIN


def test_a_status_read_mid_write_leaves_the_monitor_as_it_is(tmp_path):
    main_funestra_status = tmp_path / "main_player_status.txt"
    main_funestra_status.write_text("", encoding="utf-8")
    state = BridgeState(main_mode=MainMode.KINO, crowned=Crown.MAIN, majority=Crown.MAIN)

    assert majority_now(state, lambda: read_main_funestra_status(main_funestra_status), GenauStatus) is Crown.MAIN


def test_the_main_funestra_filling_its_height_takes_most_of_the_screen_whatever_it_plays():
    assert majority(Crown.MAIN, main_portrait=False, held=Crown.PORTRAIT, fills_height=True) is Crown.MAIN
    assert majority(Crown.MAIN, main_portrait=None, held=Crown.PORTRAIT, fills_height=True) is Crown.MAIN


def test_the_fill_is_read_from_the_apps_state(tmp_path):
    main_funestra_status = tmp_path / "main_player_status.txt"
    main_funestra_status.write_text("portrait=0\n", encoding="utf-8")
    state = BridgeState(main_mode=MainMode.KINO, crowned=Crown.MAIN, main_fills_height=True)

    assert majority_now(state, lambda: read_main_funestra_status(main_funestra_status), GenauStatus) is Crown.MAIN
