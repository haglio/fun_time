from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from funestra.main_hud import OSR2_DRIVING, OSR2_PARKED
from funestra.modes import MainMode
from funestra.playlist import PlaylistItem
from funestra.satellite_hud import HudCell, HudModel

from fun_time.mode_switches import HOLD_IN_GENAU, HOLD_IN_KINO, PLAY_IN_GENAU, PLAY_IN_KINO
from tests.session_main_funestra import A_FLICKS_SECONDS, AN_IMAGES_SECONDS, SessionsMainFunestra

IMAGE, VIDEO, FLICK, OF_ANOTHER_SEED, FLICK_OF_ANOTHER_SEED, ELSEWHERE = (
    Path("C:/made/up") / name for name in (
    "image one.png", "video one.mp4", "flick one.mp4", "image of another seed.png",
    "flick of another seed.mp4",
    "video of the main list.mp4"))

IMAGE_UP, VIDEO_UP, FLICK_UP = (
    (MainMode.KINO, IMAGE), (MainMode.KINO, VIDEO), (MainMode.GENAU, FLICK))

THE_COLUMN = [PlaylistItem(IMAGE), PlaylistItem(VIDEO), PlaylistItem(FLICK, in_genau=True)]

THE_MAP = HudModel(
    funestra="main", corner=HudCell(str(IMAGE)), seeds=(HudCell(str(OF_ANOTHER_SEED)),),
    actions=(HudCell(str(VIDEO), label="run"), HudCell(str(FLICK), label="twirl")),
    seed_count=2, action_count=3)


@pytest.fixture(params=[OSR2_DRIVING, OSR2_PARKED])
def main(tmp_path, request) -> Iterator[SessionsMainFunestra]:
    session = SessionsMainFunestra(tmp_path, main_list=[ELSEWHERE], osr2_control=request.param)
    yield session
    session.close()


def _the_image_opened_from_the_gallery(main: SessionsMainFunestra) -> None:
    main.say(main.show_the_map_around(THE_MAP, THE_COLUMN), f"{PLAY_IN_KINO}|{IMAGE}")
    assert main.up == IMAGE_UP


def _looping_on_the_image(main: SessionsMainFunestra) -> None:
    _the_image_opened_from_the_gallery(main)
    main.say("main_action_loop")


def _looping_on_the_flick(main: SessionsMainFunestra) -> None:
    _looping_on_the_image(main)
    main.kinos_item_ends()
    main.kinos_item_ends()
    assert main.up == FLICK_UP


def test_the_loop_plays_the_whole_column_round_and_round(main):
    _looping_on_the_image(main)
    main.shown.clear()

    for _ in range(3):
        main.kinos_item_ends()
        main.kinos_item_ends()
        assert main.up == FLICK_UP
        main.pass_by(A_FLICKS_SECONDS + 0.5)
        assert main.up == IMAGE_UP

    assert main.seen() == [VIDEO, FLICK, IMAGE] * 3


def test_the_image_has_origenerators_clip_seconds_for_its_time_on_the_main_funestra(main):
    _the_image_opened_from_the_gallery(main)

    assert main.engine.clip_seconds == AN_IMAGES_SECONDS


def test_the_nav_map_is_the_same_column_throughout_with_the_item_on_screen_lit(main):
    _looping_on_the_image(main)
    on_the_image = main.hud()
    main.kinos_item_ends()
    on_the_video = main.hud()
    main.kinos_item_ends()
    on_the_flick = main.hud()

    seen = (on_the_image, on_the_video, on_the_flick)
    assert [(hud.corner, hud.actions, hud.active_loop) for hud in seen] == [
        (THE_MAP.corner, THE_MAP.actions, "action")] * 3
    assert [hud.playing for hud in seen] == [("corner", 0), ("action", 0), ("action", 1)]
    assert [hud.next_up for hud in seen] == [*THE_MAP.actions, THE_MAP.corner]


def test_the_video_pressed_during_the_flick_comes_up_and_the_loop_goes_on_from_it(main):
    _looping_on_the_flick(main)

    main.say(f"main_play_video|{VIDEO}")
    pressed = main.up
    main.kinos_item_ends()

    assert (pressed, main.up) == (VIDEO_UP, FLICK_UP)


def test_the_flick_opened_from_the_gallery_while_the_image_plays_goes_on_with_the_loop(main):
    _looping_on_the_image(main)

    main.say(main.show_the_map_around(THE_MAP, THE_COLUMN), f"{PLAY_IN_GENAU}|{FLICK}")
    opened = main.up
    main.pass_by(A_FLICKS_SECONDS + 0.5)

    assert (opened, main.up, main.hud().active_loop) == (FLICK_UP, IMAGE_UP, "action")


def test_the_loop_pressed_on_a_flick_opened_by_itself_carries_on_from_the_flick(main):
    main.say(main.show_the_map_around(THE_MAP, THE_COLUMN), f"{PLAY_IN_GENAU}|{FLICK}")
    opened = main.up

    main.say("main_action_loop")
    looping = main.up
    main.pass_by(A_FLICKS_SECONDS + 0.5)

    assert (opened, looping, main.up) == (FLICK_UP, FLICK_UP, IMAGE_UP)


def _looping_on(item: tuple[MainMode, Path], main: SessionsMainFunestra) -> None:
    _looping_on_the_image(main)
    while main.up != item:
        main.kinos_item_ends()


def _is_held(item: tuple[MainMode, Path], main: SessionsMainFunestra) -> None:
    for _ in range(2):
        main.pass_by(1.5 * A_FLICKS_SECONDS)
        if item[0] is MainMode.KINO:
            main.kinos_item_ends()
    hud = main.hud()
    assert (main.up, main.state.main_locked, hud.active_loop) == (item, True, "")
    assert (hud.corner, hud.actions) == (THE_MAP.corner, THE_MAP.actions)


@pytest.mark.parametrize("item", [IMAGE_UP, VIDEO_UP, FLICK_UP], ids=["image", "video", "flick"])
@pytest.mark.parametrize("lock", ["main_lock_on", "main_lock", "main_lock_video|{}"])
def test_a_lock_on_any_item_of_the_column_holds_it_and_ends_the_loop_for_good(main, item, lock):
    _looping_on(item, main)

    main.say(lock.format(item[1]))
    _is_held(item, main)
    main.say("main_lock_off")
    main.pass_by(A_FLICKS_SECONDS + 0.5)
    if item[0] is MainMode.KINO:
        main.kinos_item_ends()

    assert (main.up, main.hud().active_loop) == ((MainMode.KINO, ELSEWHERE), "")


@pytest.mark.parametrize("item", [IMAGE_UP, VIDEO_UP, FLICK_UP], ids=["image", "video", "flick"])
def test_a_thumbnail_pressed_lets_go_of_the_lock_and_leaves_the_loop_off(main, item):
    pressed = IMAGE_UP if item != IMAGE_UP else VIDEO_UP
    _looping_on(item, main)

    main.say("main_lock_on")
    main.say(f"main_play_video|{pressed[1]}")
    came_up = main.up, main.state.main_locked, main.hud().active_loop
    main.kinos_item_ends()

    assert came_up == (pressed, False, "")
    assert main.up not in (IMAGE_UP, VIDEO_UP, FLICK_UP)


@pytest.mark.parametrize("item", [IMAGE_UP, VIDEO_UP, FLICK_UP], ids=["image", "video", "flick"])
def test_next_lets_go_of_the_lock_and_goes_on_with_the_main_list(main, item):
    _looping_on(item, main)

    main.say("main_lock_on", "main_next")

    assert (main.up, main.state.main_locked) == ((MainMode.KINO, ELSEWHERE), False)


def test_the_loop_pressed_after_a_lock_goes_round_the_column_again(main):
    _looping_on(FLICK_UP, main)
    main.say("main_lock_on")

    main.say("main_action_loop")
    main.pass_by(A_FLICKS_SECONDS + 0.5)

    assert (main.up, main.hud().active_loop) == (IMAGE_UP, "action")


def test_next_goes_on_to_the_item_after_the_flick(main):
    _looping_on_the_flick(main)

    main.say("main_next")

    assert main.up == IMAGE_UP


def test_the_loop_pressed_off_during_the_flick_lets_the_main_list_go_on_after_it(main):
    _looping_on_the_flick(main)

    main.say("main_no_loop")
    ended = main.hud().active_loop
    main.pass_by(A_FLICKS_SECONDS + 0.5)

    assert (ended, main.up) == ("", (MainMode.KINO, ELSEWHERE))


def _looping_on_the_first_of_two_flicks(main: SessionsMainFunestra) -> None:
    around = HudModel(funestra="main", corner=HudCell(str(FLICK)),
                      actions=(HudCell(str(FLICK_OF_ANOTHER_SEED)),))
    column = [PlaylistItem(FLICK, in_genau=True), PlaylistItem(FLICK_OF_ANOTHER_SEED, in_genau=True)]
    main.say(main.show_the_map_around(around, column), f"{PLAY_IN_GENAU}|{FLICK}")
    main.say("main_action_loop")


def test_a_column_of_only_flicks_goes_round_and_round(main):
    _looping_on_the_first_of_two_flicks(main)
    main.shown.clear()

    main.pass_by(4 * A_FLICKS_SECONDS + 2)

    assert main.seen()[:4] == [FLICK, FLICK_OF_ANOTHER_SEED] * 2


def test_kino_pressed_on_a_column_of_only_flicks_ends_the_loop_and_plays_the_main_list(main):
    _looping_on_the_first_of_two_flicks(main)

    main.say("main_kino_activate")

    assert (main.up, main.state.main_mode, main.hud().active_loop) == (
        (MainMode.KINO, ELSEWHERE), MainMode.KINO, "")


def test_an_item_trashed_is_not_in_the_column_the_next_time_it_is_looped(main):
    _looping_on_the_image(main)
    main.kinos_item_ends()

    main.say(f"main_trash|{VIDEO}")
    without_the_video = replace(THE_MAP, actions=THE_MAP.actions[1:], action_count=2)
    main.say(main.show_the_map_around(without_the_video, [THE_COLUMN[0], THE_COLUMN[2]]))
    main.say("main_no_loop", "main_action_loop")
    main.shown.clear()
    for _ in range(2):
        main.pass_by(A_FLICKS_SECONDS + 0.5)
        main.kinos_item_ends()

    assert VIDEO not in main.seen()
    assert (main.hud().actions, main.hud().active_loop) == (without_the_video.actions, "action")


def test_the_image_trashed_leaves_the_rest_of_the_column_looping(main):
    _looping_on_the_image(main)

    main.say(f"main_trash|{IMAGE}")
    of_the_rest = HudModel(funestra="main", corner=THE_MAP.actions[0], actions=THE_MAP.actions[1:])
    main.say(main.show_the_map_around(of_the_rest, THE_COLUMN[1:]))
    main.kinos_item_ends()
    main.pass_by(A_FLICKS_SECONDS + 0.5)

    assert (main.up, main.hud().active_loop) == (VIDEO_UP, "action")


def test_an_item_of_another_column_ends_the_loop(main):
    _looping_on_the_flick(main)
    around = HudModel(funestra="main", corner=HudCell(str(OF_ANOTHER_SEED)))

    main.say(main.show_the_map_around(around, [PlaylistItem(OF_ANOTHER_SEED)]),
             f"{PLAY_IN_KINO}|{OF_ANOTHER_SEED}")

    assert main.up == (MainMode.KINO, OF_ANOTHER_SEED)
    assert (main.hud().corner, main.hud().active_loop) == (around.corner, "")


def test_a_press_on_the_maps_other_seeds_is_origenerators_to_play(main):
    _looping_on_the_image(main)

    main.say(f"main_play_video|{OF_ANOTHER_SEED}")

    assert (main.up, main.told_origenerator()) == (IMAGE_UP, [f"MAIN_NAV_PLAY|{OF_ANOTHER_SEED}"])


@pytest.mark.parametrize(("answer", "item"), [
    (HOLD_IN_KINO, PlaylistItem(OF_ANOTHER_SEED)),
    (HOLD_IN_GENAU, PlaylistItem(FLICK_OF_ANOTHER_SEED, in_genau=True))])
def test_another_seed_held_from_the_map_during_the_flick_is_the_one_that_is_locked(main, answer, item):
    _looping_on_the_flick(main)

    main.say(f"main_lock_video|{item.path}")
    asked = main.told_origenerator()
    main.say(main.show_the_map_around(
        HudModel(funestra="main", corner=HudCell(str(item.path))), [item]), f"{answer}|{item.path}")
    main.pass_by(3 * A_FLICKS_SECONDS)

    assert asked == [f"MAIN_NAV_HOLD|{item.path}"]
    assert main.up == (MainMode.GENAU if item.in_genau else MainMode.KINO, item.path)
    main.say("main_lock_off")
    main.pass_by(A_FLICKS_SECONDS + 0.5)
    if not item.in_genau:
        main.kinos_item_ends()
    assert main.up == (MainMode.KINO, ELSEWHERE)


def test_a_flick_held_from_the_map_is_locked_in_genau(main):
    _looping_on_the_image(main)

    main.say(f"main_lock_video|{FLICK}")
    main.pass_by(3 * A_FLICKS_SECONDS)

    assert main.up == FLICK_UP


def test_the_nav_map_goes_once_kino_plays_a_video_of_the_library(main):
    _the_image_opened_from_the_gallery(main)

    main.say(f"{PLAY_IN_KINO}|{ELSEWHERE}")

    assert main.hud().corner != THE_MAP.corner


def test_a_pause_during_the_flick_holds_it_and_the_loop_goes_on_after(main):
    _looping_on_the_flick(main)

    main.say("omnipause_toggle")
    main.pass_by(3 * A_FLICKS_SECONDS)
    paused = main.up
    main.say("omnipause_toggle")
    main.pass_by(A_FLICKS_SECONDS + 0.5)

    assert (paused, main.up, main.engine.paused) == (FLICK_UP, IMAGE_UP, False)


def test_an_image_opened_from_the_gallery_while_genau_plays_its_own_flicks_plays(main):
    main.say("genau_activate")
    assert (main.up[0], main.state.main_mode) == (MainMode.GENAU, MainMode.GENAU)

    _the_image_opened_from_the_gallery(main)

    assert (main.engine.paused, main.state.main_mode) == (False, MainMode.KINO)
