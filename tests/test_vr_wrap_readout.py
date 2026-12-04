from __future__ import annotations

from app_support.vr_projection import Projection

from fun_time_vr.wrap_readout import READOUT_EVERY_S, WrapReadout, label, readout
from fun_time_vr.wraps import immersive_wrap


def test_every_projection_is_named_in_the_apps_own_words():
    assert {projection: label(projection) for projection in tuple(Projection)} == {
        Projection.FLAT: "Flat",
        Projection.EQUIRECT_180_SBS: "Equirectangular",
        Projection.FISHEYE_180_SBS: "Fisheye",
        Projection.FISHEYE_200_STEREOGRAPHIC_SBS: "Stereographic",
        Projection.FISHEYE_200_EQUISOLID_SBS: "Equisolid",
        Projection.RECTILINEAR_SBS: "Rectilinear",
        Projection.EQUIRECT_360: "360°",
        Projection.FISHEYE_190_SBS: "Fisheye 190",
        Projection.MKX200_SBS: "MKX200",
        Projection.FISHEYE_220_SBS: "Fisheye 220",
    }


def test_a_wrapped_frame_reads_its_projection_angle_and_height():
    wrap = immersive_wrap(Projection.FISHEYE_180_SBS, fov_deg=158.4, height=1.2)

    assert readout(Projection.FISHEYE_180_SBS, wrap) == "Fisheye · 158° · height 1.20"


def test_a_frame_nobody_dialed_reads_what_its_projection_carries():
    assert readout(Projection.EQUIRECT_180_SBS, immersive_wrap(Projection.EQUIRECT_180_SBS)) == "Equirectangular · 180° · height 1.00"


def test_a_flat_frame_and_the_360_read_their_name_alone():
    assert readout(Projection.FLAT, immersive_wrap(Projection.FLAT)) == "Flat"
    assert readout(Projection.EQUIRECT_360, immersive_wrap(Projection.EQUIRECT_360)) == "360°"


class TestWhenTheReadoutFlashes:
    def test_the_first_reading_flashes_at_once(self):
        assert WrapReadout().frame("Fisheye · 158° · height 1.20", now=0.0) == "Fisheye · 158° · height 1.20"

    def test_the_same_reading_again_flashes_nothing(self):
        flashing = WrapReadout()
        flashing.frame("Flat", now=0.0)

        assert flashing.frame("Flat", now=5.0) is None

    def test_a_change_inside_the_window_waits_for_it_and_flashes_once(self):
        flashing = WrapReadout()
        flashing.frame("Fisheye · 100° · height 1.00", now=0.0)

        held = flashing.frame("Fisheye · 101° · height 1.00", now=READOUT_EVERY_S / 2)
        flashed = flashing.frame("Fisheye · 103° · height 1.00", now=READOUT_EVERY_S)
        again = flashing.frame("Fisheye · 103° · height 1.00", now=READOUT_EVERY_S * 1.5)

        assert (held, flashed, again) == (None, "Fisheye · 103° · height 1.00", None)

    def test_nothing_to_read_flashes_nothing_and_forgets_the_last_reading(self):
        flashing = WrapReadout()
        flashing.frame("Flat", now=0.0)

        assert flashing.frame(None, now=1.0) is None
        assert flashing.frame("Flat", now=2.0) == "Flat"
