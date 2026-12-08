from __future__ import annotations

import contextlib
import logging
import subprocess
import sys
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from app_support.subprocess_utils import tie_to_this_process

from .checkout_overrides import sibling_checkouts_kwargs
from .child_launch import no_child_log, no_console_window
from .process_identity import NAMER
from .win32 import wait_for_window_by_title
from .window_layout import WindowRect

if TYPE_CHECKING:
    from PIL.Image import Image

logger = logging.getLogger(__name__)

TITLE = "Fun Time Core placeholder"
UP_WITHIN_S = 5.0


class Panels(Protocol):
    def follow(self, hear: Callable[[str], None]) -> None: ...

    def let_go(self, hear: Callable[[str], None]) -> None: ...


@dataclass
class CorePlaceholder:
    process: subprocess.Popen | None
    hwnd: int
    showing: Panels | None = None

    def show(self, panel: str) -> None:
        with contextlib.suppress(OSError, ValueError):
            self.process.stdin.write(panel + "\n")
            self.process.stdin.flush()

    def take_it_down(self) -> None:
        if self.showing is not None:
            self.showing.let_go(self.show)
        if self.process is not None and self.process.poll() is None:
            self.process.kill()


NO_PLACEHOLDER = CorePlaceholder(None, 0)


def stand_unseen_over(rect: WindowRect, *, sibling_checkouts: str,
                      showing: Panels | None = None,
                      start: Callable[..., subprocess.Popen] = subprocess.Popen,
                      up_within_s: float = UP_WITHIN_S) -> CorePlaceholder:
    process = start(
        [NAMER.named_exe(sys.executable, "CorePlaceholder"), "-m", "fun_time.core_placeholder",
         str(rect.x), str(rect.y), str(rect.width), str(rect.height)],
        stdin=subprocess.PIPE, text=True, encoding="utf-8",
        **no_child_log(), **no_console_window(), **sibling_checkouts_kwargs(sibling_checkouts))
    tie_to_this_process(process)
    hwnd = wait_for_window_by_title(TITLE, timeout_s=up_within_s, exact=True, include_hidden=True)
    if not hwnd:
        logger.warning("The Core placeholder was not up within %.0fs; Fun Time opens without it",
                       up_within_s)
    placeholder = CorePlaceholder(process, hwnd, showing)
    if showing is not None:
        showing.follow(placeholder.show)
    return placeholder


def image_said(line: str) -> Image | None:
    from shared_ui.loading_panel import render  # noqa: PLC0415
    from shared_ui.loading_relay import panel_said  # noqa: PLC0415

    panel = panel_said(line)
    return None if panel is None else render(panel)


def keep_the_latest(lines: Iterable[str], said: list[str], arrived: Callable[[], None]) -> None:
    for line in lines:
        said[:] = [line.strip()]
        arrived()


def main(argv: list[str] | None = None) -> None:
    import tkinter as tk  # noqa: PLC0415

    from PIL import ImageTk  # noqa: PLC0415
    from shared_ui.palette import LOADING_GROUND, as_hex  # noqa: PLC0415

    x, y, width, height = (int(word) for word in (argv or sys.argv[1:])[:4])
    root = tk.Tk()
    root.withdraw()
    root.title(TITLE)
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.configure(bg=as_hex(LOADING_GROUND))
    root.geometry(f"{width}x{height}+{x}+{y}")
    drawing = tk.Label(root, bd=0, bg=as_hex(LOADING_GROUND))
    drawing.place(relx=0.5, rely=0.5, anchor="center")
    said: list[str] = []

    def draw_the_latest(_event=None) -> None:
        if said and (image := image_said(said[-1])) is not None:
            drawing.image = ImageTk.PhotoImage(image)
            drawing.configure(image=drawing.image)

    root.bind("<<Said>>", draw_the_latest)
    root.update()
    threading.Thread(target=keep_the_latest, daemon=True, name="placeholder-said",
                     args=(sys.stdin, said, lambda: root.event_generate("<<Said>>", when="tail"))
                     ).start()
    root.mainloop()


if __name__ == "__main__":
    main()
