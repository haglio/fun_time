from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import replace

from .bridge_records import BridgeConfig
from .funestra_status import OrigeneratorSays, origenerator_says
from .shared_state import BridgeState

logger = logging.getLogger(__name__)


class OrigeneratorNeverCameUp(Exception):
    def __init__(self, said: str = ""):
        super().__init__(said)
        self.said = said


class OrigeneratorOpening:
    def __init__(self, config: BridgeConfig, *, already_open: bool) -> None:
        self._config = config
        self._is_up = already_open
        self._core_is_ready = False
        self._owed = True
        self._owes_core_its_place = True

    @property
    def activates(self) -> bool:
        return self._owed

    def _what_origenerator_says(self) -> OrigeneratorSays:
        news = self._config.news
        if news is not None:
            return news.origenerator_says()
        return origenerator_says(self._config.origenerator.status_file)

    def has_answered(self) -> bool:
        if self._is_up:
            return True
        self._is_up = self._what_origenerator_says().has_published
        if self._is_up:
            logger.info("Origenerator is up")
        return self._is_up

    def start_failure(self) -> str:
        return self._what_origenerator_says().start_failed

    def core_is_ready(self) -> bool:
        if not self._core_is_ready and self.has_answered():
            self._core_is_ready = not self._what_origenerator_says().core_waits
            if self._core_is_ready:
                logger.info("Origenerator Core is ready")
        return self._core_is_ready

    def app_as_it_is(self, state: BridgeState) -> BridgeState:
        return replace(state, origenerator_core_ready=self.core_is_ready())

    def gives_core_its_place_now(self, state: BridgeState) -> bool:
        if not (self._owes_core_its_place and state.origenerator_core_ready):
            return False
        self._owes_core_its_place = False
        return True

    def opens_now(self, wait_for_the_app: Callable[[Callable[[], bool]], bool]) -> bool:
        owed, self._owed = self._owed, False
        if not owed:
            return False
        if wait_for_the_app(self.has_answered):
            return True
        raise OrigeneratorNeverCameUp
