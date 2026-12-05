from __future__ import annotations

import numpy as np

from fun_time_vr.texture_rows import (
    Rows,
    TextureImage,
    as_the_texture_holds_them,
    rows_changed,
    rows_together,
)


def _image(height=6, width=5, seed=1) -> np.ndarray:
    return np.random.default_rng(seed).integers(0, 256, (height, width, 4), dtype=np.uint8)


def _texture_after(texture: np.ndarray, pixels: np.ndarray, rows: Rows) -> np.ndarray:
    first_row, held = as_the_texture_holds_them(pixels, rows)
    texture = texture.copy()
    texture[first_row:first_row + len(held)] = held
    return texture


def test_an_image_is_held_bottom_row_first_as_the_card_reads_it():
    pixels = _image()

    first_row, held = as_the_texture_holds_them(pixels, Rows(0, 6))

    assert first_row == 0
    assert held.tobytes() == np.ascontiguousarray(pixels[::-1]).tobytes()


def test_sending_only_the_changed_rows_leaves_the_texture_as_sending_all_of_them_would():
    before, after = _image(seed=1), _image(seed=1)
    after[2:4] = 0
    texture = np.ascontiguousarray(before[::-1])

    changed = rows_changed(before, after)

    assert changed == Rows(2, 4)
    assert np.array_equal(_texture_after(texture, after, changed),
                          np.ascontiguousarray(after[::-1]))


def test_an_image_that_did_not_change_has_no_rows_to_send():
    assert rows_changed(_image(), _image()) is None


def test_a_first_image_or_a_new_size_is_sent_whole():
    assert rows_changed(None, _image()) == Rows(0, 6)
    assert rows_changed(_image(height=4), _image()) == Rows(0, 6)


def test_changes_not_yet_sent_add_up_to_every_row_any_of_them_touched():
    assert rows_together(None, Rows(2, 3)) == Rows(2, 3)
    assert rows_together(Rows(2, 3), None) == Rows(2, 3)
    assert rows_together(Rows(4, 5), Rows(1, 2)) == Rows(1, 5)


class _Texture:
    def __init__(self) -> None:
        self.sent: list[tuple[np.ndarray, Rows]] = []

    def upload(self, pixels, *, rows=None) -> None:
        self.sent.append((pixels, rows))

    @property
    def ready(self) -> bool:
        return bool(self.sent)


def test_an_image_put_is_sent_once_however_many_frames_come():
    image, texture = TextureImage(), _Texture()
    pixels = _image()

    image.put(pixels)
    shown = [image.send_to(texture) for _ in range(4)]

    assert shown == [True] * 4
    assert [(sent is pixels, rows) for sent, rows in texture.sent] == [(True, Rows(0, 6))]


def test_images_put_between_two_frames_send_the_last_with_every_row_they_changed():
    image, texture = TextureImage(), _Texture()
    image.put(_image())
    image.send_to(texture)
    second, third = _image(seed=2), _image(seed=3)

    image.put(second, only=Rows(1, 2))
    image.put(third, only=Rows(4, 5))
    image.send_to(texture)

    assert texture.sent[-1][0] is third
    assert texture.sent[-1][1] == Rows(1, 5)


def test_nothing_put_yet_sends_nothing():
    texture = _Texture()

    assert TextureImage().send_to(texture) is False
    assert TextureImage().pixels is None
