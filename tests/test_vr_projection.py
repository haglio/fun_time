from __future__ import annotations

import json

import pytest
from app_support import vr_projection
from app_support.vr_projection import Projection

from fun_time_vr.frame_shape import FISHEYE_CIRCLE, FULL_FRAME
from fun_time_vr.projection import (
    PROJECTIONS,
    VR_PROJECTIONS,
    ProjectionMemory,
    choices_for,
    default_projection,
    next_projection,
    previous_projection,
)


@pytest.fixture
def library(tmp_path):
    videos = tmp_path / "videos" / "videos"
    metadata = tmp_path / "videos" / "metadata"
    (videos / "VR" / "finished").mkdir(parents=True)
    (videos / "2D" / "non_AI").mkdir(parents=True)
    metadata.mkdir(parents=True)
    return videos, metadata


class TestDefaults:
    def test_video_under_a_vr_dir_defaults_to_equirect_180_sbs(self, library):
        videos, _ = library
        video = videos / "VR" / "finished" / "scene one.mp4"

        assert default_projection(str(video), [videos / "VR" / "finished"]) == Projection.EQUIRECT_180_SBS

    def test_2d_video_defaults_to_flat(self, library):
        videos, _ = library
        video = videos / "2D" / "non_AI" / "scene two.mp4"

        assert default_projection(str(video), [videos / "VR" / "finished"]) == Projection.FLAT

    def test_fisheye_filename_hint_wins(self, library):
        videos, _ = library
        video = videos / "VR" / "finished" / "scene three (fisheye) (1440).mp4"

        assert default_projection(str(video), [videos / "VR"]) == Projection.FISHEYE_190_SBS

    def test_mkx200_filename_hint_wins(self, library):
        videos, _ = library
        video = videos / "VR" / "finished" / "scene four MKX200.mp4"

        assert default_projection(str(video), [videos / "VR"]) == Projection.MKX200_SBS

    def test_a_name_that_reads_like_a_vr_master_opens_flat_outside_the_vr_dirs(self, library):
        videos, _ = library

        for name in ("scene five_LR_180.mp4", "scene five_360p.mp4"):
            assert default_projection(str(videos / "2D" / "non_AI" / name), [videos / "VR"]) == Projection.FLAT

    def test_1080p_name_is_not_mistaken_for_180(self, library):
        videos, _ = library
        video = videos / "2D" / "non_AI" / "scene six 1080p.mp4"

        assert default_projection(str(video), [videos / "VR"]) == Projection.FLAT

    def test_360_filename_hint(self, library):
        videos, _ = library
        video = videos / "VR" / "finished" / "scene seven_360.mp4"

        assert default_projection(str(video), [videos / "VR"]) == Projection.EQUIRECT_360


class TestCycle:
    def test_the_stops_are_the_mappings_and_the_angle_is_dialed_on_each(self):
        assert PROJECTIONS == (
            Projection.FLAT, Projection.EQUIRECT_180_SBS, Projection.FISHEYE_180_SBS, Projection.FISHEYE_200_STEREOGRAPHIC_SBS,
            Projection.FISHEYE_200_EQUISOLID_SBS, Projection.RECTILINEAR_SBS, Projection.EQUIRECT_360)

    def test_a_vr_videos_stops_are_the_same_without_flat(self):
        assert tuple(projection for projection in PROJECTIONS if projection != Projection.FLAT) == VR_PROJECTIONS

    @pytest.mark.parametrize("choices", [PROJECTIONS, VR_PROJECTIONS])
    def test_cycles_through_every_choice_and_wraps(self, choices):
        seen = [choices[0]]
        while (step := next_projection(seen[-1], choices)) != choices[0]:
            seen.append(step)

        assert tuple(seen) == choices

    @pytest.mark.parametrize("choices", [PROJECTIONS, VR_PROJECTIONS])
    def test_a_projection_off_the_choices_steps_onto_their_first(self, choices):
        assert next_projection(Projection.FISHEYE_190_SBS, choices) == choices[0]
        assert next_projection("no_such_projection", choices) == choices[0]

    @pytest.mark.parametrize("choices", [PROJECTIONS, VR_PROJECTIONS])
    def test_stepping_back_walks_the_same_ring_the_other_way(self, choices):
        for projection in choices:
            assert previous_projection(next_projection(projection, choices), choices) == projection


class TestTheChoicesForAVideo:
    def test_a_video_filed_as_a_vr_video_is_never_offered_flat(self, library):
        videos, _metadata = library

        assert choices_for(videos / "VR" / "finished" / "scene one.mp4", [videos / "VR"]) == VR_PROJECTIONS

    def test_a_flat_video_is_offered_no_projection_even_with_a_vr_projection_in_its_name(self, library):
        videos, _metadata = library

        assert choices_for(videos / "2D" / "non_AI" / "scene one.mp4", [videos / "VR"]) == ()
        assert choices_for(videos / "2D" / "non_AI" / "scene one_180.mp4", [videos / "VR"]) == ()

    def test_a_vr_video_of_a_reorganized_library_is_never_offered_flat_whatever_folders_were_named(self, tmp_path):
        videos = tmp_path / "library" / "items" / "originals" / "videos"
        vr_video = videos / "VR" / Projection.EQUIRECT_180_SBS / "non_AI" / "full" / "other" / "scene one.mp4"
        flat_video = videos / "2D" / "landscape" / "non_AI" / "full" / "other" / "scene two.mp4"

        assert choices_for(vr_video, [videos / "VR"]) == VR_PROJECTIONS
        assert choices_for(vr_video, []) == VR_PROJECTIONS
        assert choices_for(flat_video, [videos]) == ()


class TestSidecarPersistence:
    def test_save_creates_a_sidecar_in_the_metadata_mirror(self, library):
        videos, metadata = library
        video = videos / "VR" / "finished" / "scene one.mp4"

        assert ProjectionMemory(metadata).save(str(video), Projection.FISHEYE_190_SBS) is True

        sidecar = metadata / "VR" / "finished" / "scene one.json"
        assert json.loads(sidecar.read_text(encoding="utf-8")) == {
            "vr": {"projection": "fisheye_190_sbs"}
        }

    def test_save_merges_into_an_existing_sidecar_preserving_foreign_fields(self, library):
        videos, metadata = library
        video = videos / "2D" / "non_AI" / "scene two.mp4"
        sidecar = metadata / "2D" / "non_AI" / "scene two.json"
        sidecar.parent.mkdir(parents=True)
        sidecar.write_text(
            json.dumps({"video": {"action": "alpha"}, "version": {"group": "g1"}}, indent=2) + "\n",
            encoding="utf-8",
        )

        ProjectionMemory(metadata).save(str(video), Projection.EQUIRECT_180_SBS)

        payload = json.loads(sidecar.read_text(encoding="utf-8"))
        assert payload["video"] == {"action": "alpha"}
        assert payload["version"] == {"group": "g1"}
        assert payload["vr"] == {"projection": "equirect_180_sbs"}

    def test_save_outside_the_library_is_a_refusal_not_a_stray_file(self, library, tmp_path):
        _, metadata = library
        outsider = tmp_path / "elsewhere" / "scene.mp4"

        assert ProjectionMemory(metadata).save(str(outsider), Projection.FLAT) is False

    def test_saved_projection_reads_back(self, library):
        videos, metadata = library
        video = videos / "VR" / "finished" / "scene one.mp4"
        memory = ProjectionMemory(metadata)
        memory.save(str(video), Projection.MKX200_SBS)

        assert memory.saved(str(video)) == Projection.MKX200_SBS

    def test_what_reads_back_is_one_of_the_projections_every_app_shares(self, library):
        videos, metadata = library
        video = videos / "VR" / "finished" / "scene eight.mp4"
        memory = ProjectionMemory(metadata)
        memory.save(str(video), Projection.FISHEYE_180_SBS)

        assert memory.saved(str(video)) is vr_projection.Projection.FISHEYE_180_SBS

    def test_a_saved_flat_reads_back_though_no_vr_video_is_filed_under_it(self, library):
        videos, metadata = library
        video = videos / "2D" / "non_AI" / "scene nine_180.mp4"
        memory = ProjectionMemory(metadata)
        memory.save(str(video), Projection.FLAT)

        assert memory.saved(str(video)) == Projection.FLAT
        assert vr_projection.chosen_in(json.loads(next(metadata.rglob('*.json')).read_text(encoding='utf-8'))) is None

    def test_saved_projection_ignores_a_value_no_longer_in_the_cycle(self, library):
        videos, metadata = library
        video = videos / "VR" / "finished" / "scene one.mp4"
        sidecar = metadata / "VR" / "finished" / "scene one.json"
        sidecar.parent.mkdir(parents=True)
        sidecar.write_text(json.dumps({"vr": {"projection": "retired_mode"}}), encoding="utf-8")

        assert ProjectionMemory(metadata).saved(str(video)) is None

    def test_saved_projection_none_without_a_sidecar(self, library):
        videos, metadata = library
        video = videos / "VR" / "finished" / "scene one.mp4"

        assert ProjectionMemory(metadata).saved(str(video)) is None

    def test_a_choice_for_a_video_in_a_vr_folder_on_another_drive_is_remembered(self, tmp_path):
        metadata = tmp_path / "local" / "videos" / "metadata"
        metadata.mkdir(parents=True)
        where_every_vr_video_is_on_the_cloud_drive_alone = (
            tmp_path / "cloud" / "videos" / "videos" / "VR" / "finished")
        video = where_every_vr_video_is_on_the_cloud_drive_alone / "scene one.mp4"
        memory = ProjectionMemory(metadata, (where_every_vr_video_is_on_the_cloud_drive_alone,))

        assert memory.save(str(video), Projection.MKX200_SBS) is True

        assert (metadata / "VR" / "finished" / "scene one.json").is_file()
        assert memory.resolve(str(video)) == Projection.MKX200_SBS


class TestResolve:
    def test_flat_saved_for_a_flat_video_beats_the_vr_default_its_name_gives(self, library):
        videos, metadata = library
        video = videos / "2D" / "non_AI" / "scene one_180.mp4"
        memory = ProjectionMemory(metadata, (videos / "VR",))
        memory.save(str(video), Projection.FLAT)

        assert memory.resolve(str(video)) == Projection.FLAT

    def test_falls_back_to_the_default_when_nothing_is_saved(self, library):
        videos, metadata = library
        video = videos / "VR" / "finished" / "scene one.mp4"

        assert ProjectionMemory(metadata, (videos / "VR",)).resolve(str(video)) == Projection.EQUIRECT_180_SBS

    def test_no_metadata_root_still_yields_a_default(self, library):
        videos, _ = library
        video = videos / "VR" / "finished" / "scene one.mp4"

        assert ProjectionMemory(None, (videos / "VR",)).resolve(str(video)) == Projection.EQUIRECT_180_SBS


class TestWhatTheFrameshowed:
    def test_a_video_whose_frame_is_a_circle_opens_as_a_fisheye(self, library):
        videos, metadata = library
        video = videos / "VR" / "finished" / "scene one.mp4"
        memory = ProjectionMemory(metadata, (videos / "VR",))

        memory.note_shape(str(video), FISHEYE_CIRCLE)

        assert memory.resolve(str(video)) == Projection.FISHEYE_180_SBS

    def test_his_own_choice_outranks_what_the_frame_showed(self, library):
        videos, metadata = library
        video = videos / "VR" / "finished" / "scene one.mp4"
        memory = ProjectionMemory(metadata, (videos / "VR",))
        memory.note_shape(str(video), FISHEYE_CIRCLE)

        memory.save(str(video), Projection.EQUIRECT_180_SBS)

        assert memory.resolve(str(video)) == Projection.EQUIRECT_180_SBS

    def test_a_name_that_says_which_fisheye_it_is_outranks_the_frame(self, library):
        videos, metadata = library
        video = videos / "VR" / "finished" / "scene three (fisheye).mp4"
        memory = ProjectionMemory(metadata, (videos / "VR",))

        memory.note_shape(str(video), FISHEYE_CIRCLE)

        assert memory.resolve(str(video)) == Projection.FISHEYE_190_SBS

    def test_a_frame_that_fills_the_frame_leaves_the_default_alone(self, library):
        videos, metadata = library
        video = videos / "VR" / "finished" / "scene one.mp4"
        memory = ProjectionMemory(metadata, (videos / "VR",))

        memory.note_shape(str(video), FULL_FRAME)

        assert memory.resolve(str(video)) == Projection.EQUIRECT_180_SBS

    def test_both_things_kept_about_a_video_share_its_one_record(self, library):
        videos, metadata = library
        video = videos / "VR" / "finished" / "scene one.mp4"
        memory = ProjectionMemory(metadata, (videos / "VR",))

        memory.save(str(video), Projection.MKX200_SBS)
        memory.note_shape(str(video), FISHEYE_CIRCLE)

        sidecar = metadata / "VR" / "finished" / "scene one.json"
        assert json.loads(sidecar.read_text(encoding="utf-8")) == {
            "vr": {"projection": "mkx200_sbs", "frame_shape": "fisheye_circle"}
        }


class TestTheFieldOfViewAndHeightDialedForAVideo:
    def test_a_video_nobody_has_dialed_has_neither(self, library):
        videos, metadata = library
        video = videos / "VR" / "finished" / "scene one.mp4"

        memory = ProjectionMemory(metadata)

        assert memory.saved_fov(str(video)) is None
        assert memory.saved_height(str(video)) is None

    def test_both_read_back(self, library):
        videos, metadata = library
        video = videos / "VR" / "finished" / "scene one.mp4"
        memory = ProjectionMemory(metadata)

        assert memory.save_fov(str(video), 143.0) is True
        assert memory.save_height(str(video), 1.25) is True

        assert memory.saved_fov(str(video)) == 143.0
        assert memory.saved_height(str(video)) == 1.25

    def test_they_share_the_one_record_with_the_projection(self, library):
        videos, metadata = library
        video = videos / "VR" / "finished" / "scene one.mp4"
        memory = ProjectionMemory(metadata, (videos / "VR",))

        memory.save(str(video), Projection.FISHEYE_180_SBS)
        memory.save_fov(str(video), 143.0)
        memory.save_height(str(video), 1.25)

        sidecar = metadata / "VR" / "finished" / "scene one.json"
        assert json.loads(sidecar.read_text(encoding="utf-8")) == {
            "vr": {"projection": "fisheye_180_sbs", "fov": 143.0, "height": 1.25}
        }

    def test_what_is_not_a_positive_number_reads_as_unset(self, library):
        videos, metadata = library
        video = videos / "VR" / "finished" / "scene one.mp4"
        sidecar = metadata / "VR" / "finished" / "scene one.json"
        sidecar.parent.mkdir(parents=True)
        for kept in ("wide", -3, 0, True, None, float("inf")):
            sidecar.write_text(json.dumps({"vr": {"fov": kept, "height": kept}}), encoding="utf-8")

            memory = ProjectionMemory(metadata)

            assert memory.saved_fov(str(video)) is None, kept
            assert memory.saved_height(str(video)) is None, kept


class TestWhichVideosAreWorthALook:
    def test_a_vr_video_nobody_has_chosen_for_or_looked_at(self, library):
        videos, metadata = library
        video = videos / "VR" / "finished" / "scene one.mp4"

        assert ProjectionMemory(metadata, (videos / "VR",)).wants_a_look(str(video))

    def test_not_one_already_looked_at(self, library):
        videos, metadata = library
        video = videos / "VR" / "finished" / "scene one.mp4"
        memory = ProjectionMemory(metadata, (videos / "VR",))
        memory.note_shape(str(video), FULL_FRAME)

        assert not memory.wants_a_look(str(video))

    def test_not_one_he_has_chosen_for(self, library):
        videos, metadata = library
        video = videos / "VR" / "finished" / "scene one.mp4"
        memory = ProjectionMemory(metadata, (videos / "VR",))
        memory.save(str(video), Projection.FISHEYE_220_SBS)

        assert not memory.wants_a_look(str(video))

    def test_not_a_flat_video_or_one_whose_name_settles_it(self, library):
        videos, metadata = library
        memory = ProjectionMemory(metadata, (videos / "VR",))

        assert not memory.wants_a_look(str(videos / "2D" / "non_AI" / "scene two.mp4"))
        assert not memory.wants_a_look(str(videos / "VR" / "finished" / "scene four MKX200.mp4"))
        assert not memory.wants_a_look(str(videos / "VR" / "finished" / "scene seven_360.mp4"))
