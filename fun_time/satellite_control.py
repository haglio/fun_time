from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

from funestra.osr2_turns import ScriptedStatus, scripted_fields
from funestra.status import parse_status

from .status_values import read_status_values


@dataclass(frozen=True)
class SatelliteStatus(ScriptedStatus):
    volume: int | None = None
    muted: bool | None = None

    @property
    def fraction(self) -> float | None:
        if self.duration_ms <= 0:
            return None
        return self.position_ms / self.duration_ms


def read_satellite_status(status_file: Path, *,
                          fallback: SatelliteStatus | None = None) -> SatelliteStatus:
    try:
        return _satellite_status_from(read_status_values(Path(status_file)))
    except (OSError, ValueError):
        return fallback or SatelliteStatus()


def _satellite_status_from(fields: dict) -> SatelliteStatus:
    return SatelliteStatus(
        **asdict(parse_status(fields)),
        **scripted_fields(fields),
        volume=int(fields["volume"]) if fields.get("volume", "").strip().isdigit() else None,
        muted={"1": True, "0": False}.get(fields.get("muted", "").strip()),
    )


def published_satellite_status(status_file: Path) -> SatelliteStatus | None:
    try:
        fields = read_status_values(Path(status_file))
        return _satellite_status_from(fields) if "speed" in fields else None
    except (OSError, ValueError):
        return None


