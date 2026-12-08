from __future__ import annotations

from app_support.kino_folder import is_ai_video
from funestra.watch_stats import record_watch_event, watch_stats_path

from .bridge_records import BridgeConfig, WindowOp
from .content import load_web_providers
from .gallery import favorite_in_the_gallery, unfavorite_in_the_gallery
from .hosted_contract import written_for_the_hosted_app
from .media_actions import make_web_url_from_path
from .media_metadata import a_favorite, mark_favorite, metadata_path_for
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
    if not item:
        return state, []
    if is_ai_video(item):
        favorite_in_the_gallery(item, config.librarys_origenerator)
    else:
        mark_favorite(item, config.regen_metadata_root, True,
                      page=make_web_url_from_path(item, load_web_providers()))
    record_watch_event(watch_stats_path(config.state_dir), item, "lock")
    if not core_is_there:
        _core_goes_to(item, state, config)
    return state, []


def a_hosted_lock_holds(item: str, state: BridgeState,
                        config: BridgeConfig) -> tuple[BridgeState, list[WindowOp]]:
    if not item:
        return state, []
    if is_ai_video(item):
        record_watch_event(watch_stats_path(config.state_dir), item, "lock")
    elif _has_a_record(item, config):
        return a_lock_holds(item, state, config)
    _core_goes_to(item, state, config)
    return state, []


def _has_a_record(item: str, config: BridgeConfig) -> bool:
    record = metadata_path_for(item, config.regen_metadata_root)
    return record is not None and record.is_file()


def unfavorited(item: str, config: BridgeConfig) -> bool:
    if not item or not a_favorite(item, config.regen_metadata_root, config.gallery):
        return False
    if is_ai_video(item):
        unfavorite_in_the_gallery(item, config.librarys_origenerator)
    else:
        mark_favorite(item, config.regen_metadata_root, False)
    return True


def _core_goes_to(item: str, state: BridgeState, config: BridgeConfig) -> bool:
    if state.origenerator_core_ready:
        written_for_the_hosted_app([go_to_line(item)], config)
    return state.origenerator_core_ready
