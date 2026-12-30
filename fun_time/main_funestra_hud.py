from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

from app_support.osr2_device import Osr2Mode, Osr2Trouble
from funestra.hud_controls import longer_than_a_step
from funestra.hud_kinds import HudFacts, HudKind
from funestra.hud_place import WORN, HudPlace
from funestra.hud_title import compilation_name
from funestra.main_hud import OSR2_CONTROL_UNANSWERED, kino_shows
from funestra.modes import LengthMode, MainMode, Osr2State
from funestra.osr2_turns import ScriptedStatus
from funestra.satellite_hud import (
    HudCell,
    HudModel,
    next_up_waits_for,
    wearing_the_map_of,
)
from funestra.video_groups import same_file

from .content import fill_height_name, genau_flick_noun
from .fun_time_funestras import FunTimeFunestra
from .funestra_status import GenauStatus, MainFunestraStatus


def osr2_state(*, main_mode: MainMode, osr2_mode: Osr2Mode, scripted: ScriptedStatus,
               trouble: Osr2Trouble | None = None) -> Osr2State:
    return Osr2State.of(osr2_mode, trouble=trouble,
                        funscript_driving=scripted.drives(kino_shows=kino_shows(main_mode)))


def holders_osr2(holder: FunTimeFunestra, *, main_mode: MainMode, scripted: ScriptedStatus,
                 osr2_mode: Osr2Mode, trouble: Osr2Trouble | None = None) -> Osr2State:
    if holder is FunTimeFunestra.MAIN:
        return osr2_state(main_mode=main_mode, osr2_mode=osr2_mode, scripted=scripted, trouble=trouble)
    return Osr2State.of(osr2_mode, funscript_driving=scripted.funscript_driving, trouble=trouble)


@dataclass(frozen=True)
class MainFunestraInputs:
    main_mode: MainMode
    main_funestra: MainFunestraStatus
    genau: GenauStatus
    active: bool
    osr2_mode: Osr2Mode
    osr2_trouble: Osr2Trouble | None = None
    hud: HudPlace = field(default_factory=HudPlace)
    genau_pace_s: int = 0
    favorites_filter: bool = False
    enhanced_filter: bool = False
    genau_favorites_filter: bool = False
    genau_enhanced_filter: bool = False
    latest: bool = False
    genau_latest: bool = False
    plays_vr: bool | None = None
    plays_flat: bool | None = None
    length_mode: LengthMode = LengthMode.MIXED
    genau_plays_vr: bool | None = None
    genau_plays_flat: bool | None = None
    plays_portrait: bool = True
    plays_landscape: bool = True
    genau_plays_portrait: bool = True
    genau_plays_landscape: bool = True
    nothing_to_reset: bool = False
    in_vr: bool = False
    crowned: bool = True
    fills_height: bool = False
    has_osr2: bool = True
    is_favorite: bool = False
    osr2_control: str = OSR2_CONTROL_UNANSWERED
    paused: bool = False
    thumbnail_of: Callable[[Path], str] = lambda _video: ""
    origenerators_map: HudModel | None = None


def main_hud_model(inputs: MainFunestraInputs) -> HudModel:
    main_funestra, genau = inputs.main_funestra, inputs.genau
    video = kino_shows(inputs.main_mode)
    flick = genau_flick_noun()
    model = HudModel(
        funestra=FunTimeFunestra.MAIN.label,
        kind=HudKind.MAIN,
        facts=HudFacts(
            funestra=FunTimeFunestra.MAIN.label,
            main_mode=inputs.main_mode,
            locked=main_funestra.locked if video else genau.locked,
            favorites=inputs.favorites_filter if video else inputs.genau_favorites_filter,
            enhanced=inputs.enhanced_filter if video else inputs.genau_enhanced_filter,
            latest=inputs.latest if video else inputs.genau_latest,
            snippet=main_funestra.snippet_state.value,
            plays_vr=inputs.plays_vr if video else inputs.genau_plays_vr,
            plays_flat=inputs.plays_flat if video else inputs.genau_plays_flat,
            plays_portrait=inputs.plays_portrait if video else inputs.genau_plays_portrait,
            plays_landscape=inputs.plays_landscape if video else inputs.genau_plays_landscape,
            pace_s=inputs.genau_pace_s,
            length_mode=inputs.length_mode,
            compilation=main_funestra.compilation,
            other_versions=main_funestra.other_versions,
            longer_than_a_step=longer_than_a_step(main_funestra.duration_ms),
            image=main_funestra.image,
            nothing_to_reset=inputs.nothing_to_reset,
            flipped=genau.flipped,
            favorite=inputs.is_favorite,
            in_vr=inputs.in_vr,
            crowned=inputs.crowned,
            fills_height=inputs.fills_height,
            fill_height_name=fill_height_name(),
            on_a_portrait_video=(main_funestra.portrait if video else genau.portrait) is True,
            has_osr2=inputs.has_osr2,
            has_funscript=main_funestra.has_funscript,
            flick_one=flick.one,
            flick_many=flick.many,
        ),
        **inputs.hud.saved(WORN),
        active=inputs.active,
        is_favorite=inputs.is_favorite,
        osr2=osr2_state(main_mode=inputs.main_mode, osr2_mode=inputs.osr2_mode,
                        scripted=main_funestra, trouble=inputs.osr2_trouble),
        osr2_control=inputs.osr2_control,
        paused=inputs.paused,
        **(_kinos_nav_map(main_funestra, inputs.thumbnail_of) if video
           else _genaus_nav_map(genau, inputs.thumbnail_of)),
    )
    around = inputs.origenerators_map
    if around is None:
        return model
    return _with_the_column_next(wearing_the_map_of(
        replace(around, active_loop=main_funestra.loop), model, main_funestra.on_screen), main_funestra)


def _with_the_column_next(model: HudModel, main_funestra: MainFunestraStatus) -> HudModel:
    if not model.active_loop:
        return model
    coming = next((cell for cell in (model.corner, *model.actions)
                   if cell is not None and same_file(cell.path, main_funestra.coming)), None)
    return model if coming is None else replace(model, next_up=coming, next_up_waits=False)


FULL_VIDEO = "Full video"
CLIP = "Clip"


def _cell(video: Path, thumbnail_of: Callable[[Path], str], *, label: str = "") -> HudCell:
    return HudCell(path=str(video), thumb=thumbnail_of(video), label=label)


def _next_up(coming: str, thumbnail_of: Callable[[Path], str]) -> HudCell | None:
    return _cell(Path(coming), thumbnail_of) if coming else None


def _kinos_nav_map(main_funestra: MainFunestraStatus, thumbnail_of: Callable[[Path], str]) -> dict:
    shown = main_funestra.nav_map
    if not shown.row:
        return {}
    for video in sorted((*shown.row, *shown.column),
                        key=lambda video: abs(_place_of(shown, video) - shown.at)):
        thumbnail_of(video)
    return {
        "current_action": _row_label(shown),
        "corner": _cell(shown.row[0], thumbnail_of),
        "seeds": tuple(_cell(video, thumbnail_of) for video in shown.row[1:]),
        "actions": tuple(_cell(video, thumbnail_of, label=FULL_VIDEO if video == shown.full else CLIP)
                         for video in shown.column),
        "playing": ("corner", 0) if shown.at == 0 else ("seed", shown.at - 1),
        "active_loop": main_funestra.loop,
        "next_up": _next_up(main_funestra.coming, thumbnail_of),
        "next_up_waits": next_up_waits_for(locked=main_funestra.locked, loop=main_funestra.loop),
    }


def _row_label(shown) -> str:
    if shown.compilation:
        return compilation_name(shown.compilation)
    return FULL_VIDEO if shown.column and shown.full is None else ""


def _place_of(shown, video: Path) -> int:
    return shown.row.index(video) if video in shown.row else shown.at


def _genaus_nav_map(genau: GenauStatus, thumbnail_of: Callable[[Path], str]) -> dict:
    return {"next_up": _next_up(genau.coming, thumbnail_of),
            "next_up_waits": next_up_waits_for(locked=genau.locked)}
