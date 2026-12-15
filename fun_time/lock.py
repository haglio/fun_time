from __future__ import annotations

from collections.abc import Callable
from pathlib import PurePath

from app_support import library_layout
from funestra import lock_held
from funestra.watch_stats import watch_stats_path

from .bridge_records import BridgeConfig, WindowOp
from .content import load_web_providers
from .gallery import favorite_in_the_gallery, unfavorite_in_the_gallery
from .hosted_contract import written_for_the_hosted_app
from .media_actions import make_web_url_from_path
from .shared_state import BridgeState

SENT_TO_TRASH = "Sent to Trash"
UNFAVORITED = "Unfavorited"
_GO_TO = "GO_TO"


def go_to_line(item: str) -> str:
    return f"{_GO_TO}|{item}"


def core_goes_ahead_to(item: str, state: BridgeState, config: BridgeConfig) -> bool:
    return bool(item) and _core_goes_to(item, state, config)


def a_lock_holds(item: str, state: BridgeState, config: BridgeConfig, *,
                 core_is_there: bool = False) -> tuple[BridgeState, list[WindowOp]]:
    _lock_held(item, state, config, _favorite_it, core_is_there=core_is_there)
    return state, []


def a_hosted_lock_holds(item: str, state: BridgeState,
                        config: BridgeConfig) -> tuple[BridgeState, list[WindowOp]]:
    _lock_held(item, state, config, _favorite_what_origenerator_has_not)
    return state, []


def _lock_held(item: str, state: BridgeState, config: BridgeConfig,
               favorite: Callable[[str, BridgeConfig], None], *,
               core_is_there: bool = False) -> None:
    lock_held.a_lock_holds(item, lock_held.WhereALockLeads(
        favorite=lambda video: favorite(video, config),
        show=lambda shown: core_is_there or _core_goes_to(shown, state, config),
        stats_file=watch_stats_path(config.state_dir)))


def _favorite_it(video: str, config: BridgeConfig) -> None:
    favorite_in_the_gallery(video, config.librarys_origenerator,
                            page=make_web_url_from_path(video, load_web_providers()))


def _favorite_what_origenerator_has_not(video: str, config: BridgeConfig) -> None:
    filed = library_layout.place_filed_at(PurePath(video))
    if filed is not None and not filed.made_by_a_model:
        _favorite_it(video, config)


def unfavorited(item: str, config: BridgeConfig) -> bool:
    if not item or not config.gallery().is_favorite(item):
        return False
    unfavorite_in_the_gallery(item, config.librarys_origenerator)
    return True


def _core_goes_to(item: str, state: BridgeState, config: BridgeConfig) -> bool:
    if state.origenerator_core_ready:
        written_for_the_hosted_app([go_to_line(item)], config)
    return state.origenerator_core_ready
