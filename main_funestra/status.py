from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .nav_map import KinoNavMap


@dataclass(frozen=True)
class LibraryStatus:
    compilation: str = ""
    has_compilation: bool = False
    has_other_versions: bool = False
    other_versions: int = 0
    jump_to: str = ""
    nav_map: KinoNavMap = field(default_factory=KinoNavMap)
    loop: str = ""
    coming: Path | None = None


def _range_a_restart_hands_back(snippet) -> tuple[int, int]:
    return snippet.bounds or (0, 0)


def status_fields(snippet, library: LibraryStatus | None = None) -> dict[str, str]:
    library = library or LibraryStatus()
    snippet_in_ms, snippet_out_ms = _range_a_restart_hands_back(snippet)
    return {
        "snippet_state": str(snippet.state),
        "snippet_in_ms": str(int(snippet_in_ms)),
        "snippet_out_ms": str(int(snippet_out_ms)),
        "compilation": library.compilation,
        "has_compilation": "1" if library.has_compilation else "0",
        "has_other_versions": "1" if library.has_other_versions else "0",
        "jump_to": library.jump_to,
        "other_versions": str(library.other_versions),
        "nav_map": library.nav_map.text(),
        "loop": library.loop,
        "coming": "" if library.coming is None else str(library.coming),
    }
