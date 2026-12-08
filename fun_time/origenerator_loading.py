from __future__ import annotations

import threading
from collections.abc import Callable
from functools import cache

from .loopback_inbox import LoopbackInbox

Hearing = Callable[[str], None]


class LoadingFeed:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._followers: list[Hearing] = []
        self.latest: str | None = None
        self._inbox = LoopbackInbox(None, listener_name="origenerator-loading",
                                    on_arrival=self._arrived, listens_at_once=False)

    @property
    def port(self) -> int:
        return self._inbox.port

    def follow(self, hear: Hearing) -> None:
        with self._lock:
            self._followers.append(hear)
            latest = self.latest
        self._inbox.start_listening()
        if latest is not None:
            hear(latest)

    def let_go(self, hear: Hearing) -> None:
        with self._lock:
            if hear in self._followers:
                self._followers.remove(hear)

    def stop(self) -> None:
        self._inbox.stop()

    def _arrived(self) -> None:
        for said in self._inbox.take_all():
            with self._lock:
                self.latest = said
                followers = list(self._followers)
            for hear in followers:
                hear(said)


@cache
def the_loading_feed() -> LoadingFeed:
    return LoadingFeed()
