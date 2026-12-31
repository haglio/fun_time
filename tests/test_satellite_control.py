from __future__ import annotations

from unittest.mock import patch

from app_support.testing import no_wait_for_a_held_file

from fun_time import status_values
from fun_time.satellite_control import (
    SatelliteStatus,
    published_satellite_status,
    read_satellite_status,
)
from tests.crash_damage import Damage, every_damage


class TestReadSatelliteStatus:
    def test_parses_the_status_fields(self, tmp_path):
        status = tmp_path / "portrait_status.txt"
        status.write_text(
            "video=C:/clips/a.mp4\nposition_ms=1500\nduration_ms=5000\npaused=0\nlocked=1\n",
            encoding="utf-8",
        )

        s = read_satellite_status(status)

        assert s == SatelliteStatus(
            video="C:/clips/a.mp4",
            position_ms=1500,
            duration_ms=5000,
            paused=False,
            locked=True,
        )

    def test_missing_file_is_an_empty_status(self, tmp_path):
        s = read_satellite_status(tmp_path / "nope.txt")
        assert s.video == ""
        assert s.duration_ms == 0
        assert s.paused is False

    def test_a_read_that_meets_the_funestra_replacing_the_file_reads_it_again(self, tmp_path):
        replaced = [PermissionError(13, "Permission denied"), "video=C:/clips/a.mp4\n"]
        with (patch("pathlib.Path.read_text", side_effect=replaced),
              no_wait_for_a_held_file()):
            assert read_satellite_status(tmp_path / "s.txt").video == "C:/clips/a.mp4"

    def test_a_file_held_past_every_reread_reads_empty(self, tmp_path, monkeypatch):
        def held(_path):
            raise PermissionError(13, "Permission denied")
        monkeypatch.setattr(status_values, "STATUS_VALUES", status_values.StatusValues(read=held))
        assert read_satellite_status(tmp_path / "s.txt") == SatelliteStatus()

    def test_a_file_that_cannot_be_read_reads_as_the_status_handed_as_fallback(self, tmp_path):
        last_known = SatelliteStatus(video="C:/clips/last.mp4")
        assert read_satellite_status(tmp_path, fallback=last_known) == last_known

    @every_damage
    def test_a_status_a_crash_damaged_reads_as_nothing_published(self, tmp_path, damage: Damage):
        status = tmp_path / "s.txt"
        status.write_bytes(damage(b"video=C:/clips/a.mp4\nposition_ms=1200\nspeed=1.0\n"))
        assert read_satellite_status(status).position_ms == 0
        assert published_satellite_status(status) is None

    def test_a_volume_that_is_not_a_number_reads_as_none(self, tmp_path):
        status = tmp_path / "s.txt"
        status.write_text("video=v\nvolume=loud\nmuted=maybe\n", encoding="utf-8")
        read = read_satellite_status(status)
        assert (read.volume, read.muted) == (None, None)

    def test_a_published_volume_and_mute_are_read(self, tmp_path):
        status = tmp_path / "s.txt"
        status.write_text("video=v\nvolume=35\nmuted=1\n", encoding="utf-8")
        read = read_satellite_status(status)
        assert (read.volume, read.muted) == (35, True)


    def test_a_status_file_with_no_speed_is_not_yet_published(self, tmp_path):
        status = tmp_path / "s.txt"
        status.write_text("video=v\n", encoding="utf-8")
        assert published_satellite_status(status) is None

    def test_a_status_file_with_a_speed_is_published(self, tmp_path):
        status = tmp_path / "s.txt"
        status.write_text("video=v\nspeed=1.5\n", encoding="utf-8")
        assert published_satellite_status(status).video == "v"

    def test_a_funestra_that_has_not_published_yet_is_not_waited_for(self, tmp_path, monkeypatch):
        reads = []

        def not_there(path):
            reads.append(path)
            raise FileNotFoundError(2, "No such file")
        monkeypatch.setattr(status_values, "STATUS_VALUES",
                            status_values.StatusValues(read=not_there))
        assert read_satellite_status(tmp_path / "s.txt") == SatelliteStatus()
        assert len(reads) == 1

    def test_fraction_is_position_over_duration(self, tmp_path):
        status = tmp_path / "s.txt"
        status.write_text("video=v\nposition_ms=2000\nduration_ms=8000\npaused=0\nlocked=0\n", encoding="utf-8")
        assert read_satellite_status(status).fraction == 0.25

    def test_fraction_is_none_without_a_known_duration(self, tmp_path):
        status = tmp_path / "s.txt"
        status.write_text("video=v\nposition_ms=0\nduration_ms=0\npaused=0\nlocked=0\n", encoding="utf-8")
        assert read_satellite_status(status).fraction is None
