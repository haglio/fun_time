from __future__ import annotations

from pathlib import Path

from app_support import broker_state
from app_support.broker_state import BrokerState
from app_support.osr2_device import Osr2Mode, Osr2Trouble
from app_support.state_files import BROKER_STATE
from funestra.main_hud import kino_shows, main_hud_text
from funestra.modes import MainMode, Osr2State
from funestra.satellite_hud import HudModel, hud_text

from .bridge_records import BridgeConfig
from .crown import Crown
from .dispatch_loop_setup import LOOP_TICK_S
from .fun_time_funestras import FunTimeFunestra
from .funestra_handover import published_hud
from .funestra_status import GenauStatus, MainFunestraStatus
from .hud_transport import HudPublisher, hosted_model
from .main_funestra_hud import MainFunestraInputs, holders_osr2, main_hud_model
from .main_list_commands import (
    genau_flick_shapes,
    main_video_shapes,
    the_main_huds_reset_has_nothing_to_do,
)
from .nav_map_thumbnails import NavMapLibrary, NavMapThumbnails
from .osr2_section import (
    DASHBOARD_OSR2_PART,
    Osr2PartFacts,
    funestra_with_the_osr2,
    osr2_part,
    tell_a_hosted_satellite_whose_the_osr2_is,
)
from .shared_state import BridgeState
from .shown_favorite import ShownFavorite

PUBLISH_INTERVAL_S = 3 * LOOP_TICK_S
NAV_MAP_THUMBNAILS = "nav_map_thumbnails"


def _bare_words_reach(funestra: FunTimeFunestra, state: BridgeState) -> bool:
    return state.active_funestra == funestra


class HudFeed:
    def __init__(self, *, config: BridgeConfig, publisher: HudPublisher | None,
                 thumbnails: NavMapThumbnails | None = None) -> None:
        self.config = config
        self.publisher = publisher
        library = config.nav_map_library or NavMapLibrary(config.state_dir / NAV_MAP_THUMBNAILS)
        kinos, self._stroke_thumbnails = library.thumbnails()
        self._thumbnails = thumbnails or kinos
        self._last_publish = 0.0
        self._hosted_huds: dict[FunTimeFunestra, HudModel | None] = {}
        self._last_worn_hosted: dict[FunTimeFunestra, HudModel | None] = {}
        self._osr2_told: dict[FunTimeFunestra, bool] = {}
        self._shown_favorite = ShownFavorite(is_favorite=config.is_favorite)

    def publish_due(self, state: BridgeState, *, now: float) -> None:
        if (now - self._last_publish < PUBLISH_INTERVAL_S and not self._a_hosted_hud_moved()
                and not self._genau_spoke()):
            return
        self._last_publish = now
        self.publish(state)

    def publish(self, state: BridgeState) -> None:
        if self.publisher is None:
            return
        genau = self.config.genau_status()
        said = self._what_the_broker_said() or broker_state.NO_BROKER
        broker_running, osr2_mode, osr2_trouble = said.running, said.mode, said.trouble
        with_the_osr2 = funestra_with_the_osr2(state)
        main_funestra = self.config.main_funestra_status()
        osr2 = self._holders_osr2(with_the_osr2, state.main_mode, main_funestra,
                                  osr2_mode, osr2_trouble)

        for funestra in FunTimeFunestra.SATELLITES:
            tell_a_hosted_satellite_whose_the_osr2_is(self.config, self._osr2_told, funestra,
                                                      funestra is with_the_osr2)
            self.publisher.publish_text(funestra.label, hud_text(hosted_model(
                funestra.label, self._worn_hosted_hud(funestra), state.satellite(funestra),
                in_vr=self.config.vr_main_funestra, crowned=state.crowned == funestra.label,
                active=_bare_words_reach(funestra, state),
                osr2=osr2 if funestra is with_the_osr2 else None)))
        main_shapes = main_video_shapes(state, self.config)
        genau_shapes = genau_flick_shapes(state, self.config)
        self.publisher.publish_text("main_funestra", hud_text(main_hud_model(MainFunestraInputs(
            main_mode=state.main_mode,
            hud=state.main_hud,
            active=_bare_words_reach(FunTimeFunestra.MAIN, state),
            favorites_filter=state.main_favorites_filter,
            enhanced_filter=state.main_enhanced_filter,
            genau_favorites_filter=state.genau_favorites_filter,
            genau_enhanced_filter=state.genau_enhanced_filter,
            latest=state.main_latest,
            genau_latest=state.genau_latest,
            plays_vr=main_shapes.plays_vr if main_shapes.offered else None,
            plays_flat=main_shapes.plays_flat if main_shapes.offered else None,
            length_mode=state.main_length_mode,
            genau_plays_vr=genau_shapes.plays_vr if genau_shapes.offered else None,
            genau_plays_flat=genau_shapes.plays_flat if genau_shapes.offered else None,
            plays_portrait=state.main_plays_portrait,
            plays_landscape=state.main_plays_landscape,
            genau_plays_portrait=state.genau_plays_portrait,
            genau_plays_landscape=state.genau_plays_landscape,
            osr2_mode=osr2_mode,
            osr2_trouble=osr2_trouble,
            main_funestra=main_funestra,
            genau=genau,
            genau_pace_s=self._genau_pace_s(),
            nothing_to_reset=the_main_huds_reset_has_nothing_to_do(state, self.config, main_funestra),
            in_vr=self.config.vr_main_funestra,
            crowned=state.crowned is Crown.MAIN,
            fills_height=state.main_fills_height,
            has_osr2=with_the_osr2 is FunTimeFunestra.MAIN,
            osr2_control=state.osr2_control,
            paused=state.omni_paused,
            is_favorite=self._main_funestra_shows_a_favorite(state.main_mode, main_funestra, genau),
            thumbnail_of=(self._thumbnails if kino_shows(state.main_mode)
                          else self._stroke_thumbnails).thumbnail_of,
            origenerators_map=(published_hud(Path(state.origenerators_map))
                               if state.origenerators_map else None),
        ))))
        self.publisher.publish_text(DASHBOARD_OSR2_PART, main_hud_text(osr2_part(
            with_the_osr2, Osr2PartFacts(
                main_mode=state.main_mode, osr2=osr2, control=state.osr2_control,
                paused=state.omni_paused, learned=genau.learned_active, shape=genau.shape,
                broker=broker_running, max_intensity=state.max_intensity,
                robot_hand_off=genau.robot_hand_off, funscripts_on=state.funscripts_on,
            ))))

    def _holders_osr2(self, holder: FunTimeFunestra, main_mode: MainMode,
                      main_funestra: MainFunestraStatus, osr2_mode: Osr2Mode,
                      trouble: Osr2Trouble | None) -> Osr2State:
        scripted = (main_funestra if holder is FunTimeFunestra.MAIN
                    else self.config.satellite_status(holder))
        return holders_osr2(holder, main_mode=main_mode, scripted=scripted,
                            osr2_mode=osr2_mode, trouble=trouble)

    def _main_funestra_shows_a_favorite(self, main_mode: MainMode,
                                        main_funestra: MainFunestraStatus,
                                        genau: GenauStatus) -> bool:
        if kino_shows(main_mode):
            return self._shown_favorite.of(main_funestra.video, held=main_funestra.locked)
        return self._shown_favorite.of(genau.flick, held=genau.locked)

    def _worn_hosted_hud(self, funestra: FunTimeFunestra) -> HudModel | None:
        worn = self._hosted_hud(funestra) or self._last_worn_hosted.get(funestra)
        self._last_worn_hosted[funestra] = worn
        return worn

    def _genau_spoke(self) -> bool:
        news = self.config.news
        return news is not None and news.heard()

    def _a_hosted_hud_moved(self) -> bool:
        if self.config.news is not None:
            return False
        moved = False
        for funestra in FunTimeFunestra.SATELLITES:
            worn = self._hosted_huds.get(funestra)
            moved |= self._hosted_hud(funestra) is not worn
        return moved

    def _hosted_hud(self, funestra: FunTimeFunestra) -> HudModel | None:
        if self.config.news is not None:
            return self.config.news.hosted_hud(funestra)
        path = self.config.satellite(funestra).origenerator_hud_file
        if path is None:
            return None
        hud = self._hosted_huds[funestra] = published_hud(path)
        return hud

    def _genau_pace_s(self) -> int:
        drive = self.config.genau_drive()
        return drive.advance_interval if drive is not None else 0

    def _what_the_broker_said(self) -> BrokerState | None:
        if self.config.news is not None:
            return self.config.news.broker()
        return broker_state.read(self.config.broker_state / BROKER_STATE)
