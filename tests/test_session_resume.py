from __future__ import annotations

from dataclasses import fields, replace
from pathlib import Path
from typing import ClassVar

from funestra import funestra_verbs
from funestra.genau_controls import VERBS as GENAU_VERBS
from funestra.main_hud import OSR2_PARKED, OSR2_RETRACTED
from funestra.modes import MainMode

from fun_time.crown import Crown
from fun_time.fun_time_funestras import FunTimeFunestra
from fun_time.funestra_settings import FunestraReports
from fun_time.funestra_status import MainFunestraStatus
from fun_time.main_list import MainList
from fun_time.rfb_modes import RfbMode
from fun_time.session_resume import (
    NOT_RESUMED,
    RESUMED_FIELDS,
    empty_the_satellites_lists,
    open_the_main_list,
    playlist_opens_on,
    resume_genau,
    resume_main_fill,
    resume_main_lock,
    resume_main_snippet,
    resume_rates,
    resume_shared_state,
    resume_what_lives_in_a_funestra,
)
from fun_time.shared_state import BridgeState, SatelliteState, read_shared_state, write_shared_state
from main_funestra.genau_verbs import VERBS as GENAUS_VERBS_ON_THE_MAIN_FUNESTRA
from tests.made_up_state import remembered_values, shifted_state


def _videos(tmp_path: Path, *names: str) -> list[str]:
    paths = []
    for name in names:
        video = tmp_path / name
        video.write_bytes(b"")
        paths.append(str(video))
    return paths


def _write_playlist(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")


class TestEmptyingTheSatellitesLists:
    def test_each_list_is_left_empty_for_the_hosted_app_to_fill(self, tmp_path: Path):
        playlist = tmp_path / "portrait_playlist.tsv"
        _write_playlist(playlist, _videos(tmp_path, "a.mp4"))

        empty_the_satellites_lists([playlist])

        assert playlist.read_text(encoding="utf-8") == ""

    def test_a_list_an_older_session_kept_aside_is_deleted(self, tmp_path: Path):
        kept = tmp_path / "landscape_playlist.kept.tsv"
        _write_playlist(kept, _videos(tmp_path, "a.mp4"))

        empty_the_satellites_lists([tmp_path / "landscape_playlist.tsv"])

        assert not kept.exists()


class TestResumeSharedState:
    def test_an_app_saved_before_it_kept_its_funestras_settings_takes_their_last_reports(
            self, tmp_path: Path):
        state_file = tmp_path / "shared_bridge_state.ini"
        state_file.write_text("[state]\nvolume = 40\n", encoding="utf-8")

        state = resume_shared_state(state_file, last_reported=FunestraReports(
            main=MainFunestraStatus(speed=1.5, read_at=1_700_000_000.0)))

        assert (state.volume, state.main_speed) == (40, 1.5)

    def test_an_app_saved_before_it_kept_the_mic_takes_the_flag_it_left_and_spends_it(
            self, tmp_path: Path):
        state_file = tmp_path / "shared_bridge_state.ini"
        state_file.write_text("[state]\nvolume = 40\n", encoding="utf-8")
        (tmp_path / "mic_off.flag").write_text("1", encoding="utf-8")

        state = resume_shared_state(state_file)

        assert state.mic_muted is True
        assert not (tmp_path / "mic_off.flag").exists()

    def test_what_a_funestra_reported_after_the_app_last_wrote_its_state_comes_back(
            self, tmp_path: Path):
        state_file = tmp_path / "shared_bridge_state.ini"
        write_shared_state(state_file, BridgeState(main_speed=0.5))

        state = resume_shared_state(state_file, last_reported=FunestraReports(
            main=MainFunestraStatus(speed=1.5, read_at=1_700_000_000.0)))

        assert state.main_speed == 1.5

    def test_every_setting_it_remembers_comes_back(self, tmp_path: Path):
        state_file = tmp_path / "shared_bridge_state.ini"
        left = replace(shifted_state(BridgeState()), osr2_control=OSR2_RETRACTED)
        write_shared_state(state_file, left)

        state = resume_shared_state(state_file)

        assert remembered_values(state) == remembered_values(left)

    def test_carries_the_main_funestras_favorites_onto_the_resumed_session(self, tmp_path: Path):
        state_file = tmp_path / "shared_bridge_state.ini"
        write_shared_state(state_file, BridgeState(main_favorites_filter=True))

        assert resume_shared_state(state_file).main_favorites_filter is True


    def test_carries_the_main_funestra_s_order(self, tmp_path: Path):
        state_file = tmp_path / "shared_bridge_state.ini"
        write_shared_state(state_file, BridgeState(main_latest=True))

        state = resume_shared_state(state_file)

        assert state.main_latest is True

    def test_carries_genau_s_order(self, tmp_path: Path):
        state_file = tmp_path / "shared_bridge_state.ini"
        write_shared_state(state_file, BridgeState(genau_latest=True))

        state = resume_shared_state(state_file)

        assert state.genau_latest is True

    def test_carries_the_sound_level_and_each_satellite_s_own(self, tmp_path: Path):
        state_file = tmp_path / "shared_bridge_state.ini"
        write_shared_state(state_file, BridgeState(portrait=SatelliteState(volume=30, muted=False), volume=40, muted=True))

        state = resume_shared_state(state_file)

        assert (state.volume, state.muted) == (40, True)
        assert (state.portrait.volume, state.portrait.muted) == (30, False)

    def test_carries_what_the_osr2_was_left_in(self, tmp_path: Path):
        state_file = tmp_path / "shared_bridge_state.ini"
        for control in (OSR2_PARKED, OSR2_RETRACTED):
            write_shared_state(state_file, BridgeState(osr2_control=control))

            assert resume_shared_state(state_file).osr2_control == control

    def test_a_session_left_under_control_off_comes_back_parked(self, tmp_path: Path):
        state_file = tmp_path / "shared_bridge_state.ini"
        write_shared_state(state_file, BridgeState(osr2_control="control_off"))

        assert resume_shared_state(state_file).osr2_control == OSR2_PARKED

    def test_carries_which_funestra_has_the_osr2(self, tmp_path: Path):
        state_file = tmp_path / "shared_bridge_state.ini"
        write_shared_state(state_file, BridgeState(osr2_funestra=FunTimeFunestra.LANDSCAPE))

        assert resume_shared_state(state_file).osr2_funestra == FunTimeFunestra.LANDSCAPE

    def test_carries_the_mode_the_primary_slot_was_left_in(self, tmp_path: Path):
        state_file = tmp_path / "shared_bridge_state.ini"
        write_shared_state(state_file, BridgeState(main_mode=MainMode.GENAU))

        assert resume_shared_state(state_file).main_mode is MainMode.GENAU

    def test_drops_the_state_nothing_on_disk_brings_back(self, tmp_path: Path):
        state_file = tmp_path / "shared_bridge_state.ini"
        write_shared_state(state_file, BridgeState(omni_paused=True, active_funestra=3,
                                                   core_named_last=True))

        state = resume_shared_state(state_file)

        fresh = BridgeState()
        assert (state.omni_paused, state.active_funestra, state.core_named_last) == (
            fresh.omni_paused, fresh.active_funestra, fresh.core_named_last)
        for name in NOT_RESUMED:
            assert getattr(state, name) == getattr(fresh, name)

    def test_a_flick_the_last_session_waited_for_is_not_waited_for_after_a_restart(self, tmp_path: Path):
        state_file = tmp_path / "shared_bridge_state.ini"
        write_shared_state(state_file, BridgeState(genau_waits_for=str(tmp_path / "flick one.mp4")))

        assert resume_shared_state(state_file).genau_waits_for == ""

    def test_an_app_reopens_with_the_windows_where_startup_puts_them(self, tmp_path: Path):
        state_file = tmp_path / "shared_bridge_state.ini"
        write_shared_state(state_file, BridgeState(crowned=Crown.MAIN, majority=Crown.MAIN))

        state = resume_shared_state(state_file)

        assert (state.crowned, state.majority) == (Crown.MAIN, Crown.PORTRAIT)

    def test_the_state_left_behind_is_named_positively_and_is_all_of_it(self):
        names = {field.name for field in fields(BridgeState)}
        assert names >= NOT_RESUMED, sorted(NOT_RESUMED - names)
        assert set(RESUMED_FIELDS) == names - NOT_RESUMED
        assert {"portrait", "landscape"} <= set(RESUMED_FIELDS)

    def test_every_setting_comes_back(self, tmp_path: Path):
        state_file = tmp_path / "shared_bridge_state.ini"
        left = replace(shifted_state(BridgeState()), osr2_control=OSR2_RETRACTED)
        write_shared_state(state_file, left)

        state = resume_shared_state(state_file)

        assert remembered_values(state) == remembered_values(left)

    def test_a_fresh_session_deals_the_main_funestra_a_shuffle_of_its_own(self, tmp_path: Path):
        seeds = {resume_shared_state(tmp_path / f"session {run}.ini").main_shuffle_seed
                 for run in range(3)}

        assert len(seeds) == 3

    def test_a_resumed_session_keeps_the_main_funestras_shuffle(self, tmp_path: Path):
        state_file = tmp_path / "shared_bridge_state.ini"
        write_shared_state(state_file, BridgeState(main_shuffle_seed=1234))

        assert resume_shared_state(state_file).main_shuffle_seed == 1234

    def test_the_carry_is_on_disk_where_the_dispatch_loop_reads_its_state(self, tmp_path: Path):
        state_file = tmp_path / "shared_bridge_state.ini"
        write_shared_state(state_file, BridgeState(portrait=SatelliteState(volume=30), omni_paused=True))

        resume_shared_state(state_file)

        written = read_shared_state(state_file)
        assert written is not None
        assert written.satellite(FunTimeFunestra.PORTRAIT).volume == 30
        assert written.omni_paused is False

    def test_a_first_run_leaves_a_state_file(self, tmp_path: Path):
        state_file = tmp_path / "shared_bridge_state.ini"

        assert replace(resume_shared_state(state_file), main_shuffle_seed=0) == (
            BridgeState())
        assert state_file.exists()


class TestResumeMainSnippet:
    def _playlist(self, tmp_path: Path, *videos: str) -> Path:
        playlist = tmp_path / "main_player_playlist.tsv"
        _write_playlist(playlist, list(_videos(tmp_path, *videos)))
        return playlist

    def _with_a_snippet(self, tmp_path: Path, video: str) -> BridgeState:
        return BridgeState(main_snippet_video=str(tmp_path / video), main_snippet_bounds_ms="2000 4000")

    def test_queues_the_range_the_primary_was_repeating(self, tmp_path: Path):
        main_funestra_cmd = tmp_path / "main_player_cmd.txt"
        playlist = self._playlist(tmp_path, "a.mp4", "b.mp4")

        resume_main_snippet(main_funestra_cmd, self._with_a_snippet(tmp_path, "a.mp4"), playlist)

        assert main_funestra_cmd.read_text(encoding="utf-8").splitlines() == ["SET_SNIPPET 2000 4000"]

    def test_a_main_funestra_left_playing_through_as_one_opens_is_sent_nothing(self, tmp_path: Path):
        main_funestra_cmd = tmp_path / "main_player_cmd.txt"
        playlist = self._playlist(tmp_path, "a.mp4")
        on_the_video_that_leads_with_no_loop = replace(
            self._with_a_snippet(tmp_path, "a.mp4"), main_snippet_bounds_ms="")

        resume_main_snippet(main_funestra_cmd, on_the_video_that_leads_with_no_loop, playlist)

        assert not main_funestra_cmd.exists()

    def test_queues_nothing_when_another_video_leads_the_playlist(self, tmp_path: Path):
        main_funestra_cmd = tmp_path / "main_player_cmd.txt"
        playlist = self._playlist(tmp_path, "b.mp4")

        resume_main_snippet(main_funestra_cmd, self._with_a_snippet(tmp_path, "a.mp4"), playlist)

        assert not main_funestra_cmd.exists()

    def test_keeps_whatever_is_already_queued(self, tmp_path: Path):
        main_funestra_cmd = tmp_path / "main_player_cmd.txt"
        main_funestra_cmd.write_text("SET_VOLUME 40 0\n", encoding="utf-8")
        playlist = self._playlist(tmp_path, "a.mp4")

        resume_main_snippet(main_funestra_cmd, self._with_a_snippet(tmp_path, "a.mp4"), playlist)

        assert main_funestra_cmd.read_text(encoding="utf-8").splitlines() == [
            "SET_VOLUME 40 0", "SET_SNIPPET 2000 4000",
        ]

class TestResumeRates:
    def test_queues_the_rate_each_funestra_was_playing_at(self, tmp_path: Path):
        main_funestra_cmd = tmp_path / "main_player_cmd.txt"
        portrait_cmd = tmp_path / "portrait_cmd.txt"

        resume_rates([(main_funestra_cmd, 0.25), (portrait_cmd, 1.5)])

        assert main_funestra_cmd.read_text(encoding="utf-8").splitlines() == ["SET_SPEED 0.25"]
        assert portrait_cmd.read_text(encoding="utf-8").splitlines() == ["SET_SPEED 1.5"]

    def test_queues_nothing_for_a_funestra_at_normal_speed(self, tmp_path: Path):
        main_funestra_cmd = tmp_path / "main_player_cmd.txt"

        resume_rates([(main_funestra_cmd, 1.0)])

        assert not main_funestra_cmd.exists()


class TestResumeSatelliteVolumes:
    def test_a_satellite_gets_back_the_level_and_mute_it_was_left_at(self, tmp_path: Path):
        portrait_cmd, landscape_cmd = tmp_path / "portrait_cmd.txt", tmp_path / "landscape_cmd.txt"
        carried = BridgeState().with_satellite(FunTimeFunestra.PORTRAIT, volume=40, muted=False)

        resume_what_lives_in_a_funestra(
            carried, main_funestra_cmd_file=tmp_path / "main_player_cmd.txt",
            satellite_cmd_files={FunTimeFunestra.PORTRAIT: portrait_cmd,
                                 FunTimeFunestra.LANDSCAPE: landscape_cmd},
            genau_cmd_file=tmp_path / "genau_cmd.txt")

        assert portrait_cmd.read_text(encoding="utf-8").splitlines() == ["SET_VOLUME 40 0"]
        assert not landscape_cmd.exists()


class TestResumeMainFill:
    def test_queues_the_fill_a_main_funestra_was_left_in(self, tmp_path: Path):
        main_funestra_cmd = tmp_path / "main_player_cmd.txt"

        resume_main_fill(main_funestra_cmd, fills_height=True)

        assert main_funestra_cmd.read_text(encoding="utf-8").splitlines() == ["SET_FILL_HEIGHT 1"]

    def test_a_main_funestra_left_showing_whole_videos_is_sent_nothing(self, tmp_path: Path):
        main_funestra_cmd = tmp_path / "main_player_cmd.txt"

        resume_main_fill(main_funestra_cmd, fills_height=False)

        assert not main_funestra_cmd.exists()


class TestResumeMainLock:
    def test_queues_the_unlock_a_main_funestra_was_left_in(self, tmp_path: Path):
        main_funestra_cmd = tmp_path / "main_player_cmd.txt"

        resume_main_lock(main_funestra_cmd, locked=False)

        assert main_funestra_cmd.read_text(encoding="utf-8").splitlines() == ["LOCK_OFF"]

    def test_a_main_funestra_left_holding_its_video_as_one_opens_is_sent_nothing(self, tmp_path: Path):
        main_funestra_cmd = tmp_path / "main_player_cmd.txt"

        resume_main_lock(main_funestra_cmd, locked=True)

        assert not main_funestra_cmd.exists()


class TestWhatARestartBringsBackOfEachFunestra:
    _KEPT_IN_THE_APPS_STATE: ClassVar[dict] = {
        "SET_SPEED": {"main_speed"}, "SPEED_UP": {"main_speed"},
        "SPEED_DOWN": {"main_speed"}, "LOCK_ON": {"main_locked"},
        "LOCK_OFF": {"main_locked"}, "TOGGLE_LOCK": {"main_locked"},
        "SET_MAX_INTENSITY": {"max_intensity"}, "SET_VOLUME": {"volume", "muted"},
        "SHOW": {"main_mode"}, "SET_FILL_HEIGHT": {"main_fills_height"}}
    _NO_SETTING = frozenset({
        "NEXT", "PREV", "QUIT", "RELOAD_PLAYLIST", "SEEK_BACK", "SEEK_FWD", "TRASH", "SHOW_FRAME",
        "CLEAR_FRAME", "SET_PACE", "HOLD_PICTURE", "NEXT_FIX", "PREV_FIX", "PLAY_FILE", "PLAY_NEXT", "NEXT_VERSION",
        "PREV_VERSION", "FORGET_VERSIONS", "LET_GO", "JUMP_TO_FUNSCRIPT", "NEXT_FUNSCRIPTED",
        "LOCK_PRESSED", "SET_FILL_HEIGHT"})
    _RESENT_EVERY_SECOND_BY_THE_DEVICE_ARBITER = frozenset({"SET_TCODE_ENABLED"})
    _ANSWERED_FROM_THE_NEXT_FUNESTRA_ON = frozenset({"FORGET_VERSIONS", "SET_FILL_HEIGHT"})

    def test_every_verb_a_funestra_answers_comes_back_after_a_restart_or_is_no_setting(self):
        named = (set(self._KEPT_IN_THE_APPS_STATE) | self._NO_SETTING
                 | self._RESENT_EVERY_SECOND_BY_THE_DEVICE_ARBITER)
        verbs = {name for name, spelled in vars(funestra_verbs).items() if spelled == name}

        assert verbs - named == set(), f"say how a restart brings back {sorted(verbs - named)}"
        no_longer = named - verbs - self._ANSWERED_FROM_THE_NEXT_FUNESTRA_ON
        assert no_longer == set(), f"a Funestra no longer answers {sorted(no_longer)}"

    def test_what_a_restart_resends_is_what_the_apps_state_keeps(self, tmp_path: Path):
        main_funestra_cmd, portrait_cmd = tmp_path / "main_player_cmd.txt", tmp_path / "portrait_cmd.txt"
        carried = shifted_state(BridgeState())

        resume_what_lives_in_a_funestra(
            carried, main_funestra_cmd_file=main_funestra_cmd,
            satellite_cmd_files={FunTimeFunestra.PORTRAIT: portrait_cmd},
            genau_cmd_file=tmp_path / "genau_cmd.txt")

        assert {line.split()[0] for command_file in (main_funestra_cmd, portrait_cmd)
                for line in command_file.read_text(encoding="utf-8").splitlines()} == {
            funestra_verbs.SET_SPEED, funestra_verbs.LOCK_OFF, funestra_verbs.SET_VOLUME,
            funestra_verbs.SET_FILL_HEIGHT}
        assert {funestra_verbs.SET_SPEED, funestra_verbs.LOCK_OFF, funestra_verbs.SET_VOLUME,
                funestra_verbs.SET_FILL_HEIGHT} <= {
            getattr(funestra_verbs, name) for name in self._KEPT_IN_THE_APPS_STATE}

    def test_what_the_apps_state_keeps_for_a_funestra_is_remembered(self):
        assert set().union(*self._KEPT_IN_THE_APPS_STATE.values()) <= (
            set(RESUMED_FIELDS) | {field.name for field in fields(SatelliteState)})


class TestResumeGenau:
    def test_queues_the_bars_the_hand_was_left_at(self, tmp_path: Path):
        genau_cmd = tmp_path / "genau_cmd.txt"

        resume_genau(genau_cmd, BridgeState(genau_speed=76, genau_amplitude=60, genau_center=30,
                                            genau_flick_seconds=25))

        assert genau_cmd.read_text(encoding="utf-8").splitlines() == [
            "SPEED 76", "AMP 60", "CENTER 30", "FLICK_SECONDS 25",
        ]

    def test_queues_nothing_for_a_hand_left_where_the_next_one_opens(self, tmp_path: Path):
        genau_cmd = tmp_path / "genau_cmd.txt"

        resume_genau(genau_cmd, BridgeState())

        assert not genau_cmd.exists()

    def test_says_a_shape_as_the_steps_that_reach_it(self, tmp_path: Path):
        genau_cmd = tmp_path / "genau_cmd.txt"

        resume_genau(genau_cmd, BridgeState(genau_shape="sawtooth"))

        assert genau_cmd.read_text(encoding="utf-8").splitlines() == [
            "CYCLE_SHAPE", "CYCLE_SHAPE", "CYCLE_SHAPE",
        ]

    def test_queues_the_learned_motion_that_was_running(self, tmp_path: Path):
        genau_cmd = tmp_path / "genau_cmd.txt"

        resume_genau(genau_cmd, BridgeState(genau_learned=True))

        assert genau_cmd.read_text(encoding="utf-8").splitlines() == ["LEARNED_ON"]

    def test_queues_the_robot_hand_off_it_was_left_in(self, tmp_path: Path):
        genau_cmd = tmp_path / "genau_cmd.txt"

        resume_genau(genau_cmd, BridgeState(genau_robot_hand_off=True))

        assert genau_cmd.read_text(encoding="utf-8").splitlines() == ["ROBOT_HAND_OFF"]

    def test_queues_the_unlock_genau_was_left_in(self, tmp_path: Path):
        genau_cmd = tmp_path / "genau_cmd.txt"

        resume_genau(genau_cmd, BridgeState(genau_locked=False))

        assert genau_cmd.read_text(encoding="utf-8").splitlines() == ["LOCK_OFF"]

    _KEPT_IN_THE_APPS_STATE: ClassVar[dict] = {
        "speed": {"genau_speed"}, "amplitude": {"genau_amplitude"},
        "center": {"genau_center"}, "shape": {"genau_shape"},
        "flick_seconds": {"genau_flick_seconds"},
        "learned": {"genau_learned", "genau_robot_hand_off"}, "lock": {"genau_locked"},
        "max_intensity": {"max_intensity"}, "volume": {"volume"},
        "browse_order": {"genau_latest"}, "shapes": {"genau_plays_vr"},
        "hold": {"osr2_control"}}
    _NO_SETTING = frozenset({
        "quit", "flick", "condemn", "play_file", "flip_ends", "pause", "tcode", "hud",
        "without_the_osr2"})

    def test_every_control_genau_has_comes_back_after_a_restart_or_is_no_setting(self):
        named = set(self._KEPT_IN_THE_APPS_STATE) | self._NO_SETTING
        controls = {control.name for control, _ in GENAU_VERBS.values()}

        assert controls == named, (
            f"say how a restart brings back {sorted(controls - named)}; "
            f"Genau no longer has {sorted(named - controls)}")

    def test_a_restart_resends_what_the_apps_state_keeps_for_genau(self, tmp_path: Path):
        genau_cmd = tmp_path / "genau_cmd.txt"

        resume_genau(genau_cmd, replace(shifted_state(BridgeState()), genau_shape="sawtooth"))

        resent = {GENAU_VERBS[line.split()[0]][0].name
                  for line in genau_cmd.read_text(encoding="utf-8").splitlines()}
        assert {field for control in resent for field in self._KEPT_IN_THE_APPS_STATE[control]} == {
            name for name in RESUMED_FIELDS if name.startswith("genau_")
            and name not in ("genau_latest", "genau_plays_vr", "genau_plays_flat",
                             "genau_favorites_filter", "genau_enhanced_filter", "genau_plays_portrait",
                             "genau_plays_landscape")}

    def test_what_the_apps_state_keeps_for_genau_is_remembered(self):
        assert {field for fields in self._KEPT_IN_THE_APPS_STATE.values() for field in fields} <= set(
            RESUMED_FIELDS)

    _KEPT_FOR_ITS_LAUNCH: ClassVar[dict] = {"favorites": ("genau_favorites_filter",), "enhanced": ("genau_enhanced_filter",),
                            "orientations": ("genau_plays_portrait", "genau_plays_landscape")}

    def test_every_verb_genau_answers_on_the_main_funestras_channel_comes_back_at_its_launch(self):
        controls = {control.name for control, _ in GENAUS_VERBS_ON_THE_MAIN_FUNESTRA.values()}

        assert controls == set(self._KEPT_FOR_ITS_LAUNCH)
        assert {field for fields in self._KEPT_FOR_ITS_LAUNCH.values() for field in fields} <= set(
            RESUMED_FIELDS)


class TestOpeningTheMainList:
    def _library(self, tmp_path: Path) -> tuple[MainList, list[str], list[str]]:
        vr_dir, flat_dir = tmp_path / "library" / "VR", tmp_path / "library" / "2D"
        for folder in (vr_dir, flat_dir):
            folder.mkdir(parents=True)
        vr = _videos(vr_dir, "scene one.mp4", "scene two.mp4")
        flat = _videos(flat_dir, "scene three.mp4", "scene four.mp4")
        the_list = MainList(sources=f"{vr_dir}|{flat_dir}", state_dir=tmp_path / "state",
                            vr_dirs=str(vr_dir))
        return the_list, vr, flat

    def test_vr_only_opens_on_vr_videos_whatever_the_last_list_held(self, tmp_path: Path):
        the_list, vr, flat = self._library(tmp_path)
        _write_playlist(the_list.file, [*flat, *vr])

        open_the_main_list(the_list, BridgeState(main_plays_flat=False),
                           state_file=tmp_path / "state" / "shared_bridge_state.ini",
                           on_screen=flat[0])

        assert sorted(the_list.file.read_text(encoding="utf-8").splitlines()) == sorted(vr)

    def test_a_desktop_session_opens_on_its_own_library_whatever_the_headset_left(
        self, tmp_path: Path,
    ):
        _headset_list, vr, flat = self._library(tmp_path)
        desktop = MainList(sources=str(Path(flat[0]).parent), state_dir=tmp_path / "state")
        _write_playlist(desktop.file, [*vr, *flat])

        open_the_main_list(desktop, BridgeState(),
                           state_file=tmp_path / "state" / "shared_bridge_state.ini",
                           on_screen=vr[0])

        assert sorted(desktop.file.read_text(encoding="utf-8").splitlines()) == sorted(flat)

    def test_it_opens_on_the_video_it_was_left_on_so_its_snippet_can_come_back(self, tmp_path: Path):
        the_list, vr, _flat = self._library(tmp_path)

        open_the_main_list(the_list, BridgeState(),
                           state_file=tmp_path / "state" / "shared_bridge_state.ini",
                           on_screen=vr[1])

        assert playlist_opens_on(the_list.file, vr[1]) is True

    def test_with_nothing_let_through_and_nothing_to_hold_its_buttons_go_back_to_their_defaults(
        self, tmp_path: Path,
    ):
        the_list, vr, flat = self._library(tmp_path)
        state_file = tmp_path / "state" / "shared_bridge_state.ini"
        left = BridgeState(main_plays_vr=False, main_plays_flat=False, main_latest=True,
                           main_shuffle_seed=7, volume=40)

        opened = open_the_main_list(the_list, left, state_file=state_file,
                                    on_screen=str(tmp_path / "library" / "gone since.mp4"))

        assert opened == replace(left, main_plays_vr=True, main_plays_flat=True, main_latest=False)
        assert read_shared_state(state_file) == opened
        assert sorted(the_list.file.read_text(encoding="utf-8").splitlines()) == sorted(vr + flat)


class TestPlaylistOpensOn:
    def test_the_video_a_resumed_playlist_leads_with(self, tmp_path: Path):
        a, b = _videos(tmp_path, "a.mp4", "b.mp4")
        playlist = tmp_path / "main_player_playlist.tsv"
        _write_playlist(playlist, [b, a])

        assert playlist_opens_on(playlist, b) is True
        assert playlist_opens_on(playlist, a) is False

    def test_case_alone_is_not_a_different_video(self, tmp_path: Path):
        playlist = tmp_path / "main_player_playlist.tsv"
        _write_playlist(playlist, [str(tmp_path / "Sub" / "a.mp4")])

        assert playlist_opens_on(playlist, str(tmp_path / "sub" / "A.MP4")) is True

    def test_a_funscript_column_does_not_hide_the_video(self, tmp_path: Path):
        a, b = _videos(tmp_path, "a.mp4", "b.mp4")
        playlist = tmp_path / "main_player_playlist.tsv"
        _write_playlist(playlist, [f"{a}\ta.funscript", b])

        assert playlist_opens_on(playlist, a) is True

    def test_an_empty_playlist_opens_on_nothing(self, tmp_path: Path):
        assert playlist_opens_on(tmp_path / "absent.tsv", "C:/v/a.mp4") is False


def test_a_session_opens_with_the_browsers_place_where_it_was_left(tmp_path):
    state_file = tmp_path / "shared_state.ini"
    write_shared_state(state_file, BridgeState(rfb_mode=RfbMode.ORIGENERATOR))

    resumed = resume_shared_state(state_file)

    assert resumed.rfb_mode is RfbMode.ORIGENERATOR
