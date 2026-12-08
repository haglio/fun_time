from __future__ import annotations

from pathlib import Path

from app_support.one_copy import ANOTHER_COPY_RUNS

from fun_time import another_copy
from fun_time.config import load_config
from fun_time.single_instance import the_one_sessions_mutex


def test_answers_that_another_copy_runs_while_its_session_is_held(cfg_path: Path):
    asked: list[str] = []

    def held(name: str) -> bool:
        asked.append(name)
        return True

    answer = another_copy.main(["--config", str(cfg_path)], held=held)

    assert (answer, asked) == (ANOTHER_COPY_RUNS, [the_one_sessions_mutex(load_config(cfg_path))])


def test_answers_that_none_runs_while_nobody_holds_the_session(cfg_path: Path):
    assert another_copy.main(["--config", str(cfg_path)], held=lambda name: False) == 0
