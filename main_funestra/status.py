from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .nav_map import KinoNavMap


@dataclass(frozen=True)
class LibraryStatus:
    compilation: str = ""
    other_versions: int = 0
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
        "other_versions": str(library.other_versions),
        "nav_map": library.nav_map.text(),
        "loop": library.loop,
        "coming": "" if library.coming is None else str(library.coming),
    }
