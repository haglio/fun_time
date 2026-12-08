from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path

from app_support import osr2_hold
from funestra.file_channel import append_command
from funestra.funscript import PARK_TOUCH_WAIT_CAP_MS
from funestra.genau_controls import PLAY_WITHOUT_THE_OSR2
from funestra.main_hud import HOLD_VERB, OSR2_DRIVING

from .config import FunestraChannel
from .fun_time_funestras import FunTimeFunestra
from .funestra_status import ScriptedStatus
from .mode_plan import kino_shows
from .osr2_section import funestra_with_the_osr2

TCODE_OFF = "SET_TCODE_ENABLED 0"
TCODE_ON = "SET_TCODE_ENABLED 1"

_FLOWED_MS = 1_500


@dataclass(frozen=True)
class Osr2Turn:
    script: FunTimeFunestra | None = None
    hand_playing: bool = True
    hand_heard: bool = True
    held_at: str | None = None
    genau_plays_without_it: bool = False


class DeviceArbiter:
    def __init__(
        self,
        *,
        funestras: Mapping[FunTimeFunestra, FunestraChannel],
        scripted_status: Callable[[FunTimeFunestra], ScriptedStatus],
        genau: FunestraChannel,
        device_on: Callable[[], bool],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._funestras = dict(funestras)
        self._scripted_status = scripted_status
        self._genau_cmd_file = genau.cmd_file
        self._device_on = device_on
        self._clock = clock
        self._may_be_sending = {FunTimeFunestra.MAIN}
        self._statuses: dict[FunTimeFunestra, ScriptedStatus] = {}
        self._hand_has_the_stretch_of: FunTimeFunestra | None = None
        self._park_touch_deadline: float | None = None
        self._stated: Osr2Turn | None = None

    def sync(self, main_mode: str, *, paused: bool,
             control: str = OSR2_DRIVING, holder: FunTimeFunestra = FunTimeFunestra.MAIN) -> None:
        turn = self._turn(main_mode, paused=paused, control=control, holder=holder)
        if not self._device_on():
            turn = replace(turn, hand_playing=False, held_at=None, genau_plays_without_it=not paused)
        if turn != self._stated and self._state(turn):
            self._stated = turn

    def follow(self, state) -> None:
        main_mode, paused, control, holder = who_drives_the_osr2(state)
        self.sync(main_mode, paused=paused, control=control, holder=holder)

    def _turn(self, main_mode: str, *, paused: bool, control: str,
              holder: FunTimeFunestra) -> Osr2Turn:
        if control in HOLD_VERB:
            return self._with_no_handoff(_held_while_the_hud_still_draws_the_hand(
                HOLD_VERB[control], paused=paused))
        if paused:
            return self._with_no_handoff(Osr2Turn(
                hand_playing=False, held_at=osr2_hold.PARK))
        if holder is FunTimeFunestra.MAIN and not kino_shows(main_mode):
            return self._with_no_handoff(Osr2Turn())
        self._may_be_sending.add(holder)
        if self._script_takes_it(holder):
            return Osr2Turn(script=holder, hand_playing=False)
        return Osr2Turn()

    def _with_no_handoff(self, turn: Osr2Turn) -> Osr2Turn:
        self._hand_has_the_stretch_of = None
        self._park_touch_deadline = None
        return turn

    def _script_takes_it(self, holder: FunTimeFunestra) -> bool:
        previous = self._statuses.get(holder)
        status = self._scripted_status(holder)
        self._statuses[holder] = status
        flowed_into_the_scripts_turn = (
            status.funscript_driving and self._hand_has_the_stretch_of is holder
            and previous is not None
            and abs(status.position_ms - previous.position_ms) < _FLOWED_MS)
        holding = (flowed_into_the_scripts_turn
                   and self._the_blue_ending_the_trace_drew_lies_ahead(status))
        if not holding:
            self._park_touch_deadline = None
        takes_it = status.funscript_driving and not holding
        self._hand_has_the_stretch_of = None if takes_it else holder
        return takes_it

    def _state(self, turn: Osr2Turn) -> bool:
        stops, starts = self._stops_and_starts(turn)
        stopped = [append_command(path, verb) for path, verb in stops]
        if not all(stopped):
            return False
        started = [append_command(path, verb) for path, verb in starts]
        return all(started)

    def _stops_and_starts(self, turn: Osr2Turn) -> tuple[list[tuple[Path, str]], ...]:
        genau = self._genau_cmd_file
        stops = [(self._funestras[funestra].cmd_file, TCODE_OFF) for funestra in FunTimeFunestra
                 if funestra in self._may_be_sending and funestra is not turn.script]
        starts: list[tuple[Path, str]] = []
        if turn.hand_heard:
            starts.append((genau, TCODE_ON))
        else:
            stops.append((genau, TCODE_OFF))
        if turn.hand_playing:
            starts.append((genau, "RESUME"))
        else:
            stops.append((genau, "PAUSE"))
        if turn.genau_plays_without_it != self._genau_plays_without_it:
            plays = (genau, f"{PLAY_WITHOUT_THE_OSR2} {int(turn.genau_plays_without_it)}")
            (starts if turn.genau_plays_without_it else stops).append(plays)
        if turn.held_at is not None:
            starts.append((genau, turn.held_at))
        if turn.script is not None:
            starts.append((self._funestras[turn.script].cmd_file, TCODE_ON))
        return stops, starts

    @property
    def _genau_plays_without_it(self) -> bool:
        return self._stated is not None and self._stated.genau_plays_without_it

    def _the_blue_ending_the_trace_drew_lies_ahead(self, status: ScriptedStatus) -> bool:
        touch = status.handoff_touch_ms
        if touch is None or status.position_ms >= touch:
            return False
        now = self._clock()
        if self._park_touch_deadline is None:
            self._park_touch_deadline = now + PARK_TOUCH_WAIT_CAP_MS / 1000
        return now < self._park_touch_deadline


def _held_while_the_hud_still_draws_the_hand(held_at: str, *, paused: bool) -> Osr2Turn:
    return Osr2Turn(hand_playing=not paused, hand_heard=False, held_at=held_at)


def who_drives_the_osr2(state) -> tuple[str, bool, str, FunTimeFunestra]:
    return state.main_mode, state.omni_paused, state.osr2_control, funestra_with_the_osr2(state)
