from __future__ import annotations

import time
from collections.abc import Callable

from .gallery import Gallery

RECHECK_S = 2.0


class ShownFavorite:
    def __init__(self, *, gallery: Callable[[], Gallery],
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._gallery = gallery
        self._clock = clock
        self._read: tuple[str, bool] | None = None
        self._read_at = 0.0
        self._favorite = False

    def of(self, item: str, *, held: bool) -> bool:
        if not item:
            return False
        now = self._clock()
        if self._read != (item, held) or now - self._read_at >= RECHECK_S:
            self._favorite = self._gallery().is_favorite(item)
            self._read, self._read_at = (item, held), now
        return self._favorite
