from __future__ import annotations

import pytest
from funestra.main_hud import kino_shows

from fun_time.mode_plan import (
    MAIN_GENAU_MODE,
    MAIN_KINO_MODE,
    MAIN_MODES,
    STARTUP_MAIN_MODE,
    build_mode_switch_plan,
    show_verb,
)


def test_a_session_is_built_in_kino_mode():
    assert STARTUP_MAIN_MODE == "kino"


def test_main_funestra_displays_in_kino_mode_alone():
    assert kino_shows("kino") is True
    assert kino_shows("genau") is False


def test_the_verb_each_mode_says_to_the_main_funestra():
    assert (show_verb("kino"), show_verb("genau")) == ("SHOW kino", "SHOW genau")


def test_kino_to_genau_gives_genau_the_window():
    plan = build_mode_switch_plan(current_mode="kino", target_mode="genau")
    assert plan.target_mode == "genau"
    assert plan.is_transition is True
    assert plan.show_cmd == "SHOW genau"


def test_genau_to_kino_gives_kino_the_window():
    plan = build_mode_switch_plan(current_mode="genau", target_mode="kino")
    assert plan.is_transition is True
    assert plan.show_cmd == "SHOW kino"


def test_same_mode_is_noop():
    for mode in ("kino", "genau"):
        plan = build_mode_switch_plan(current_mode=mode, target_mode=mode)
        assert plan.is_transition is False
        assert plan.show_cmd is None


def test_a_mode_that_is_not_the_main_funestras_is_refused():
    with pytest.raises(ValueError, match="Not a Main Funestra mode: 'origenerator'"):
        build_mode_switch_plan(current_mode="kino", target_mode="origenerator")


def test_the_main_funestras_modes_are_the_two():
    assert MAIN_MODES == (MAIN_KINO_MODE, MAIN_GENAU_MODE)
