from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from unittest.mock import patch


@contextmanager
def the_error_window_left_up() -> Iterator[list[str]]:
    shown: list[str] = []
    with patch("fun_time.error_window.show_error_in_a_process_of_its_own",
               side_effect=lambda _title, message, **_look: shown.append(message)):
        yield shown
