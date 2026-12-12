from __future__ import annotations


class HandToldLooks:
    def __init__(self) -> None:
        self.looking = False
        self._look = None

    def __call__(self, look, _listen) -> HandToldLooks:
        self._look = look
        return self

    def start(self, _name: str) -> None:
        self.looking = True
        self.tell()

    def stop(self) -> None:
        self.looking = False

    def tell(self) -> None:
        if self.looking:
            self._look()
