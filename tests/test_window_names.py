from __future__ import annotations

import pytest
from shared_ui.preview import Preview, window_title

from fun_time.window_names import (
    FIXED_TOPMOST_WINDOWS,
    MANAGED_WINDOWS,
    ORIGENERATOR_TITLE,
    ORIGENERATOR_WINDOW,
    is_origenerators_caption,
    visible_windows,
    window_is_topmost,
)


class TestRoleTopmost:
    @pytest.mark.parametrize("core_shows", [True, False])
    def test_every_window_with_its_own_rect_is_always_topmost(self, core_shows):
        for window_name in FIXED_TOPMOST_WINDOWS:
            assert window_is_topmost(window_name, core_shows=core_shows) is True, window_name

    def test_the_managed_windows_are_the_fixed_ones_and_core(self):
        assert set(MANAGED_WINDOWS) == {
            "portrait", "landscape", "main_funestra", "dashboard", ORIGENERATOR_WINDOW,
        }
        assert set(FIXED_TOPMOST_WINDOWS) == {"portrait", "landscape", "dashboard", "main_funestra"}

    def test_kino_and_genau_share_the_one_always_topmost_main_funestra(self):
        assert "main_funestra" in FIXED_TOPMOST_WINDOWS
        assert not {"kino", "genau"} & set(MANAGED_WINDOWS)


class TestVisibleRoles:
    def test_before_core_is_ready_every_window_but_core_shows(self):
        assert set(visible_windows(core_shows=False)) == set(FIXED_TOPMOST_WINDOWS)

    def test_once_core_is_ready_it_is_minimized_and_restored_with_the_rest(self):
        assert set(visible_windows(core_shows=True)) == set(MANAGED_WINDOWS)


class TestOrigeneratorRoles:
    def test_core_is_topmost_once_it_shows(self):
        assert window_is_topmost(ORIGENERATOR_WINDOW, core_shows=True) is True
        assert window_is_topmost(ORIGENERATOR_WINDOW, core_shows=False) is False

    def test_core_is_promoted_after_the_fixed_windows(self):
        assert MANAGED_WINDOWS[-1] == ORIGENERATOR_WINDOW


@pytest.mark.parametrize(("caption", "is_it"), [
    (ORIGENERATOR_TITLE, True),
    (window_title(ORIGENERATOR_TITLE, Preview(feature=None)), True),
    (window_title(ORIGENERATOR_TITLE, Preview(feature="a fabricated feature")), True),
    ("Origenerator loading", False),
    ("Origenerator Portrait", False),
    ("Origenerator Landscape", False),
    ("Slideshow", False),
])
def test_the_hosted_window_is_known_by_its_caption_or_by_the_one_a_preview_wears(
        caption, is_it):
    assert is_origenerators_caption(caption) is is_it
