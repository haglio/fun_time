from __future__ import annotations

import json
from pathlib import Path

from app_support import video_ids

from fun_time.media_metadata import recorded_for
from main_funestra.clip_nav import ClipNav
from tests.clip_records import ClipRecord


def _built(videos, metadata_root) -> ClipNav:
    return ClipNav.of({video: recorded_for(video, metadata_root) for video in videos})


def _sidecar(lib: Path, meta: Path, rel: str, payload: dict) -> Path:
    v = lib / rel
    v.parent.mkdir(parents=True, exist_ok=True)
    v.write_bytes(b"x")
    satellite = (meta / v.relative_to(lib)).with_suffix(".json")
    satellite.parent.mkdir(parents=True, exist_ok=True)
    satellite.write_text(json.dumps(payload), encoding="utf-8")
    return v


def _scene_id(lib: Path, meta: Path, scene: Path) -> str:
    return video_ids.id_of((meta / scene.relative_to(lib)).with_suffix(".json"))


def _clip(lib: Path, meta: Path, rel: str, record: ClipRecord) -> Path:
    return _sidecar(lib, meta, rel, {
        "video": {"action": "Alpha"},
        "clip": record.recorded(),
    })


class TestClipNav:
    def _nav(self, tmp_path):
        lib, meta = tmp_path / "videos" / "videos", tmp_path / "videos" / "metadata"
        clips = [
            _clip(lib, meta, "w/Ann Bly - Alpha Scene 2.mp4", ClipRecord("Vol6", 9, "Alpha Scene 2", "Ann Bly")),
            _clip(lib, meta, "w/Jane Doe - Scene Two.mp4", ClipRecord("Vol6", 1, "Scene Two", "Jane Doe")),
            _clip(lib, meta, "w/Ada Roe - Alpha Scene 2.mp4", ClipRecord("Vol6", 7, "Alpha Scene 2", "Ada Roe")),
            _clip(lib, meta, "w/Bryn Vance - Taylor Rain.mp4", ClipRecord("Vol10", 1, "Taylor Rain's Offroad Adventure", "Bryn Vance")),
        ]
        full = _sidecar(lib, meta, "other/Alpha Scene 2 - Ann Bly 1080p.mp4", {})
        nav = _built([*clips, full], meta)
        return nav, clips, full

    def test_compilation_of_names_the_volume_a_clip_came_from(self, tmp_path):
        nav, clips, full = self._nav(tmp_path)

        assert nav.compilation_of(clips[0]) == "Vol6"
        assert nav.compilation_of(full) == ""

    def test_compilation_playlist_orders_by_index(self, tmp_path):
        nav, clips, _ = self._nav(tmp_path)
        order = nav.compilation_playlist(clips[0])
        names = [p.stem.split(" - ")[0] for p in order]
        assert names == ["Jane Doe", "Ada Roe", "Ann Bly"]

    def test_compilation_playlist_excludes_other_volumes(self, tmp_path):
        nav, clips, _ = self._nav(tmp_path)
        order = nav.compilation_playlist(clips[1])
        assert all("Vol10" not in str(p) for p in order)
        assert len(order) == 3

    def test_compilation_playlist_empty_for_non_clip(self, tmp_path):
        nav, _, full = self._nav(tmp_path)
        assert nav.compilation_playlist(full) == []

    def test_full_vid_of_matches_source_and_performer(self, tmp_path):
        nav, clips, full = self._nav(tmp_path)
        assert nav.full_vid_of(clips[0]) == full

    def test_full_vid_of_none_when_absent(self, tmp_path):
        nav, clips, _ = self._nav(tmp_path)
        assert nav.full_vid_of(clips[1]) is None

    def test_clip_of_reverse_matches(self, tmp_path):
        nav, clips, full = self._nav(tmp_path)
        assert nav.clip_of(full) == clips[0]

    def test_clip_of_ignores_a_performer_with_several_scenes(self, tmp_path):
        lib, meta = tmp_path / "videos" / "videos", tmp_path / "videos" / "metadata"
        clip = _clip(lib, meta, "w/Nora Quill - Nora Quill To the Brink.mp4", ClipRecord("Vol1", 11, "Nora Quill To the Brink", "Nora Quill"))
        stranger = _sidecar(lib, meta, "other/Nora Quill - 9934197-720p.mp4", {})
        other = _sidecar(lib, meta, "other/Nora-Quill-2_1080-jx3sHGzf.mp4", {})
        nav = _built([clip, stranger, other], meta)
        assert nav.clip_of(stranger) is None
        assert nav.full_vid_of(clip) is None

    def test_compilation_playlist_keeps_one_slot_per_scene(self, tmp_path):
        lib, meta = tmp_path / "videos" / "videos", tmp_path / "videos" / "metadata"
        original = _clip(lib, meta, "w/Jane Doe - Scene Two.mp4", ClipRecord("Vol6", 1, "Scene Two", "Jane Doe"))
        upscaled = _clip(lib, meta, "w/Jane Doe - Scene Two_apo8_iris2.mp4", ClipRecord("Vol6", 1, "Scene Two", "Jane Doe"))
        upscaled.write_bytes(b"x" * 500)
        other = _clip(lib, meta, "w/Marlow Sterne - Alpha 1.mp4", ClipRecord("Vol6", 2, "Alpha Scene 1", "Marlow Sterne"))
        nav = _built([original, upscaled, other], meta)

        playlist = nav.compilation_playlist(original)

        assert playlist == [upscaled, other]

    def test_a_scene_named_performer_resolution_hash_is_found_as_her_only_one(self, tmp_path):
        lib, meta = tmp_path / "videos" / "videos", tmp_path / "videos" / "metadata"
        clip = _clip(lib, meta, "w/Iris Fenn - Scene Five 3.mp4", ClipRecord("Vol4", 4, "Scene Five 3", "Iris Fenn"))
        scene = _sidecar(lib, meta, "other/Iris-Fenn_540-fDn1L7uT.mp4", {})
        nav = _built([clip, scene], meta)

        assert nav.full_vid_of(clip) == scene

    def test_a_second_scene_of_hers_turns_her_one_match_into_none(self, tmp_path):
        lib, meta = tmp_path / "videos" / "videos", tmp_path / "videos" / "metadata"
        clip = _clip(lib, meta, "w/Nora Quill - Nora Quill To the Brink.mp4", ClipRecord("Vol1", 11, "Nora Quill To the Brink", "Nora Quill"))
        one = _sidecar(lib, meta, "other/Nora-Quill-1_540-aa11bb22.mp4", {})
        another = _sidecar(lib, meta, "other/Nora-Quill-2_1080-cc33dd44.mp4", {})

        assert _built([clip, one], meta).full_vid_of(clip) == one
        assert _built([clip, one, another], meta).full_vid_of(clip) is None

    def test_re_encodes_of_one_scene_are_not_ambiguous(self, tmp_path):
        lib, meta = tmp_path / "videos" / "videos", tmp_path / "videos" / "metadata"
        clip = _clip(lib, meta, "w/Iris Fenn - Scene Five 3.mp4", ClipRecord("Vol4", 4, "Scene Five 3", "Iris Fenn"))
        plain = _sidecar(lib, meta, "other/Iris-Fenn_540-fDn1L7uT.mp4", {})
        upscaled = _sidecar(lib, meta, "other/Iris-Fenn_540-fDn1L7uT_iris2.mp4", {})
        upscaled.write_bytes(b"x" * 400)
        nav = _built([clip, plain, upscaled], meta)

        assert nav.full_vid_of(clip) == upscaled

    def test_clip_jump_never_returns_the_file_you_are_on(self, tmp_path):
        lib, meta = tmp_path / "videos" / "videos", tmp_path / "videos" / "metadata"
        clip = _clip(lib, meta, "w/Ann Bly - Alpha Scene 2.mp4", ClipRecord("Vol6", 9, "Alpha Scene 2", "Ann Bly"))
        nav = _built([clip], meta)

        assert nav.clip_of(clip) is None

    def test_clip_of_none_for_unrelated(self, tmp_path):
        _nav, clips, full = self._nav(tmp_path)
        lib = tmp_path / "videos" / "videos"
        stranger = _sidecar(lib, tmp_path / "videos" / "metadata", "other/Some Random Movie.mp4", {})
        nav2 = _built([*clips, full, stranger], tmp_path / "videos" / "metadata")
        assert nav2.clip_of(stranger) is None


class TestTheSceneEvolverMatchedByFrames:
    def test_it_outranks_the_scene_the_names_would_pick(self, tmp_path):
        lib, meta = tmp_path / "videos" / "videos", tmp_path / "videos" / "metadata"
        named_for_her = _sidecar(lib, meta, "other/Nora-Quill-2_1080-jx3sHGzf.mp4", {})
        where_her_frames_are = _sidecar(lib, meta, "other/redacted_540-EhWGJW62.mp4", {})
        clip = _clip(lib, meta, "w/Nora Quill - Nora Quill To the Brink.mp4", ClipRecord("Vol1", 11, "Nora Quill To the Brink", "Nora Quill", full_video_id=_scene_id(lib, meta, where_her_frames_are), scene_offset=808.2))
        nav = _built([clip, named_for_her, where_her_frames_are], meta)

        assert nav.full_vid_of(clip) == where_her_frames_are

    def test_clip_jump_uses_the_recorded_scene(self, tmp_path):
        lib, meta = tmp_path / "videos" / "videos", tmp_path / "videos" / "metadata"
        scene = _sidecar(lib, meta, "other/Nora-Quill-2_1080-jx3sHGzf.mp4", {})
        mine = _clip(lib, meta, "w/Nora Quill - Nora Quill To the Brink.mp4", ClipRecord("Vol1", 11, "Nora Quill To the Brink", "Nora Quill", full_video_id=_scene_id(lib, meta, scene), scene_offset=808.2))
        other = _clip(lib, meta, "w/Nora Quill - Crooked Lane.mp4", ClipRecord("Vol2", 3, "Crooked Lane", "Nora Quill", full_video_id=_scene_id(lib, meta, lib / "other" / "redacted_540-EhWGJW62.mp4"), scene_offset=12.0))
        nav = _built([mine, other, scene], meta)

        assert nav.clip_of(scene) == mine

    def test_a_match_evolver_made_on_one_version_holds_for_every_version(self, tmp_path):
        lib, meta = tmp_path / "videos" / "videos", tmp_path / "videos" / "metadata"
        plain = _sidecar(lib, meta, "other/Nora-Quill-1_540-izB4YKFa.mp4", {})
        upscale = _sidecar(lib, meta, "other/Nora-Quill-1_540-izB4YKFa_apo8_iris2.mp4", {})
        upscale.write_bytes(b"x" * 400)
        decoy = _sidecar(lib, meta, "other/Nora-Quill-2_1080-QQ7mnbEt.mp4", {})
        clip = _clip(lib, meta, "w/Nora Quill - Nights of Nonsense 8.mp4", ClipRecord("Vol1", 9, "Nights of Nonsense 8", "Nora Quill", full_video_id=_scene_id(lib, meta, plain), scene_offset=808.2))
        nav = _built([clip, plain, upscale, decoy], meta)

        assert nav.clip_of(upscale) == clip
        assert nav.full_vid_of(clip) == upscale

    def test_a_version_named_on_its_own_is_reunited_only_by_evolvers_family(self, tmp_path):
        lib, meta = tmp_path / "videos" / "videos", tmp_path / "videos" / "metadata"
        family = {"version": {"group": "redacted_540-pacI21CK"}}
        original = _sidecar(lib, meta, "other/redacted_540-pacI21CK.mp4", family)
        upscale = _sidecar(lib, meta, "other/redacted Beta Cut 4k 60fps.mp4", family)
        upscale.write_bytes(b"x" * 600)
        clip = _clip(lib, meta, "w/redacted - Scene Three 8.mp4", ClipRecord("Vol7", 4, "Scene Three 8", "redacted", full_video_id=_scene_id(lib, meta, original), scene_offset=1109.6))
        nav = _built([clip, original, upscale], meta)

        assert nav.full_vid_of(clip) == upscale
        assert nav.clip_of(upscale) == clip


class TestMatchingOnNames:
    def test_a_performers_name_inside_a_title_is_no_title_word(self, tmp_path):
        lib, meta = tmp_path / "videos" / "videos", tmp_path / "videos" / "metadata"
        named_for_her = _clip(lib, meta, "w/Nora Quill - Nora Quill To the Brink.mp4", ClipRecord("Vol1", 11, "Nora Quill To the Brink", "Nora Quill"))
        named_for_her.write_bytes(b"x" * 400)
        crooked_lane = _clip(lib, meta, "w/Nora Quill - Crooked Lane.mp4", ClipRecord("Vol2", 3, "Crooked Lane", "Nora Quill"))
        scene = _sidecar(lib, meta, "other/Nora Quill - Crooked Lane 1080p.mp4", {})
        nav = _built([named_for_her, crooked_lane, scene], meta)

        assert nav.clip_of(scene) == crooked_lane

    def test_a_file_sharing_only_the_performer_is_not_the_clips_scene(self, tmp_path):
        lib, meta = tmp_path / "videos" / "videos", tmp_path / "videos" / "metadata"
        clip = _clip(lib, meta, "w/Ann Bly - Alpha Scene 2.mp4", ClipRecord("Vol6", 9, "Alpha Scene 2", "Ann Bly"))
        scene = _sidecar(lib, meta, "other/Alpha Scene 2 - Ann Bly 1080p.mp4", {})
        hers_too = _sidecar(lib, meta, "other/Ann Bly - 7781-720p.mp4", {})
        hers_too.write_bytes(b"x" * 400)
        nav = _built([clip, scene, hers_too], meta)

        assert nav.full_vid_of(clip) == scene
        assert nav.clip_of(hers_too) is None

    def test_a_scene_whose_title_begins_anothers_is_a_second_scene(self, tmp_path):
        lib, meta = tmp_path / "videos" / "videos", tmp_path / "videos" / "metadata"
        clip = _clip(lib, meta, "w/Jane Doe - Scene Five 3.mp4", ClipRecord("Vol4", 4, "Scene Five 3", "Jane Doe"))
        alpha = _sidecar(lib, meta, "other/Jane-Doe-Alpha_540-aa11bb22.mp4", {})
        alpha_beta = _sidecar(lib, meta, "other/Jane-Doe-Alpha-Beta_540-cc33dd44.mp4", {})
        nav = _built([clip, alpha, alpha_beta], meta)

        assert nav.full_vid_of(clip) is None
        assert nav.clip_of(alpha) is None


def test_a_scene_and_its_apo8_iris2_upscale_are_one_scene(tmp_path):
    lib, meta = tmp_path / "videos" / "videos", tmp_path / "videos" / "metadata"
    clip = _clip(lib, meta, "w/Nora Quill - Nights of Nonsense 8.mp4", ClipRecord("Vol1", 9, "Nights of Nonsense 8", "Nora Quill"))
    plain = _sidecar(lib, meta, "other/Nora-Quill_540-izB4YKFa.mp4", {})
    upscale = _sidecar(lib, meta, "other/Nora-Quill_540-izB4YKFa_apo8_iris2.mp4", {})
    upscale.write_bytes(b"x" * 400)
    nav = _built([clip, plain, upscale], meta)

    assert nav.full_vid_of(clip) == upscale
    assert nav.clip_of(plain) == clip


class TestAClipCutStraightFromItsScene:
    def _pair(self, tmp_path):
        lib, meta = tmp_path / "videos" / "videos", tmp_path / "videos" / "metadata"
        scene = _sidecar(lib, meta, "other/Beta Scene 4k.mp4", {})
        portrait = _sidecar(lib, meta, "other/Beta Scene portrait.mp4",
                            {"clip": {"full_video_id": _scene_id(lib, meta, scene)}})
        return _built([scene, portrait], meta), scene, portrait

    def test_it_has_no_compilation_to_play(self, tmp_path):
        nav, _scene, portrait = self._pair(tmp_path)

        assert nav.compilation_playlist(portrait) == []

    def test_it_jumps_to_its_scene_and_back_with_no_name_to_match(self, tmp_path):
        nav, scene, portrait = self._pair(tmp_path)

        assert nav.full_vid_of(portrait) == scene
        assert nav.clip_of(scene) == portrait


class TestAFileThatVanishedMidScan:
    def test_a_file_evolver_moved_since_the_index_was_built_weighs_nothing(self, tmp_path):
        lib, meta = tmp_path / "videos" / "videos", tmp_path / "videos" / "metadata"
        clip = _clip(lib, meta, "w/Iris Fenn - Scene Five 3.mp4", ClipRecord("Vol4", 4, "Scene Five 3", "Iris Fenn"))
        gone = _sidecar(lib, meta, "other/Iris-Fenn_540-fDn1L7uT.mp4", {})
        here = _sidecar(lib, meta, "other/Iris-Fenn_540-fDn1L7uT_iris2.mp4", {})
        here.write_bytes(b"x" * 400)
        nav = _built([clip, gone, here], meta)
        gone.unlink()

        assert nav.full_vid_of(clip) == here


class TestTitles:
    def test_the_colon_windows_keeps_out_of_the_file_name_survives_in_the_record(self, tmp_path):
        lib, meta = tmp_path / "videos" / "videos", tmp_path / "videos" / "metadata"
        clip = _clip(lib, meta, "w/Jane Doe - Alpha Study Part Two.mp4", ClipRecord("Vol2", 3, "Alpha Study: Part Two", "Jane Doe"))
        nav = _built([clip], meta)

        assert nav.title_of(clip) == "Jane Doe - Alpha Study: Part Two"

    def test_the_name_evolver_recorded_is_what_the_video_is_called(self, tmp_path):
        lib, meta = tmp_path / "videos" / "videos", tmp_path / "videos" / "metadata"
        scene = _sidecar(lib, meta, "other/Jane-Doe_540-hQ2vLm8t.mp4",
                         {"title": "Jane Doe - Alpha Study 3"})
        nav = _built([scene], meta)

        assert nav.title_of(scene) == "Jane Doe - Alpha Study 3"

    def test_a_video_no_clip_names_keeps_the_family_it_was_recorded_under(self, tmp_path):
        lib, meta = tmp_path / "videos" / "videos", tmp_path / "videos" / "metadata"
        scene = _sidecar(lib, meta, "other/Jane-Doe_540-hQ2vLm8t_apo8_iris2.mp4",
                         {"version": {"group": "Jane-Doe_540-hQ2vLm8t"}})
        nav = _built([scene], meta)

        assert nav.title_of(scene) == "Jane-Doe_540-hQ2vLm8t"

    def test_a_video_with_nothing_recorded_at_all_keeps_its_filename(self, tmp_path):
        lib, meta = tmp_path / "videos" / "videos", tmp_path / "videos" / "metadata"
        scene = _sidecar(lib, meta, "other/Jane-Doe_540-hQ2vLm8t.mp4", {})
        nav = _built([scene], meta)

        assert nav.title_of(scene) == "Jane-Doe_540-hQ2vLm8t"

    def test_half_a_record_still_names_the_scene_better_than_the_filename(self, tmp_path):
        lib, meta = tmp_path / "videos" / "videos", tmp_path / "videos" / "metadata"
        performer_only = _clip(lib, meta, "w/Jane Doe - 1.mp4", ClipRecord("Vol2", 1, "", "Jane Doe"))
        source_only = _clip(lib, meta, "w/Alpha Study 4.mp4", ClipRecord("Vol2", 2, "Alpha Study 4", ""))
        neither = _clip(lib, meta, "w/hQ2vLm8t.mp4", ClipRecord("Vol2", 3, "", ""))
        nav = _built([performer_only, source_only, neither], meta)

        assert nav.title_of(performer_only) == "Jane Doe"
        assert nav.title_of(source_only) == "Alpha Study 4"
        assert nav.title_of(neither) == "hQ2vLm8t"


class TestEveryClipOfAFullVideo:
    def test_every_clip_cut_from_a_full_video_is_found_one_per_clip(self, tmp_path):
        lib, meta = tmp_path / "videos" / "videos", tmp_path / "videos" / "metadata"
        scene = _sidecar(lib, meta, "other/Nora-Quill-2_1080-jx3sHGzf.mp4", {})
        scene_id = _scene_id(lib, meta, scene)
        first = _clip(lib, meta, "w/Nora Quill - Nora Quill To the Brink.mp4", ClipRecord("Vol1", 11, "Nora Quill To the Brink", "Nora Quill", full_video_id=scene_id, scene_offset=808.2))
        second = _clip(lib, meta, "w/Nora Quill - Crooked Lane.mp4", ClipRecord("Vol2", 3, "Crooked Lane", "Nora Quill", full_video_id=scene_id, scene_offset=12.0))
        nav = _built([first, second, scene], meta)

        assert sorted(nav.clips_of(scene)) == sorted([first, second])
        assert nav.clip_of(scene) in (first, second)

    def test_a_clip_has_no_clips_cut_from_it(self, tmp_path):
        nav, clips, _full = TestClipNav()._nav(tmp_path)

        assert nav.clips_of(clips[0]) == []
