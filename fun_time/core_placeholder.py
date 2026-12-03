from __future__ import annotations

import logging
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass

from app_support.subprocess_utils import tie_to_this_process

from .checkout_overrides import sibling_checkouts_kwargs
from .child_launch import no_child_log, no_console_window
from .process_identity import NAMER
from .win32 import wait_for_window_by_title
from .window_layout import WindowRect

logger = logging.getLogger(__name__)

TITLE = "Fun Time Core placeholder"
UP_WITHIN_S = 5.0


@dataclass
class CorePlaceholder:
    process: subprocess.Popen | None
    hwnd: int

    def take_it_down(self) -> None:
        if self.process is not None and self.process.poll() is None:
            self.process.kill()


NO_PLACEHOLDER = CorePlaceholder(None, 0)


def stand_unseen_over(rect: WindowRect, *, sibling_checkouts: str,
                      start: Callable[..., subprocess.Popen] = subprocess.Popen,
                      up_within_s: float = UP_WITHIN_S) -> CorePlaceholder:
    process = start(
        [NAMER.named_exe(sys.executable, "CorePlaceholder"), "-m", "fun_time.core_placeholder",
         str(rect.x), str(rect.y), str(rect.width), str(rect.height)],
        **no_child_log(), **no_console_window(), **sibling_checkouts_kwargs(sibling_checkouts))
    tie_to_this_process(process)
    hwnd = wait_for_window_by_title(TITLE, timeout_s=up_within_s, exact=True, include_hidden=True)
    if not hwnd:
        logger.warning("The Core placeholder was not up within %.0fs; Fun Time opens without it",
                       up_within_s)
    return CorePlaceholder(process, hwnd)


def main(argv: list[str] | None = None) -> None:
    import tkinter as tk  # noqa: PLC0415

    from shared_ui.palette import LOADING_GROUND, as_hex  # noqa: PLC0415

    x, y, width, height = (int(word) for word in (argv or sys.argv[1:])[:4])
    root = tk.Tk()
    root.withdraw()
    root.title(TITLE)
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.configure(bg=as_hex(LOADING_GROUND))
    root.geometry(f"{width}x{height}+{x}+{y}")
    root.update()
    root.mainloop()


if __name__ == "__main__":
    main()
