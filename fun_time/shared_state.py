from __future__ import annotations

import configparser
import io
import logging
from dataclasses import dataclass, field, fields, replace
from enum import Enum
from pathlib import Path

from app_support.file_channel import read_whole
from funestra.flick_advance import FlickAdvanceState
from funestra.hud_place import HudPlace
from funestra.main_hud import OSR2_DRIVING
from funestra.modes import LengthMode, MainMode, read_mode
from funestra.robot_hand import FULL_INTENSITY, RobotHandState
from funestra.robot_hand_settings import RobotHandSettings

from .audio_volume import MAX_VOLUME
from .crown import Crown
from .fun_time_funestras import FunTimeFunestra
from .mode_plan import STARTUP_MAIN_MODE
from .polled_files import READER_HOLD_BUDGET_S, FileStamp, file_stamp, replace_despite_readers

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SatelliteState:
    hud: HudPlace = field(default_factory=HudPlace)
    volume: int = MAX_VOLUME
    muted: bool = True


def _the_files_spelling(name: str, funestra: FunTimeFunestra) -> str:
    return f"{funestra.label}_{name}"


@dataclass
class BridgeState:
    portrait: SatelliteState = field(default_factory=SatelliteState)
    landscape: SatelliteState = field(default_factory=SatelliteState)
    main_mode: MainMode = STARTUP_MAIN_MODE
    origenerator_core_ready: bool = False
    main_favorites_filter: bool = False
    main_hud: HudPlace = field(default_factory=HudPlace)
    omni_paused: bool = False
    main_latest: bool = False
    main_shuffle_seed: int = 0
    main_length_mode: LengthMode = LengthMode.MIXED
    main_enhanced_filter: bool = False
    main_plays_vr: bool = True
    main_plays_flat: bool = True
    main_plays_portrait: bool = True
    main_plays_landscape: bool = True
    genau_latest: bool = False
    genau_plays_vr: bool = True
    genau_plays_flat: bool = True
    genau_plays_portrait: bool = True
    genau_plays_landscape: bool = True
    genau_favorites_filter: bool = False
    genau_enhanced_filter: bool = False
    active_funestra: int = int(FunTimeFunestra.MAIN)
    core_named_last: bool = False
    volume: int = MAX_VOLUME
    muted: bool = False
    max_intensity: int = FULL_INTENSITY
    funscripts_on: bool = True
    main_speed: float = 1.0
    main_locked: bool = True
    main_snippet_video: str = ""
    main_snippet_bounds_ms: str = ""
    genau_speed: int = RobotHandState().speed
    genau_amplitude: int = RobotHandState().amplitude
    genau_center: int = RobotHandState().center
    genau_shape: str = RobotHandState().shape.value
    genau_flick_seconds: int = FlickAdvanceState().interval
    genau_learned: bool = False
    genau_robot_hand_off: bool = False
    genau_locked: bool = True
    main_shown_by: str = ""
    origenerators_map: str = ""
    origenerators_column: str = ""
    mic_muted: bool = False
    headset_layout: str = ""
    osr2_control: str = OSR2_DRIVING
    crowned: Crown = Crown.MAIN
    main_fills_height: bool = False
    majority: Crown = Crown.PORTRAIT
    osr2_funestra: int = 1

    def satellite(self, funestra: FunTimeFunestra) -> SatelliteState:
        return self.portrait if FunTimeFunestra(funestra) is FunTimeFunestra.PORTRAIT else self.landscape

    def with_satellite(self, funestra: FunTimeFunestra, **changes) -> BridgeState:
        satellite = replace(self.satellite(funestra), **changes)
        if FunTimeFunestra(funestra) is FunTimeFunestra.PORTRAIT:
            return replace(self, portrait=satellite)
        return replace(self, landscape=satellite)

    @property
    def robot_hand(self) -> RobotHandSettings:
        return RobotHandSettings(
            speed=self.genau_speed, amplitude=self.genau_amplitude, center=self.genau_center,
            waveform=self.genau_shape, learned=self.genau_learned, off=self.genau_robot_hand_off)

    def with_robot_hand(self, settings: RobotHandSettings) -> BridgeState:
        return replace(
            self, genau_speed=settings.speed, genau_amplitude=settings.amplitude,
            genau_center=settings.center, genau_shape=settings.waveform,
            genau_learned=settings.learned, genau_robot_hand_off=settings.off)


SHARED_STATE_FILENAME = "shared_bridge_state.ini"


def shared_state_path(state_dir: Path) -> Path:
    return Path(state_dir) / SHARED_STATE_FILENAME


def _written_satellites(state: BridgeState) -> dict[str, str]:
    written: dict[str, str] = {}
    for funestra in FunTimeFunestra.SATELLITES:
        for f in fields(SatelliteState):
            written |= _written_under(_the_files_spelling(f.name, funestra),
                                      getattr(state.satellite(funestra), f.name))
    return written


def _written_under(name: str, value: HudPlace | bool | int | float | str) -> dict[str, str]:
    if isinstance(value, HudPlace):
        return {key: _written(kept) for key, kept in value.saved(f"{name}_").items()}
    return {name: _written(value)}


def _written(value: bool | int | float | str) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


def main_snippet_bounds(state: BridgeState) -> tuple[int, int]:
    try:
        in_ms, out_ms = state.main_snippet_bounds_ms.split()
        return int(in_ms), int(out_ms)
    except ValueError:
        return 0, 0


def _session_fields():
    return [f for f in fields(BridgeState) if f.default_factory is not SatelliteState]


def _settings_parser() -> configparser.ConfigParser:
    parser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = str
    return parser


_EVERY_WRITE_ENDS_ON_A_BLANK_LINE = "\n\n"


def _settings_in(text: str) -> configparser.ConfigParser | None:
    if "\0" in text or not text.endswith(_EVERY_WRITE_ENDS_ON_A_BLANK_LINE):
        return None
    parser = _settings_parser()
    try:
        parser.read_string(text)
    except configparser.Error:
        return None
    return parser if "state" in parser else None


def are_whole_settings(text: str) -> bool:
    return _settings_in(text) is not None


def _saved_settings(state_file: Path) -> configparser.ConfigParser | None:
    try:
        return _settings_in(read_whole(state_file))
    except (OSError, ValueError):
        return None


def write_shared_state(state_file: Path, state: BridgeState) -> None:
    parser = _settings_parser()
    parser["state"] = {
        key: text for f in _session_fields()
        for key, text in _written_under(f.name, getattr(state, f.name)).items()
    } | _written_satellites(state)
    _publish(state_file, parser)


_LAST_WRITTEN: dict[Path, tuple[str, FileStamp | None]] = {}


def _publish(state_file: Path, parser: configparser.ConfigParser) -> None:
    written = io.StringIO()
    parser.write(written)
    text = written.getvalue()
    if _LAST_WRITTEN.get(state_file) == (text, file_stamp(state_file)):
        return
    if not replace_despite_readers(state_file, text, outlasts_a_crash=True):
        logger.warning("Could not write %s: another process kept it open for %gs",
                       state_file.name, READER_HOLD_BUDGET_S)
        return
    _LAST_WRITTEN[state_file] = (text, file_stamp(state_file))


def _read_satellite(section, funestra: FunTimeFunestra) -> SatelliteState:
    return SatelliteState(**{
        f.name: _read_under(_the_files_spelling(f.name, funestra), f, section)
        for f in fields(SatelliteState)
    })


def _read_under(name: str, f, section):
    if f.default_factory is HudPlace:
        return HudPlace.restored(section, f"{name}_")
    return _read_back(section.get(name), f.default)


def _read_back(written: str | None, default: bool | int | float | str) -> bool | int | float | str:
    if written is None:
        return default
    if isinstance(default, bool):
        return written == "1"
    if isinstance(default, Enum):
        return read_mode(type(default), written, default)
    for number in (float, int):
        if isinstance(default, number):
            try:
                return number(written)
            except ValueError:
                return default
    return written


_LAST_SESSIONS_KEYS = {
    "active_side": ("active_funestra",),
    "active_player": ("active_funestra",),
    "osr2_player": ("osr2_funestra",),
    "satellites_mode": (),
    "rfb_slot": (),
    "rfb_mode": (),
}


def migrate_shared_state(state_file: Path) -> bool:
    parser = _saved_settings(state_file)
    if parser is None:
        return False
    section = parser["state"]
    old_keys = [old for old in _LAST_SESSIONS_KEYS if old in section]
    if not old_keys:
        return False
    for old in old_keys:
        for new in _LAST_SESSIONS_KEYS[old]:
            section.setdefault(new, section[old])
        del section[old]
    _publish(state_file, parser)
    return True


def written_with(state_file: Path, key: str) -> bool:
    parser = _saved_settings(state_file)
    return parser is not None and key in parser["state"]


def read_shared_state(state_file: Path) -> BridgeState | None:
    parser = _saved_settings(state_file)
    if parser is None:
        return None
    s = parser["state"]
    return BridgeState(
        portrait=_read_satellite(s, FunTimeFunestra.PORTRAIT),
        landscape=_read_satellite(s, FunTimeFunestra.LANDSCAPE),
        **{f.name: _read_under(f.name, f, s) for f in _session_fields()},
    )
