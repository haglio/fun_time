from __future__ import annotations


class HandRungFolderNews:
    def __init__(self) -> None:
        self.listening_to: tuple = ()
        self._on_change = None

    def __call__(self, folders, *, on_change) -> HandRungFolderNews:
        self.listening_to, self._on_change = tuple(folders), on_change
        return self

    def close(self) -> None:
        self.listening_to, self._on_change = (), None

    def ring(self) -> None:
        if self._on_change is not None:
            self._on_change()
