from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

from app_support import origenerator_handoff as handoff

RELEASE = "RELEASE"


class OpenOrigenerator(NamedTuple):
    pid: int
    starting: bool
    place: Path

    @property
    def checkout(self) -> Path:
        return self.place.parent


def the_open_origenerator(origenerator_dir: str | Path) -> OpenOrigenerator | None:
    for place in handoff.meeting_places(Path(origenerator_dir)):
        offer = handoff.the_offer_in(place)
        if offer is not None:
            return OpenOrigenerator(offer.process.pid, starting=offer.starting, place=place)
    return None


class OffTheScreen:
    def __init__(self, origenerator_dir: str | Path) -> None:
        self._places = handoff.meeting_places(Path(origenerator_dir))
        handoff.say_a_session_is_starting(*self._places)

    def let_it_back(self) -> None:
        handoff.the_start_is_over(*self._places)


class _LeftWhereItIs(OffTheScreen):
    def __init__(self) -> None:
        self._places = ()


NO_OPEN_ORIGENERATOR = _LeftWhereItIs()


def off_the_screen_for_this_start(origenerator_dir: Path | None, *, opens_fun_time: bool) -> OffTheScreen:
    if opens_fun_time and origenerator_dir is not None:
        return OffTheScreen(origenerator_dir)
    return NO_OPEN_ORIGENERATOR


def claim_the_osr2(origenerator_dir: str | Path) -> None:
    handoff.claim_the_osr2(*handoff.meeting_places(Path(origenerator_dir)))
