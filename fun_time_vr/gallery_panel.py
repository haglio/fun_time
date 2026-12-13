from __future__ import annotations

from pathlib import Path

from app_support.frame_channel import FrameReader
from funestra.file_channel import append_command

from .pointer import RELEASE, PressEvent, surface_pixel

HOSTED_RELEASE = "release"
HOVER = "hover"
SCROLL = "scroll"

TOKEN = 0

QUIET_S = 5.0


def event_line(event: PressEvent, size: tuple[int, int]) -> str:
    if event.kind == RELEASE:
        return HOSTED_RELEASE
    x, y = surface_pixel(event.u, event.v, size)
    return f"{event.kind} {x} {y}"


def hover_line(x: int, y: int) -> str:
    return f"{HOVER} {x} {y}"


def scroll_line(delta: int) -> str:
    return f"{SCROLL} {delta}"


class GalleryPanel:
    def __init__(self, *, frames_file: Path, input_file: Path) -> None:
        self._input = Path(input_file)
        self._frames = FrameReader(Path(frames_file))
        self._size: tuple[int, int] | None = None
        self._answered_at: float | None = None
        self._looked_since: float | None = None
        self._said_it_went_quiet = False
        self._sent_since_all_was_read = False
        self._unread_since: float | None = None

    @property
    def size(self) -> tuple[int, int] | None:
        return self._size

    def frame(self, now: float | None = None) -> tuple[int, int, bytes] | None:
        frame = self._frames.latest(TOKEN)
        if now is not None and self._looked_since is None:
            self._looked_since = now
        if frame is not None:
            self._size = (frame[0], frame[1])
            if now is not None:
                self._answered_at = now
                self._said_it_went_quiet = False
        return frame

    def silence_only_the_room_can_report(self, now: float) -> str | None:
        if self._said_it_went_quiet:
            return None
        if self._answered_at is None:
            if self._looked_since is None or now - self._looked_since < QUIET_S:
                return None
            self._said_it_went_quiet = True
            return (f"The hosted app has published no frame at all in "
                    f"{now - self._looked_since:.0f}s, so its screen in the room "
                    f"is blank")
        if now - self._answered_at < QUIET_S:
            return None
        waiting = self._lines_left_unread(now)
        if not waiting:
            return None
        self._said_it_went_quiet = True
        return (f"The hosted app has gone quiet: no new frame for "
                f"{now - self._answered_at:.0f}s and {waiting} lines of the room's "
                f"presses unread in {self._input}")

    def _lines_left_unread(self, now: float) -> int:
        if not self._sent_since_all_was_read:
            return 0
        waiting = self._lines_waiting()
        if not waiting:
            self._sent_since_all_was_read = False
            self._unread_since = None
            return 0
        if self._unread_since is None:
            self._unread_since = now
        return waiting if now - self._unread_since >= QUIET_S else 0

    def _lines_waiting(self) -> int:
        try:
            return len(self._input.read_text(encoding="utf-8").splitlines())
        except OSError:
            return 0

    def send(self, line: str) -> None:
        append_command(self._input, line)
        self._sent_since_all_was_read = True

    def press(self, event: PressEvent) -> None:
        no_frame_has_said_how_big_the_window_is = self._size is None
        if no_frame_has_said_how_big_the_window_is:
            return
        self.send(event_line(event, self._size))

    def close(self) -> None:
        self._frames.close()
