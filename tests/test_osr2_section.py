from __future__ import annotations

from dataclasses import dataclass

import pytest
from app_support.osr2_device import Osr2Mode
from funestra.drive_layout import MAX_INTENSITY
from funestra.hud_button import Button
from funestra.hud_icons import shared_icon
from funestra.hud_kinds import HudFacts, HudKind, hud_rows, osr2_button
from funestra.main_hud import (
    FUNSCRIPTS_ON_OFF,
    OSR2_CONTROL_BUTTONS,
    OSR2_DRIVING,
    OSR2_PARKED,
    OSR2_RETRACTED,
    main_hud_text,
    osr2_controls,
    read_main_hud,
)
from funestra.main_hud_painter import MainHud, hud_xy
from funestra.modes import MainMode, Osr2State
from funestra.osr2_part_painter import Osr2PartPainter
from funestra.osr2_turns import ScriptedStatus
from funestra.osr2_visualizer import DriveHud
from funestra.robot_hand import WaveformShape

from fun_time.fun_time_funestras import FunTimeFunestra
from fun_time.main_funestra_hud import osr2_state
from fun_time.osr2_section import Osr2PartFacts, osr2_part


@dataclass(frozen=True)
class PartSetup:
    main_mode: MainMode = MainMode.KINO
    control: str = OSR2_DRIVING
    learned: bool = False
    shape: str = "sine"
    broker: bool = True
    robot_hand_off: bool = False
    funscripts_on: bool = True


def _part(holder: FunTimeFunestra = FunTimeFunestra.MAIN, setup: PartSetup | None = None):
    setup = setup or PartSetup()
    return osr2_part(holder, Osr2PartFacts(
        main_mode=setup.main_mode, osr2=Osr2State.ROBOT_HAND, control=setup.control, paused=False,
        learned=setup.learned, shape=setup.shape, broker=setup.broker, max_intensity=100,
        robot_hand_off=setup.robot_hand_off, funscripts_on=setup.funscripts_on,
    ))


def _button(part, action: str) -> Button:
    return next(b for row in part.osr2_rows for b in row if b.command == action)


def _actions(part) -> list[str]:
    return [b.command for row in part.osr2_rows for b in row if b.command]


class TestTheOsr2Switch:
    def test_it_is_there_whichever_funestra_has_the_osr2_in_either_mode(self):
        for holder in FunTimeFunestra:
            for mode in MainMode:
                assert OSR2_CONTROL_BUTTONS[OSR2_PARKED] in _actions(_part(holder, PartSetup(main_mode=mode)))

    def test_it_is_on_while_driving_and_a_press_parks(self):
        assert _button(_part(setup=PartSetup(control=OSR2_DRIVING)), OSR2_CONTROL_BUTTONS[OSR2_PARKED]).lit

    @pytest.mark.parametrize("control", [OSR2_PARKED, OSR2_RETRACTED])
    def test_it_is_off_while_held_and_a_press_drives(self, control):
        assert not _button(_part(setup=PartSetup(control=control)), OSR2_CONTROL_BUTTONS[OSR2_DRIVING]).lit

    def test_the_part_says_what_the_room_is_doing_to_the_osr2(self):
        assert _part(setup=PartSetup(control=OSR2_PARKED)).osr2_control == OSR2_PARKED


class TestTheRowThatAimsTheDevice:
    def test_the_funscript_button_lights_while_funscripts_are_on(self):
        assert _button(_part(), FUNSCRIPTS_ON_OFF).lit
        assert not _button(_part(setup=PartSetup(funscripts_on=False)), FUNSCRIPTS_ON_OFF).lit

    def test_the_robot_hand_off_button_lights_while_genau_says_the_hand_is_off(self):
        off = _button(_part(setup=PartSetup(robot_hand_off=True)), "robot_hand_off")

        assert off.lit
        assert not _button(_part(), "robot_hand_off").lit

    def test_human_inspired_motion_follows_the_switch_and_wears_the_stick_figure(self):
        resting = _button(_part(), "robot_hand_learned_on")
        lit = _button(_part(setup=PartSetup(learned=True)), "robot_hand_learned_on")

        assert resting.icon == shared_icon("human")
        assert (resting.lit, lit.lit) == (False, True)
        assert (lit.favorite, lit.warn, lit.hold) == (False, False, False)

    def test_the_waveform_button_names_the_waveform(self):
        assert _button(_part(setup=PartSetup(shape="rounded_square")), "robot_hand_cycle_shape").tooltip == "Waveform: Square"

    def test_the_waveform_button_wears_the_waveform_the_motion_is_in(self):
        faces = {_button(_part(setup=PartSetup(shape=shape.value)), "robot_hand_cycle_shape").icon
                 for shape in WaveformShape}

        assert len(faces) == len(WaveformShape)

    def test_rides_on_the_dashboard_s_part_never_on_the_main_hud(self):
        console = [b.command for row in hud_rows(HudKind.MAIN, HudFacts(main_mode=MainMode.KINO))
                   for b in row]

        assert "robot_hand_park" in _actions(_part())
        assert "robot_hand_park" not in console


class TestTheWordTheSessionPublishesAndThePainterTogether:
    @staticmethod
    def _painted_from_what_the_session_publishes(main_mode: MainMode, *, funscript_driving: bool, max_intensity: int = 100,
                 tmp_path):
        part = osr2_part(FunTimeFunestra.MAIN, Osr2PartFacts(
            main_mode=main_mode, control=OSR2_DRIVING, paused=False,
            osr2=osr2_state(main_mode=main_mode, osr2_mode=Osr2Mode.CONTROLLED,
                            scripted=ScriptedStatus(funscript_driving=funscript_driving)),
            learned=False, shape="sine", broker=True, max_intensity=max_intensity,
        ))
        published = tmp_path / "dashboard_osr2.json"
        published.write_text(main_hud_text(part), encoding="utf-8")
        painter = Osr2PartPainter()
        painter.rgba(MainHud(main_hud_model=read_main_hud(published), drive=DriveHud(
            speed=50, amplitude=60, center=50, waveform=tuple(0.5 for _ in range(80)))))
        return painter

    @staticmethod
    def _readouts_own(painter):
        return [track for track in painter.tracks
                if track.axis != MAX_INTENSITY and track.handle_of is None]

    @staticmethod
    def _center(rect):
        left, top = hud_xy()
        x, y, w, h = rect
        return left + x + w // 2, top + y + h // 2

    def test_a_funscript_on_the_parked_main_funestra_leaves_genaus_readout_pressable(self, tmp_path):
        painter = self._painted_from_what_the_session_publishes(
            MainMode.GENAU, funscript_driving=True, tmp_path=tmp_path)

        marks = {b.command: r for r, b in painter.buttons
                 if b.command.startswith(("robot_hand_amplitude", "robot_hand_center", "robot_hand_speed"))}
        assert marks, "the readout drew no marks to press"
        for action, rect in marks.items():
            assert painter.press_at(*self._center(rect)) == action
        for track in self._readouts_own(painter):
            painter.press_at(*self._center(track.rect))
            assert painter.holding, f"the {track.axis} band at {track.rect} refused a press"

    def test_kino_never_puts_genaus_motion_on_the_device_during_a_funscripts_turn(self, tmp_path):
        painter = self._painted_from_what_the_session_publishes(
            MainMode.KINO, funscript_driving=True, tmp_path=tmp_path)

        for track in self._readouts_own(painter):
            assert painter.press_at(*self._center(track.rect)) == ""
            assert not painter.holding

    def test_the_max_intensity_holds_a_funscripts_turn_down_too_so_it_stays_pressable(self, tmp_path):
        painter = self._painted_from_what_the_session_publishes(
            MainMode.KINO, funscript_driving=True, max_intensity=50, tmp_path=tmp_path)
        (max_intensity,) = [track for track in painter.tracks if track.axis == MAX_INTENSITY]

        assert painter.press_at(*self._center(max_intensity.rect)).startswith("max_intensity_")


class TestTheBroker:
    @pytest.mark.parametrize("running", [True, False])
    def test_the_part_wears_funestras_broker_button_as_the_broker_stands(self, running):
        assert _part(setup=PartSetup(broker=running)).osr2_controls == osr2_controls(broker_running=running)


class TestTheOsr2Button:
    def test_is_lit_on_the_funestra_that_has_the_osr2_and_says_so(self):
        button = osr2_button(FunTimeFunestra.PORTRAIT.label, has_it=True)

        assert button.lit is True
        assert button.tooltip == "This Funestra has the OSR2 — it follows this Funestra's funscripts"

    def test_offers_the_osr2_on_every_other_funestra(self):
        button = osr2_button(FunTimeFunestra.LANDSCAPE.label, has_it=False)

        assert (button.command, button.lit) == ("landscape_take_osr2", False)
        assert button.tooltip == "Take over the OSR2 — it follows this Funestra's funscripts"
