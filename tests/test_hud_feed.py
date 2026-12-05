from __future__ import annotations

import json
import os
import threading
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import pytest
from app_support import broker_state
from app_support.broker_state import BrokerState
from app_support.osr2_device import Osr2Mode, Osr2Trouble
from app_support.state_files import BROKER_STATE
from funestra.file_channel import publish_whole
from funestra.hud_button import Button
from funestra.hud_kinds import HudFacts, HudKind, hud_rows, osr2_button
from funestra.hud_place import HudPlace
from funestra.hud_placement import HudCorner
from funestra.main_hud import OSR2_PARKED, MainHudModel, read_main_hud
from funestra.modes import MainMode, Osr2State
from funestra.osr2_visualizer import DriveHud, publish_drive
from funestra.satellite_hud import HudCell, HudModel, PaintedFoot, hud_text, parse_hud

from fun_time.bridge_records import BridgeConfig
from fun_time.crown import Crown
from fun_time.dispatch_loop_setup import LOOP_TICK_S
from fun_time.fun_time_funestras import FunTimeFunestra
from fun_time.funestra_news import FunestraNews
from fun_time.gallery import Gallery, GalleryKeptOffTheLoop
from fun_time.hud_feed import PUBLISH_INTERVAL_S, HudFeed
from fun_time.hud_transport import HudPublisher
from fun_time.media_metadata import mark_favorite
from fun_time.nav_map_thumbnails import NavMapThumbnails
from fun_time.osr2_section import DASHBOARD_OSR2_PART, osr2_part_path
from fun_time.shared_state import BridgeState, SatelliteState
from main_funestra.nav_map import KinoNavMap
from tests.bridge_configs import made_up_bridge_config
from tests.made_up_gallery import a_row
from tests.standing_files import left_to_stand
from tests.test_nav_map_thumbnails import OnThisThread


def make_config(tmp_path, **overrides) -> BridgeConfig:
    return made_up_bridge_config(tmp_path, **overrides)


def _hosted(state: BridgeState, *funestras: str) -> BridgeState:
    for funestra in funestras or ("portrait", "landscape"):
        state = state.with_satellite(FunTimeFunestra[funestra.upper()])
    return state


def make_feed(tmp_path, *, config=None) -> HudFeed:
    publisher = HudPublisher(
        {"portrait": tmp_path / "portrait_hud.json",
         "landscape": tmp_path / "landscape_hud.json",
         "main_funestra": tmp_path / "main_player_console.json",
         DASHBOARD_OSR2_PART: osr2_part_path(tmp_path)},
    )
    return HudFeed(config=config or make_config(tmp_path), publisher=publisher)


def publish_satellite_status(path: Path, video, *,
                             speed: float = 1.0, duration_ms: int = 1000,
                             has_funscript: bool = False) -> None:
    path.write_text(
        f"video={video}\nposition_ms={round(0.1 * duration_ms)}\n"
        f"duration_ms={duration_ms}\npaused=0\nlocked=0\nspeed={speed}\n"
        f"has_funscript={int(has_funscript)}\n",
        encoding="utf-8",
    )


def hud(tmp_path, funestra: str) -> dict:
    return json.loads((tmp_path / f"{funestra}_hud.json").read_text(encoding="utf-8"))


def console(tmp_path) -> dict:
    return json.loads((tmp_path / "main_player_console.json").read_text(encoding="utf-8"))


def dashboard(tmp_path) -> dict:
    return json.loads(osr2_part_path(tmp_path).read_text(encoding="utf-8"))


def reset_button(published: dict) -> dict:
    return next(button for row in published["rows"] for button in row
                if button.get("command", "").endswith("reset"))


def skip_ahead(published: dict) -> dict:
    return next(button for row in published["rows"] for button in row
                if button.get("command", "").endswith("_funscript_jump"))


def ten_second_steps(published: dict) -> list[dict]:
    return [button for row in published["rows"] for button in row
            if button.get("command", "").endswith(("_nudge_prev", "_nudge_next"))]


def _the_broker_says(state_dir: Path, mode: Osr2Mode, *, trouble: Osr2Trouble | None = None,
                     connected: bool = True) -> None:
    broker_state.publish(state_dir / BROKER_STATE,
                         BrokerState(pid=os.getpid(), mode=mode, trouble=trouble, connected=connected))


def broker_is_up(published: dict) -> bool:
    (broker,) = published["osr2_controls"]
    assert broker["command"] == "broker_panel"
    return bool(broker.get("lit")) and not broker.get("warn")


class TestHudPublishing:
    def test_a_satellite_the_hosted_app_has_wears_that_apps_own_hud(self, tmp_path):
        feed = make_feed(tmp_path, config=make_config(tmp_path))
        hosted = HudModel(
            funestra="portrait", title="Unlocked · Shuffle",
            corner=HudCell(path="C:/g/scene one.png"),
            seeds=(HudCell(path="C:/g/scene two.png"),), seed_count=2,
            rows=((Button("portrait_next", "N", "Next slide"),),),
        )
        (tmp_path / "origenerator_portrait_hud.json").write_text(
            hud_text(hosted), encoding="utf-8")

        feed.publish(_hosted(BridgeState(active_funestra=2)))

        portrait = parse_hud((tmp_path / "portrait_hud.json").read_text(encoding="utf-8"))
        assert portrait.corner.path == "C:/g/scene one.png"
        assert portrait.seeds == hosted.seeds
        assert portrait.title == "Unlocked · Shuffle"
        assert portrait.active is True
        assert [button.command for button in portrait.rows[0]] == [
            "portrait_minimize", "portrait_crown"]
        assert [button.command for button in portrait.rows[1]] == ["portrait_next"]

    def test_a_slideshow_the_hosted_app_publishes_wears_the_sessions_crown_and_osr2(self, tmp_path):
        feed = make_feed(tmp_path, config=make_config(tmp_path))
        (tmp_path / "origenerator_portrait_hud.json").write_text(hud_text(HudModel(
            funestra="portrait", kind=HudKind.SLIDESHOW,
            facts=HudFacts(funestra="portrait", hosted=True))), encoding="utf-8")

        feed.publish(_hosted(BridgeState(crowned=Crown.PORTRAIT,
                                         osr2_funestra=FunTimeFunestra.PORTRAIT)))

        portrait = _published(tmp_path, "portrait")
        assert portrait.kind is HudKind.SATELLITE
        assert (portrait.facts.crowned, portrait.facts.has_osr2) == (True, True)
        assert portrait.rows == hud_rows(HudKind.SATELLITE, portrait.facts)

    def test_core_not_yet_in_its_place_shows_its_job_queue_on_the_satellites_hud(self, tmp_path):
        feed = make_feed(tmp_path, config=make_config(tmp_path))
        foot = PaintedFoot(file=str(tmp_path / "origenerator_portrait_hud_foot_a1.png"),
                           width=200, height=40, stamp="a1",
                           targets=(((4, 4, 40, 18), Button("cancel|j1", "Cancel", "Drop it")),))
        (tmp_path / "origenerator_portrait_hud.json").write_text(
            hud_text(HudModel(funestra="portrait", foot=foot)), encoding="utf-8")

        feed.publish(_hosted(BridgeState()))

        assert parse_hud((tmp_path / "portrait_hud.json").read_text(encoding="utf-8")).foot == foot

    def test_a_satellite_the_hosted_app_has_not_filled_wears_its_own_buttons_alone(self, tmp_path):
        feed = make_feed(tmp_path, config=make_config(tmp_path))
        publish_satellite_status(tmp_path / "portrait_status.txt", "C:/v/p.mp4")
        (tmp_path / "origenerator_landscape_hud.json").write_text("", encoding="utf-8")

        feed.publish(_hosted(BridgeState()))

        for funestra in ("portrait", "landscape"):
            published = parse_hud((tmp_path / f"{funestra}_hud.json").read_text(encoding="utf-8"))
            assert published.corner is None
            assert published.seeds == ()
            assert published.title == ""
            crown = ["portrait_crown"] if funestra == "portrait" else []
            assert [[button.command for button in row] for row in published.rows] == [
                [f"{funestra}_minimize", *crown]]

    def test_a_satellite_the_app_holds_keeps_the_apps_last_hud_over_an_empty_read(
            self, tmp_path):
        feed = make_feed(tmp_path, config=make_config(tmp_path))
        hosted_file = tmp_path / "origenerator_portrait_hud.json"
        hosted_file.write_text(hud_text(HudModel(funestra="portrait", title="Locked")),
                               encoding="utf-8")
        away = _hosted(BridgeState(), "portrait")
        feed.publish(away)
        hosted_file.write_text("", encoding="utf-8")

        feed.publish(away)

        assert hud(tmp_path, "portrait")["title"] == "Locked"

    @pytest.mark.parametrize("hosted_satellites", [(), ("portrait", "landscape")])
    def test_no_funestra_in_a_headset_session_offers_to_minimize(self, tmp_path, hosted_satellites):
        feed = make_feed(tmp_path, config=replace(make_config(tmp_path), vr_main_funestra=True))

        state = BridgeState()
        for satellite in hosted_satellites:
            state = _hosted(state, satellite)
        feed.publish(state)

        published = [hud(tmp_path, "portrait"), hud(tmp_path, "landscape"), console(tmp_path)]
        commands = [button.get("command", "") for each in published for row in each["rows"]
                    for button in row]
        assert commands
        assert [command for command in commands if command.endswith("_minimize")] == []

    def test_losing_a_read_to_the_apps_republish_is_not_the_app_letting_go(self, tmp_path):
        feed = make_feed(tmp_path, config=make_config(tmp_path))
        hosted_file = tmp_path / "origenerator_portrait_hud.json"
        hosted_file.write_text(hud_text(HudModel(funestra="portrait", title="Locked")),
                               encoding="utf-8")
        state = _hosted(BridgeState())
        feed.publish(state)
        real_read = Path.read_text

        def busy(path, *args, **kwargs):
            if path == hosted_file:
                raise PermissionError("being replaced")
            return real_read(path, *args, **kwargs)

        with patch.object(Path, "read_text", busy):
            feed.publish(replace(state, active_funestra=3))

        assert hud(tmp_path, "portrait")["title"] == "Locked"

    def test_an_unchanged_hosted_hud_is_read_once_however_often_the_huds_publish(self, tmp_path):
        feed = make_feed(tmp_path, config=make_config(tmp_path))
        hosted_file = tmp_path / "origenerator_portrait_hud.json"
        publish_whole(hosted_file, hud_text(HudModel(funestra="portrait", title="Locked")))
        left_to_stand(hosted_file)
        reads: list[Path] = []
        real_read = Path.read_text

        def counted(path, *args, **kwargs):
            if path == hosted_file:
                reads.append(path)
            return real_read(path, *args, **kwargs)

        with patch.object(Path, "read_text", counted):
            for _ in range(5):
                feed.publish(_hosted(BridgeState()))

        assert (len(reads), hud(tmp_path, "portrait")["title"]) == (1, "Locked")

    def test_a_change_to_a_hosted_hud_is_published_on_the_next_tick(self, tmp_path):
        feed = make_feed(tmp_path, config=make_config(tmp_path))
        hosted_file = tmp_path / "origenerator_portrait_hud.json"
        publish_whole(hosted_file, hud_text(HudModel(funestra="portrait", title="Locked")))
        state = _hosted(BridgeState())
        feed.publish_due(state, now=100.0)

        publish_whole(hosted_file, hud_text(HudModel(funestra="portrait", title="Unlocked")))
        feed.publish_due(state, now=100.0 + LOOP_TICK_S)

        assert hud(tmp_path, "portrait")["title"] == "Unlocked"

    def test_what_the_hosted_app_says_about_the_image_on_screen_reaches_the_funestra(
        self, tmp_path,
    ):
        feed = make_feed(tmp_path, config=make_config(tmp_path))
        (tmp_path / "origenerator_portrait_hud.json").write_text(
            hud_text(HudModel(funestra="portrait", item_note="Enhancing…")), encoding="utf-8")

        feed.publish(_hosted(BridgeState()))

        assert hud(tmp_path, "portrait")["item_note"] == "Enhancing…"


    def test_the_main_funestras_skip_ahead_is_pressable_only_with_the_osr2_and_a_funscript(
            self, tmp_path):
        feed = make_feed(tmp_path)
        (tmp_path / "main_player_status.txt").write_text("has_funscript=1\n", encoding="utf-8")

        feed.publish(BridgeState(osr2_funestra=FunTimeFunestra.MAIN))
        held = skip_ahead(console(tmp_path))
        feed.publish(BridgeState(osr2_funestra=FunTimeFunestra.LANDSCAPE))

        assert not held.get("dim")
        assert skip_ahead(console(tmp_path))["dim"] is True


    def test_the_session_never_fades_a_reset_belonging_to_the_hosted_show(self, tmp_path):
        feed = make_feed(tmp_path, config=make_config(tmp_path))
        hosted = HudModel(funestra="portrait", title="Unlocked \u00b7 Shuffle",
                          rows=((Button("portrait_reset", "R", "Reset the show"),),))
        (tmp_path / "origenerator_portrait_hud.json").write_text(
            hud_text(hosted), encoding="utf-8")
        publish_satellite_status(tmp_path / "portrait_status.txt", "C:/v/p.mp4")

        feed.publish(_hosted(BridgeState()))

        assert not reset_button(hud(tmp_path, "portrait")).get("dim")

    def test_the_published_hud_says_which_satellite_has_the_floor(self, tmp_path):
        feed, state = make_feed(tmp_path), BridgeState()
        for funestra in ("portrait", "landscape"):
            publish_satellite_status(tmp_path / f"{funestra}_status.txt",
                                     f"C:/v/{funestra}.mp4")

        def actives(slot: int) -> tuple[bool, bool]:
            feed.publish(replace(state, active_funestra=slot))
            return tuple(hud(tmp_path, funestra)["active"]
                         for funestra in ("portrait", "landscape"))

        assert actives(2) == (True, False)
        assert actives(3) == (False, True)
        assert actives(1) == (False, False)

    def test_the_main_hud_says_when_the_primary_has_the_floor(self, tmp_path):
        feed, state = make_feed(tmp_path), BridgeState()

        def active(slot: int) -> bool:
            feed.publish(replace(state, active_funestra=slot))
            return console(tmp_path)["active"]

        assert active(1) is True
        assert active(2) is False

    def test_the_main_hud_says_what_has_the_osr2_and_the_osr2_part_whether_the_broker_is_up(
            self, tmp_path):
        feed, state = make_feed(tmp_path), BridgeState()
        _the_broker_says(tmp_path, Osr2Mode.OFF)

        feed.publish(state)

        published = console(tmp_path)
        assert broker_is_up(dashboard(tmp_path))
        assert published["osr2"] in ("off", "auto", "funscript", "genau", "idle")

    def test_the_main_hud_says_the_osr2_is_off_while_a_video_still_drives_it_gone_quiet(self, tmp_path):
        feed = make_feed(tmp_path)
        _the_broker_says(tmp_path, Osr2Mode.OFF)
        (tmp_path / "main_player_status.txt").write_text(
            "video=C:/v/m.mp4\nhas_funscript=1\nfunscript_resting=0\n", encoding="utf-8")

        feed.publish(BridgeState(main_mode=MainMode.KINO))

        assert console(tmp_path)["osr2"] == Osr2State.OFF

    def test_the_main_hud_names_an_osr2_the_broker_cannot_find(self, tmp_path):
        feed = make_feed(tmp_path)
        _the_broker_says(tmp_path, Osr2Mode.OFF, trouble=Osr2Trouble.NOT_FOUND, connected=False)

        feed.publish(BridgeState())

        assert console(tmp_path)["osr2"] == Osr2State.UNPLUGGED

    def test_a_broker_waiting_for_an_unplugged_osr2_is_lit_as_running(self, tmp_path):
        feed = make_feed(tmp_path)
        _the_broker_says(tmp_path, Osr2Mode.OFF, trouble=Osr2Trouble.NOT_FOUND, connected=False)

        feed.publish(BridgeState())

        assert broker_is_up(dashboard(tmp_path))

    def test_broker_lights_read_the_machines_one_brokers_folder_not_a_branch_sessions(self, tmp_path):
        broker_state = tmp_path / "primary_state"
        broker_state.mkdir()
        feed = make_feed(tmp_path, config=make_config(
            tmp_path,
            broker_state_dir=broker_state,
        ))
        state = BridgeState()

        def published(state_dir: Path) -> tuple[dict, dict]:
            _the_broker_says(state_dir, Osr2Mode.CONTROLLED)
            feed.publish(state)
            return console(tmp_path), dashboard(tmp_path)

        session, session_part = published(tmp_path)
        assert not broker_is_up(session_part)
        assert session["osr2"] == "off"

        broker, broker_part = published(broker_state)
        assert broker_is_up(broker_part)
        assert broker["osr2"] != "off"

    @pytest.mark.parametrize(("main_mode", "status", "line"), [
        (MainMode.KINO, "main_player_status.txt", "video"),
        (MainMode.GENAU, "genau_status.txt", "flick"),
    ], ids=["kino", "genau"])
    def test_the_main_hud_stars_what_it_shows_while_that_is_a_favorite(
            self, tmp_path, main_mode, status, line):
        config = make_config(tmp_path, regen_metadata_root=tmp_path / "metadata")
        feed, shown = make_feed(tmp_path, config=config), tmp_path / "videos" / "video one.mp4"
        (tmp_path / status).write_text(f"{line}={shown}\n", encoding="utf-8")

        feed.publish(BridgeState(main_mode=main_mode))
        before = console(tmp_path)["is_favorite"]
        mark_favorite(shown, config.regen_metadata_root, True)
        (tmp_path / status).write_text(f"{line}={shown}\nlocked=0\n", encoding="utf-8")
        feed.publish(BridgeState(main_mode=main_mode))

        assert (before, console(tmp_path)["is_favorite"]) == (False, True)

    def test_the_main_huds_lock_names_genaus_pace_off_its_drive_readout(self, tmp_path):
        feed, state = make_feed(tmp_path), BridgeState(main_mode=MainMode.GENAU)
        publish_drive(feed.config.genau_drive_file,
                      DriveHud(speed=50, amplitude=60, center=50, advance_interval=7))

        feed.publish(state)

        lock = next(button for row in console(tmp_path)["rows"] for button in row
                    if button.get("command") == "main_lock")
        assert "every 7s" in lock["tooltip"]

    def test_the_main_huds_lock_comes_off_the_showing_funestras_own_status_file(self, tmp_path):
        feed, state = make_feed(tmp_path), BridgeState()
        main_funestra = feed.config.main_funestra.status_file
        genau = feed.config.state_dir / "genau_status.txt"

        def published(mode: str) -> bool:
            feed.publish(replace(state, main_mode=mode))
            return console(tmp_path)["facts"]["locked"]

        main_funestra.write_text("video=C:/v/n.mp4\nlocked=0\n", encoding="utf-8")
        genau.write_text("locked=1\n", encoding="utf-8")
        assert published("kino") is False
        assert published("genau") is True

        main_funestra.write_text("video=C:/v/n.mp4\nlocked=1\n", encoding="utf-8")
        genau.write_text("locked=0\n", encoding="utf-8")
        assert published("kino") is True
        assert published("genau") is False

    def test_the_main_huds_star_on_many_ai_videos_reads_the_gallery_once(self, tmp_path):
        reads = []
        kept = GalleryKeptOffTheLoop(
            None, read=lambda _path: reads.append(1) or Gallery([a_row("gen-1", "video 2.mp4", favorite=1)]))
        feed = make_feed(tmp_path, config=make_config(tmp_path, kept_gallery=kept))

        favorites = []
        for number in range(5):
            shown = tmp_path / "2D" / "AI" / f"video {number}.mp4"
            (tmp_path / "main_player_status.txt").write_text(f"video={shown}\n", encoding="utf-8")
            feed.publish(BridgeState(main_mode=MainMode.KINO))
            favorites.append(console(tmp_path)["is_favorite"])

        assert (favorites, len(reads)) == ([False, False, True, False, False], 1)

    def test_the_main_huds_favorites_in_genau_mode_are_genaus_own(self, tmp_path):
        feed = make_feed(tmp_path)

        def favorites_lit(state: BridgeState) -> bool:
            feed.publish(state)
            return next(bool(button.get("lit")) for row in console(tmp_path)["rows"] for button in row
                        if button.get("command") == "main_favorites")

        assert favorites_lit(BridgeState(main_mode=MainMode.GENAU, genau_favorites_filter=True)) is True
        assert favorites_lit(BridgeState(main_mode=MainMode.GENAU, main_favorites_filter=True)) is False

    @pytest.mark.parametrize(("state", "vr_folders"), [
        (BridgeState(main_plays_vr=False), "vr_library_dirs"),
        (BridgeState(main_mode=MainMode.GENAU, genau_plays_vr=False), "genau_vr_flicks"),
    ], ids=["kino", "genau"])
    def test_the_main_hud_offers_shapes_only_where_its_mode_has_vr_videos(
            self, tmp_path, state, vr_folders):
        def shape_buttons(config) -> set[tuple[str, bool, bool]]:
            make_feed(tmp_path, config=config).publish(state)
            return {(button["command"], bool(button.get("lit")), bool(button.get("dim")))
                    for row in console(tmp_path)["rows"] for button in row
                    if button.get("command", "").startswith("main_projection")}

        assert {dim for _command, _lit, dim in shape_buttons(make_config(tmp_path))} == {True}
        assert shape_buttons(make_config(tmp_path, **{vr_folders: str(tmp_path / "vr")})) == {
            ("main_projection_both", False, False), ("main_projection_none", True, False)}

    def test_the_main_huds_ten_second_steps_are_dim_on_a_video_of_ten_seconds_or_shorter(
            self, tmp_path):
        feed, state = make_feed(tmp_path), BridgeState()
        status = feed.config.main_funestra.status_file

        status.write_text("video=C:/v/n.mp4\nduration_ms=9000\n", encoding="utf-8")
        feed.publish(state)
        short = [step.get("dim") for step in ten_second_steps(console(tmp_path))]
        status.write_text("video=C:/v/n.mp4\nduration_ms=90000\n", encoding="utf-8")
        feed.publish(state)
        longer = [step.get("dim") for step in ten_second_steps(console(tmp_path))]

        assert (short, longer) == ([True, True], [None, None])

    def test_genaus_reset_is_faded_while_genau_is_at_every_default(self, tmp_path):
        feed = make_feed(tmp_path)

        feed.publish(BridgeState(main_mode=MainMode.GENAU))
        at_rest = reset_button(console(tmp_path))
        feed.publish(BridgeState(main_mode=MainMode.GENAU, genau_latest=True))
        narrowed = reset_button(console(tmp_path))

        assert (at_rest["command"], at_rest["dim"], narrowed.get("dim")) == (
            "genau_reset", True, None)

    def test_the_main_huds_reset_is_faded_while_there_is_nothing_to_put_back(self, tmp_path):
        feed, state = make_feed(tmp_path), BridgeState()
        status = feed.config.main_funestra.status_file

        status.write_text("video=C:/v/n.mp4\nlocked=0\nspeed=1.0\nlength_mode=mixed\n",
                          encoding="utf-8")
        feed.publish(state)
        assert reset_button(console(tmp_path))["dim"] is True

        status.write_text("video=C:/v/n.mp4\nlocked=1\nspeed=1.0\nlength_mode=mixed\n",
                          encoding="utf-8")
        feed.publish(state)
        assert not reset_button(console(tmp_path)).get("dim")


    def test_publishing_keeps_up_with_five_second_videos_below_the_tick_rate(self, tmp_path):
        a_satellites_video_s = 5.0
        assert LOOP_TICK_S < PUBLISH_INTERVAL_S < a_satellites_video_s / 20
        feed, state = make_feed(tmp_path), BridgeState()

        with patch.object(feed.publisher, "publish_text", return_value=True) as publish:
            feed.publish_due(state, now=100.0)
            feed.publish_due(state, now=100.0 + PUBLISH_INTERVAL_S / 2)
            assert publish.call_count == 4, "one publish per Funestra and the OSR2 part, once"

            feed.publish_due(state, now=100.0 + PUBLISH_INTERVAL_S)

        assert publish.call_count == 8


    def test_a_satellite_that_has_not_started_yet_publishes_an_empty_hud(self, tmp_path):
        feed, state = make_feed(tmp_path), BridgeState()

        feed.publish(state)

        portrait = hud(tmp_path, "portrait")
        assert portrait["corner"] is None

    def test_a_session_with_the_dashboard_off_publishes_no_hud(self, tmp_path):
        HudFeed(config=make_config(tmp_path), publisher=None).publish(BridgeState())

        assert not (tmp_path / "portrait_hud.json").exists()
        assert not (tmp_path / "landscape_hud.json").exists()


def _published(tmp_path, funestra: str) -> HudModel:
    return parse_hud((tmp_path / f"{funestra}_hud.json").read_text(encoding="utf-8"))


def _osr2_commands(model: HudModel) -> list[str]:
    return [button.command for row in model.osr2_rows for button in row]


def _main_hud_osr2_buttons(tmp_path) -> list[tuple[str, bool]]:
    return [(button.command, button.lit) for row in parse_hud(
        (tmp_path / "main_player_console.json").read_text(encoding="utf-8")).rows
            for button in row if button.command.endswith("_take_osr2")]


def _dashboard_osr2(tmp_path) -> MainHudModel:
    return read_main_hud(osr2_part_path(tmp_path))


def _dashboard_osr2_commands(tmp_path) -> list[str]:
    return [button.command for row in _dashboard_osr2(tmp_path).osr2_rows for button in row]


class TestTheOsr2PartIsOnTheDashboard:
    def test_it_is_the_main_funestras_to_begin_with(self, tmp_path):
        make_feed(tmp_path).publish(BridgeState())

        assert _dashboard_osr2(tmp_path).funestra == "main"
        assert "robot_hand_park" in _dashboard_osr2_commands(tmp_path)

    def test_it_is_the_whole_section_of_the_satellite_funestra_that_takes_it(self, tmp_path):
        make_feed(tmp_path).publish(BridgeState(osr2_funestra=2, osr2_control=OSR2_PARKED))

        part = _dashboard_osr2(tmp_path)
        assert part.funestra == "portrait"
        assert {"robot_hand_learned_on", "robot_hand_release"} <= set(_dashboard_osr2_commands(tmp_path))
        assert (part.osr2, part.osr2_control) == (Osr2State.OFF, OSR2_PARKED)
        assert [button.command for button in part.osr2_controls] == ["broker_panel"]

    def test_its_aim_row_follows_genaus_own_switches(self, tmp_path):
        (tmp_path / "genau_status.txt").write_text("learned=1\nshape=sawtooth\n", encoding="utf-8")

        make_feed(tmp_path).publish(BridgeState())

        rows = {b.command: b for row in _dashboard_osr2(tmp_path).osr2_rows for b in row}
        assert rows["robot_hand_learned_on"].lit is True
        assert rows["robot_hand_learned_off"].tooltip == "Waveform: Sawtooth"

    def test_its_robot_hand_off_button_lights_while_genau_says_the_hand_is_off(self, tmp_path):
        (tmp_path / "genau_status.txt").write_text("robot_hand_off=1\n", encoding="utf-8")

        make_feed(tmp_path).publish(BridgeState())

        rows = {b.command: b for row in _dashboard_osr2(tmp_path).osr2_rows for b in row}
        assert rows["robot_hand_off"].lit is True

    def test_it_is_told_the_app_is_paused(self, tmp_path):
        make_feed(tmp_path).publish(BridgeState(osr2_funestra=2, omni_paused=True))

        assert _dashboard_osr2(tmp_path).paused is True

    def test_it_carries_the_max_intensity_on_its_line(self, tmp_path):
        make_feed(tmp_path).publish(BridgeState(osr2_funestra=2, max_intensity=35))

        assert _dashboard_osr2(tmp_path).max_intensity == 35

    def test_it_says_a_scripted_satellite_funestras_funscript_has_the_osr2(self, tmp_path):
        feed = make_feed(tmp_path)
        _the_broker_says(tmp_path, Osr2Mode.CONTROLLED)
        (tmp_path / "portrait_status.txt").write_text(
            "video=C:/v/p.mp4\nhas_funscript=1\nfunscript_resting=0\n", encoding="utf-8")

        feed.publish(BridgeState(osr2_funestra=2))

        assert _dashboard_osr2(tmp_path).osr2 == Osr2State.FUNSCRIPT

    def test_it_names_why_a_satellite_funestras_osr2_cannot_be_heard(self, tmp_path):
        feed = make_feed(tmp_path)
        _the_broker_says(tmp_path, Osr2Mode.OFF, trouble=Osr2Trouble.NOT_ANSWERING)

        feed.publish(BridgeState(osr2_funestra=3))

        assert _dashboard_osr2(tmp_path).osr2 == Osr2State.NO_ANSWER

    def test_its_readout_is_composed_unless_genau_has_the_main_funestras_slot(self, tmp_path):
        feed = make_feed(tmp_path)

        feed.publish(BridgeState(main_mode=MainMode.GENAU))
        genau_on_the_main = _dashboard_osr2(tmp_path).main_mode
        feed.publish(BridgeState(main_mode=MainMode.GENAU, osr2_funestra=2))

        assert (genau_on_the_main, _dashboard_osr2(tmp_path).main_mode) == (MainMode.GENAU, MainMode.KINO)


class TestTheOsr2SectionIsOnTheFunestraThatHasTheOsr2:
    def test_the_satellite_funestra_that_takes_it_wears_only_its_osr2_button_lit(self, tmp_path):
        make_feed(tmp_path).publish(BridgeState(osr2_funestra=2, osr2_control=OSR2_PARKED))

        portrait = _published(tmp_path, "portrait")
        assert portrait.osr2_rows == ((osr2_button(FunTimeFunestra.PORTRAIT.label, has_it=True),),)
        assert (portrait.osr2_controls, portrait.max_intensity) == ((), None)

    def test_the_main_main_hud_has_it_to_begin_with_and_wears_its_button_lit(self, tmp_path):
        make_feed(tmp_path).publish(BridgeState())

        assert console(tmp_path)["facts"]["has_osr2"] is True
        assert _main_hud_osr2_buttons(tmp_path) == [("main_take_osr2", True)]
        for funestra in ("portrait", "landscape"):
            assert _osr2_commands(_published(tmp_path, funestra)) == [f"{funestra}_take_osr2"]
            assert _published(tmp_path, funestra).osr2 == ""

    def test_the_funestras_it_left_carry_the_button_that_takes_it(self, tmp_path):
        make_feed(tmp_path).publish(BridgeState(osr2_funestra=2))

        assert console(tmp_path)["facts"]["has_osr2"] is False
        assert _main_hud_osr2_buttons(tmp_path) == [("main_take_osr2", False)]
        assert _osr2_commands(_published(tmp_path, "landscape")) == ["landscape_take_osr2"]

    def test_a_satellite_funestra_whose_video_is_scripted_says_its_funscript_has_the_osr2(self, tmp_path):
        feed = make_feed(tmp_path)
        _the_broker_says(tmp_path, Osr2Mode.CONTROLLED)
        (tmp_path / "portrait_status.txt").write_text(
            "video=C:/v/p.mp4\nhas_funscript=1\nfunscript_resting=0\n", encoding="utf-8")

        feed.publish(BridgeState(osr2_funestra=2))

        assert _published(tmp_path, "portrait").osr2 == Osr2State.FUNSCRIPT

    def test_a_satellite_the_hosted_app_has_wears_its_button_too(self, tmp_path):
        feed = make_feed(tmp_path, config=make_config(tmp_path))

        feed.publish(_hosted(BridgeState(osr2_funestra=3)))

        assert _published(tmp_path, "landscape").osr2_rows == (
            (osr2_button(FunTimeFunestra.LANDSCAPE.label, has_it=True),),)
        assert _published(tmp_path, "portrait").osr2_rows == (
            (osr2_button(FunTimeFunestra.PORTRAIT.label, has_it=False),),)

    def test_the_hosted_apps_skip_ahead_is_told_the_osr2_holder_once_per_change(self, tmp_path):
        feed = make_feed(tmp_path, config=make_config(tmp_path))

        feed.publish(_hosted(BridgeState(osr2_funestra=3)))
        feed.publish(_hosted(BridgeState(osr2_funestra=3)))
        feed.publish(_hosted(BridgeState(osr2_funestra=2)))

        assert (tmp_path / "origenerator_cmd.txt").read_text(encoding="utf-8").split() == [
            "portrait_osr2|0", "landscape_osr2|1", "portrait_osr2|1", "landscape_osr2|0"]

class TestASatelliteWithTheOsr2:
    def test_names_why_the_osr2_cannot_be_heard(self, tmp_path):
        feed = make_feed(tmp_path)
        _the_broker_says(tmp_path, Osr2Mode.OFF, trouble=Osr2Trouble.NOT_ANSWERING)

        feed.publish(BridgeState(osr2_funestra=3))

        assert _published(tmp_path, "landscape").osr2 == Osr2State.NO_ANSWER


def test_the_main_hud_shows_the_osr2_in_its_own_auto_mode_when_the_broker_says_so(tmp_path):
    feed = make_feed(tmp_path)
    _the_broker_says(tmp_path, Osr2Mode.AUTO)

    feed.publish(BridgeState())

    assert console(tmp_path)["osr2"] == Osr2State.AUTO


def test_the_main_huds_crown_goes_dark_once_the_app_gives_it_to_the_portrait_funestra(tmp_path):
    feed = make_feed(tmp_path)

    feed.publish(BridgeState(crowned=Crown.PORTRAIT))

    crown = next(button for row in console(tmp_path)["rows"] for button in row
                 if button.get("command") == "main_crown")
    assert not crown.get("lit")


def test_the_main_huds_fill_button_is_lit_while_the_app_holds_the_fill(tmp_path):
    feed = make_feed(tmp_path)

    feed.publish(BridgeState(main_fills_height=True))

    fill = next(button for row in console(tmp_path)["rows"] for button in row
                if button.get("command") == "main_fill_height")
    assert fill.get("lit")


def test_the_portrait_huds_crown_is_lit_once_the_app_gives_it_the_crown(tmp_path):
    feed = make_feed(tmp_path)

    feed.publish(BridgeState(crowned=Crown.PORTRAIT))

    crown = next(button for row in hud(tmp_path, "portrait")["rows"] for button in row
                 if button.get("command") == "portrait_crown")
    assert crown.get("lit")


class TestWhatTheHudSaysAboutWhereItSits:
    def test_each_hud_carries_the_corner_and_collapse_the_sessions_keys_gave_it(self, tmp_path):
        feed = make_feed(tmp_path)
        state = replace(
            BridgeState(),
            portrait=SatelliteState(hud=HudPlace(corner=HudCorner.LOWER_RIGHT, minimized=True)),
            main_hud=HudPlace(corner=HudCorner.UPPER_RIGHT, minimized=True))

        feed.publish(state)

        assert hud(tmp_path, "portrait")["hud_corner"] == HudCorner.LOWER_RIGHT
        assert hud(tmp_path, "portrait")["hud_minimized"] is True
        assert hud(tmp_path, "landscape")["hud_corner"] == HudCorner.UPPER_LEFT
        assert hud(tmp_path, "landscape")["hud_minimized"] is False
        assert console(tmp_path)["hud_corner"] == HudCorner.UPPER_RIGHT
        assert console(tmp_path)["hud_minimized"] is True

    def test_a_satellite_the_hosted_app_holds_wears_the_sessions_own_corner(self, tmp_path):
        feed = make_feed(tmp_path, config=make_config(tmp_path))
        hosted = hud_text(HudModel(funestra="portrait", title="Slideshow",
                                   corner=HudCell(path="C:/p/one.png")))
        (tmp_path / "origenerator_portrait_hud.json").write_text(hosted, encoding="utf-8")
        state = _hosted(replace(
            BridgeState(origenerator_core_ready=True),
            portrait=SatelliteState(hud=HudPlace(corner=HudCorner.LOWER_LEFT, minimized=True))))

        feed.publish(state)

        assert hud(tmp_path, "portrait")["hud_corner"] == HudCorner.LOWER_LEFT
        assert hud(tmp_path, "portrait")["hud_minimized"] is True


def test_genaus_news_reaches_the_hud_at_once_without_waiting_for_the_next_publish(tmp_path):
    config = make_config(tmp_path)
    read = threading.Event()
    config.news = FunestraNews.of(config, on_read=read.set)
    try:
        feed, state = make_feed(tmp_path, config=config), BridgeState()
        feed.publish_due(state, now=100.0)
        read.clear()
        publish_whole(config.genau.status_file, "locked=0\nlearned=1\nshape=sawtooth\n")
        read.wait()

        feed.publish_due(state, now=100.0 + LOOP_TICK_S)

        rows = {b.command: b for row in _dashboard_osr2(tmp_path).osr2_rows for b in row}
        assert rows["robot_hand_learned_on"].lit is True
    finally:
        config.news.close()


class TestTheMainHudsNavMap:
    def test_kinos_map_wears_the_thumbnails_made_of_its_videos(self, tmp_path):
        config = make_config(tmp_path)
        clip = tmp_path / "made up clip.mp4"
        reader = OnThisThread()
        thumbnails = NavMapThumbnails(tmp_path / "thumbnails", start=reader,
                                  make=lambda video, folder, *, height: folder / f"{video.stem}.png")
        feed = HudFeed(config=config, publisher=make_feed(tmp_path).publisher, thumbnails=thumbnails)
        config.main_funestra.status_file.write_text(
            f"video={clip}\nlocked=0\nspeed=1.0\nnav_map={KinoNavMap(row=(clip,)).text()}\n",
            encoding="utf-8")

        feed.publish(BridgeState())
        reader.run()
        feed.publish(BridgeState())

        published = parse_hud((tmp_path / "main_player_console.json").read_text(encoding="utf-8"))
        assert published.corner == HudCell(
            path=str(clip), thumb=str(tmp_path / "thumbnails" / "made up clip.png"))
