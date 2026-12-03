from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from fun_time.modes import VideoShapes
from fun_time.vr_videos import keep_shapes


def test_the_desktop_narrows_a_playlist_without_loading_the_headset():
    probe = "import sys, fun_time.modes; print('fun_time_vr' in sys.modules)"

    result = subprocess.run([sys.executable, "-c", probe],
                            capture_output=True, text=True, check=True)

    assert result.stdout.strip() == "False"


class TestKeepShapes:
    def _paths(self, tmp_path: Path) -> tuple[list[str], Path]:
        vr_dir = tmp_path / "vr"
        return [str(vr_dir / "wrap.mp4"), str(tmp_path / "flat" / "screen.mp4")], vr_dir

    def test_both_shapes_keeps_everything(self, tmp_path: Path):
        paths, vr_dir = self._paths(tmp_path)

        assert keep_shapes(paths, vr_dirs=[vr_dir], plays_vr=True, plays_flat=True) == paths

    def test_vr_only_keeps_the_masters(self, tmp_path: Path):
        paths, vr_dir = self._paths(tmp_path)

        kept = keep_shapes(paths, vr_dirs=[vr_dir], plays_vr=True, plays_flat=False)

        assert kept == [paths[0]]

    def test_flat_only_keeps_the_others(self, tmp_path: Path):
        paths, vr_dir = self._paths(tmp_path)

        kept = keep_shapes(paths, vr_dirs=[vr_dir], plays_vr=False, plays_flat=True)

        assert kept == [paths[1]]

    def test_neither_shape_keeps_nothing(self, tmp_path: Path):
        paths, vr_dir = self._paths(tmp_path)

        assert keep_shapes(paths, vr_dirs=[vr_dir], plays_vr=False, plays_flat=False) == []


class TestVideoShapes:
    def test_a_session_with_no_vr_library_offers_no_choice(self):
        assert VideoShapes().offered is False

    def test_a_session_whose_sources_hold_both_offers_one(self, tmp_path: Path):
        assert VideoShapes(vr_dirs=str(tmp_path / "vr")).offered is True

    def test_a_session_with_no_vr_library_narrows_nothing_whatever_the_headset_left_on(self):
        paths = ["C:/v/flat/scene one.mp4", "C:/v/flat/scene two_180_sbs.mp4"]

        for plays_vr, plays_flat in ((True, False), (False, True), (False, False)):
            assert VideoShapes(plays_vr=plays_vr, plays_flat=plays_flat).keep(paths) == paths
