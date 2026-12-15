from __future__ import annotations

import pytest

from fun_time.gallery import Gallery
from fun_time.shown_favorite import RECHECK_S, ShownFavorite
from tests.made_up_gallery import a_row


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class Galleries:
    def __init__(self, *favorites: str) -> None:
        self.favorites = set(favorites)
        self.reads = 0

    def __call__(self) -> Gallery:
        self.reads += 1
        return Gallery([a_row(f"gen {name}", name, favorite=1) for name in self.favorites])


def _shown(galleries: Galleries | None = None, clock: Clock | None = None) -> ShownFavorite:
    read = galleries or Galleries()
    return ShownFavorite(is_favorite=lambda item: read().is_favorite(item), clock=clock or Clock())


@pytest.mark.parametrize("made_by", ["AI", "non_AI"])
def test_a_favorite_is_kept_in_the_gallery_whoever_made_the_video(tmp_path, made_by):
    shown = _shown(Galleries("video one.mp4"))

    assert shown.of(str(tmp_path / "2D" / made_by / "video one.mp4"), held=False) is True
    assert shown.of(str(tmp_path / "2D" / made_by / "video two.mp4"), held=False) is False


def test_nothing_on_screen_is_no_favorite_and_reads_nothing():
    galleries = Galleries()

    assert _shown(galleries).of("", held=False) is False
    assert galleries.reads == 0


def test_the_lock_that_favorites_the_video_shows_its_star_at_once(tmp_path):
    video = tmp_path / "2D" / "AI" / "video one.mp4"
    galleries = Galleries()
    shown = _shown(galleries)
    assert shown.of(str(video), held=False) is False

    galleries.favorites.add("video one.mp4")

    assert shown.of(str(video), held=True) is True


def test_the_same_video_held_the_same_way_is_read_again_only_after_a_while(tmp_path):
    video = str(tmp_path / "2D" / "AI" / "video one.mp4")
    galleries, clock = Galleries(), Clock()
    shown = _shown(galleries, clock)

    shown.of(video, held=False)
    clock.now = RECHECK_S / 2
    shown.of(video, held=False)
    assert galleries.reads == 1

    clock.now = RECHECK_S
    shown.of(video, held=False)
    assert galleries.reads == 2
