from __future__ import annotations

from pathlib import Path

import pytest
from shared_ui.alert import Level
from shared_ui.testing import alert_shown

from fun_time import may_it_open
from fun_time.config import load_config
from fun_time.single_instance import ANOTHER_COPY_IS_RUNNING, the_one_sessions_mutex
from tests.monitors import LANDSCAPE_MONITOR, PORTRAIT_MONITOR, only_these_monitors


class Claims:
    def __init__(self, handle: int | None) -> None:
        self.handle = handle
        self.asked: list[tuple[str, str]] = []
        self.let_go: list[int | None] = []

    def claim_or_ask(self, name: str, said: str, **_how) -> int | None:
        self.asked.append((name, said))
        return self.handle


def _asked(cfg_path: Path, claims: Claims) -> int:
    return may_it_open.main(["--config", str(cfg_path)], claim_or_ask=claims.claim_or_ask,
                             let_go=claims.let_go.append)


def test_asks_him_about_the_session_fun_time_itself_would_claim(cfg_path: Path):
    claims = Claims(handle=7)

    _asked(cfg_path, claims)

    assert claims.asked == [(the_one_sessions_mutex(load_config(cfg_path)), ANOTHER_COPY_IS_RUNNING)]


def test_once_he_keeps_the_other_copy_it_answers_that_it_runs_on(cfg_path: Path):
    assert _asked(cfg_path, Claims(handle=None)) == may_it_open.STAYS_CLOSED


def test_with_the_session_free_it_lets_it_go_for_fun_time_to_claim(cfg_path: Path):
    claims = Claims(handle=7)

    answer = _asked(cfg_path, claims)

    assert (answer, claims.let_go) == (0, [7])


@pytest.mark.parametrize(("here", "missing"), [
    (LANDSCAPE_MONITOR, "portrait"),
    (PORTRAIT_MONITOR, "landscape"),
])
def test_with_a_monitor_missing_it_says_which_and_stays_closed_without_asking_about_another_copy(
        cfg_path: Path, monkeypatch, here, missing):
    only_these_monitors(monkeypatch, here)
    claims = Claims(handle=7)

    with alert_shown() as shown:
        answer = _asked(cfg_path, claims)

    assert (answer, claims.asked) == (may_it_open.STAYS_CLOSED, [])
    assert shown.call_args.args == (
        "Fun Time", f"The {missing} monitor is missing. Fun Time needs both monitors to open.")
    assert shown.call_args.kwargs["level"] is Level.WARNING
