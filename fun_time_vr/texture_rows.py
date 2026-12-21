from __future__ import annotations

import threading
from typing import NamedTuple

import numpy as np


class Rows(NamedTuple):
    top: int
    bottom: int


def _whole_pixels(bgra: np.ndarray) -> np.ndarray:
    return bgra.view(np.uint32)[..., 0]


def rows_changed(before: np.ndarray | None, after: np.ndarray) -> Rows | None:
    if before is None or before.shape != after.shape:
        return Rows(0, after.shape[0])
    differs = np.flatnonzero((_whole_pixels(before) != _whole_pixels(after)).any(axis=1))
    if not differs.size:
        return None
    return Rows(int(differs[0]), int(differs[-1]) + 1)


def rows_together(unsent: Rows | None, more: Rows | None) -> Rows | None:
    if unsent is None or more is None:
        return more or unsent
    return Rows(min(unsent.top, more.top), max(unsent.bottom, more.bottom))


def as_the_texture_holds_them(pixels: np.ndarray, rows: Rows) -> tuple[int, np.ndarray]:
    return len(pixels) - rows.bottom, pixels[rows.top:rows.bottom][::-1]


class TextureImage:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._pixels: np.ndarray | None = None
        self._unsent: Rows | None = None

    @property
    def pixels(self) -> np.ndarray | None:
        with self._lock:
            return self._pixels

    def put(self, pixels: np.ndarray, *, only: Rows | None = None) -> None:
        with self._lock:
            self._pixels = pixels
            self._unsent = rows_together(self._unsent, only or Rows(0, len(pixels)))

    def send_to(self, texture) -> bool:
        with self._lock:
            pixels, rows = self._pixels, self._unsent
            self._unsent = None
        if rows is not None:
            texture.upload(pixels, rows=rows)
        return texture.ready
