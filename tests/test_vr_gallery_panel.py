from __future__ import annotations

from app_support.frame_channel import FrameWriter
from funestra.file_channel import consume_command_file

from fun_time_vr.gallery_panel import (
    HOSTED_RELEASE,
    QUIET_S,
    TOKEN,
    GalleryPanel,
    event_line,
    hover_line,
    scroll_line,
)
from fun_time_vr.pointer import DRAG, PRESS, RELEASE, RIGHT_CLICK, PressEvent
from fun_time_vr.stick_scrolling import WHEEL_NOTCH

_FRAMES = "frames.bin"
_INPUT = "input.txt"


def _panel(folder) -> GalleryPanel:
    return GalleryPanel(frames_file=folder / _FRAMES, input_file=folder / _INPUT)


def _pixels(width: int, height: int, value: int) -> bytes:
    return bytes([value]) * (width * height * 4)


class TestWhereAPressLanded:
    def test_a_press_is_placed_on_the_frame_that_is_up(self):
        event = PressEvent(kind=PRESS, screen="gallery", u=0.5, v=0.5)

        assert event_line(event, (800, 600)) == f"{PRESS} 400 300"

    def test_the_frame_is_measured_bottom_up_the_way_a_screen_is(self):
        top = PressEvent(kind=PRESS, screen="gallery", u=0.0, v=1.0)

        assert event_line(top, (800, 600)) == f"{PRESS} 0 0"

    def test_a_release_carries_no_pixel_at_all(self):
        assert event_line(PressEvent(kind=RELEASE, screen="gallery"),
                          (800, 600)) == HOSTED_RELEASE

    def test_a_drag_is_placed_like_a_press(self):
        event = PressEvent(kind=DRAG, screen="gallery", u=1.0, v=0.0)

        assert event_line(event, (800, 600)) == f"{DRAG} 799 599"

    def test_a_right_click_is_placed_like_a_press(self):
        event = PressEvent(kind=RIGHT_CLICK, screen="gallery", u=0.5, v=0.5)

        assert event_line(event, (800, 600)) == f"{RIGHT_CLICK} 400 300"


class TestTheChannelTheFrameArrivesThrough:
    def test_the_last_frame_written_is_the_one_read(self, tmp_path):
        panel = _panel(tmp_path)
        writer = FrameWriter(tmp_path / _FRAMES, max_pixels=64)
        try:
            writer.write(TOKEN, 4, 2, _pixels(4, 2, 7))

            assert panel.frame() == (4, 2, _pixels(4, 2, 7))
        finally:
            writer.close()
            panel.close()

    def test_the_size_a_press_is_placed_on_is_the_size_that_arrived(self, tmp_path):
        panel = _panel(tmp_path)
        writer = FrameWriter(tmp_path / _FRAMES, max_pixels=64)
        try:
            assert panel.size is None
            writer.write(TOKEN, 8, 4, _pixels(8, 4, 3))
            panel.frame()

            assert panel.size == (8, 4)

            panel.press(PressEvent(kind=PRESS, screen="gallery", u=0.5, v=0.5))
        finally:
            writer.close()
            panel.close()

        assert consume_command_file(tmp_path / _INPUT,
                                    uppercase=False) == [f"{PRESS} 4 2"]

    def test_a_press_before_any_frame_is_dropped(self, tmp_path):
        panel = _panel(tmp_path)
        try:
            panel.press(PressEvent(kind=PRESS, screen="gallery", u=0.5, v=0.5))
        finally:
            panel.close()

        assert consume_command_file(tmp_path / _INPUT, uppercase=False) == []


class TestSayingWhenTheAppHasGoneQuiet:
    def _panel(self, tmp_path):
        panel = _panel(tmp_path)
        writer = FrameWriter(tmp_path / _FRAMES, max_pixels=4)
        writer.write(TOKEN, 2, 2, _pixels(2, 2, 7))
        assert panel.frame(now=0.0) is not None
        return panel, writer

    def test_nothing_is_said_while_it_keeps_answering(self, tmp_path):
        panel, writer = self._panel(tmp_path)
        panel.send(hover_line(1, 1))

        writer.write(TOKEN, 2, 2, _pixels(2, 2, 9))
        panel.frame(now=QUIET_S * 2)

        assert panel.silence_only_the_room_can_report(now=QUIET_S * 2) is None

    def test_a_silence_with_presses_waiting_is_said_once(self, tmp_path):
        panel, _writer = self._panel(tmp_path)
        panel.send(hover_line(1, 1))
        assert panel.silence_only_the_room_can_report(now=QUIET_S) is None

        said = panel.silence_only_the_room_can_report(now=QUIET_S * 2)

        assert said is not None, said
        assert "1 lines" in said, said
        assert panel.silence_only_the_room_can_report(now=QUIET_S * 2 + 1) is None, "it said the same thing twice"

    def test_the_presses_file_is_not_read_while_the_app_answered_within_the_quiet_spell(
            self, tmp_path, monkeypatch):
        panel, writer = self._panel(tmp_path)
        panel.send(hover_line(1, 1))
        read = []
        monkeypatch.setattr(panel, "_lines_waiting", lambda: read.append(1) or 1)

        for tick in range(30):
            panel.silence_only_the_room_can_report(now=tick * QUIET_S / 30)
        panel.close()
        writer.close()

        assert read == []

    def test_a_press_just_sent_to_an_app_whose_screen_had_not_changed_is_not_a_silence(
            self, tmp_path):
        panel, _writer = self._panel(tmp_path)
        assert panel.silence_only_the_room_can_report(now=37.0) is None
        panel.send(hover_line(1, 1))

        assert panel.silence_only_the_room_can_report(now=37.0) is None
        assert panel.silence_only_the_room_can_report(now=37.0 + QUIET_S) is not None

    def test_presses_the_app_keeps_reading_are_not_a_silence_however_long_they_go_on(
            self, tmp_path):
        panel, _writer = self._panel(tmp_path)

        for second in range(60):
            panel.send(hover_line(second, 1))
            assert panel.silence_only_the_room_can_report(now=QUIET_S + second) is None
            consume_command_file(tmp_path / _INPUT, uppercase=False)
            assert panel.silence_only_the_room_can_report(now=QUIET_S + second + 0.5) is None

    def test_the_presses_file_is_not_read_again_once_the_app_has_read_every_press(
            self, tmp_path, monkeypatch):
        panel, writer = self._panel(tmp_path)
        panel.send(hover_line(1, 1))
        read = []
        monkeypatch.setattr(panel, "_lines_waiting", lambda: read.append(1) or 0)

        for tick in range(30):
            panel.silence_only_the_room_can_report(now=QUIET_S + tick)
        panel.close()
        writer.close()

        assert read == [1]

    def test_a_silence_with_nothing_waiting_is_not_a_silence(self, tmp_path):
        panel, _writer = self._panel(tmp_path)

        assert panel.silence_only_the_room_can_report(now=QUIET_S + 1) is None


    def test_an_app_that_has_published_nothing_at_all_is_said_once(self, tmp_path):
        panel = _panel(tmp_path)
        assert panel.frame(now=0.0) is None

        said = panel.silence_only_the_room_can_report(now=QUIET_S + 1)

        assert said is not None
        assert panel.silence_only_the_room_can_report(now=QUIET_S + 2) is None, "it said the same thing twice"


class TestTheOtherWaysTheRoomReachesIt:
    def test_a_hover_carries_the_pixel_the_laser_rests_on(self):
        assert hover_line(12, 34) == "hover 12 34"

    def test_a_scroll_carries_the_notches_a_wheel_would_have_turned(self):
        assert scroll_line(-WHEEL_NOTCH) == f"scroll {-WHEEL_NOTCH}"

