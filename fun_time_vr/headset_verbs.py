from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from pathlib import Path

from app_support import library_layout, library_moves
from app_support.vr_projection import Projection
from funestra.control_registry import Control, Verb, bind, look_up

from fun_time.event_log import SOURCE_MAIN, flash_message
from fun_time.vr_main_funestra_verbs import (
    CYCLE_PROJECTION,
    CYCLE_PROJECTION_BACK,
    LAYOUT_RESET,
    NEXT_SCENE,
    PREV_SCENE,
    RECENTER,
    TILT_DOWN,
    TILT_RESET,
    TILT_UP,
)

from .layout import clamp_tilt
from .projection import (
    KeptForAVideo,
    ProjectionMemory,
    choices_for,
    next_projection,
    previous_projection,
)
from .video_scenes import scene_starts_ms
from .wraps import Wrap, immersive_wrap

logger = logging.getLogger(__name__)

SCENE_JUST_BEGUN_MS = 3_000
SCENE_JUMP_LANDS_WITHIN_MS = 500

TILT_STEP_DEG = 5.0

DIAL_STILL_S = 0.6


def _is_filed_as_a_vr_video_of_another_projection(video: Path, projection: str) -> bool:
    filed = library_layout.place_filed_at(video)
    return filed is not None and filed.presentation == library_layout.VR and filed.geometry != projection


class HostRequest:
    def __init__(self) -> None:
        self._asked = False

    def ask(self) -> None:
        self._asked = True

    def take(self) -> bool:
        if not self._asked:
            return False
        self._asked = False
        return True


class HeadsetVerbs:
    def __init__(
        self,
        playback,
        *,
        metadata_root: Path | None,
        vr_dirs: Sequence[Path],
        tilt_deg: float = 0.0,
    ) -> None:
        self._playback = playback
        self._vr_dirs = tuple(vr_dirs)
        self._remembered = ProjectionMemory(metadata_root, self._vr_dirs)
        self._look = None
        self._projections: dict[str, str] = {}
        self._projections_he_chose: dict[Path, str] = {}
        self._choices: dict[Path, tuple[Projection, ...]] = {}
        self._fovs: dict[str, float] = {}
        self._heights: dict[str, float] = {}
        self._dial_seen: tuple[float | None, float | None] = (None, None)
        self._dial_changed_at: float | None = None
        self._scene_starts: tuple[float, ...] = ()
        self._tilt_deg = clamp_tilt(tilt_deg)
        self.recenter = HostRequest()
        self.layout_reset = HostRequest()
        self._video: Path = playback.current_video
        self._loads_seen = playback.loads
        self._arrive()

    @property
    def projection(self) -> str:
        return self.projection_of(str(self._video))

    def projection_of(self, video: str | None) -> str:
        return self._projections.get(video, "")

    @property
    def fov(self) -> float | None:
        return self.fov_of(str(self._video))

    def fov_of(self, video: str | None) -> float | None:
        return self._fovs.get(video)

    def height_of(self, video: str | None) -> float | None:
        return self._heights.get(video)

    def wrap_of(self, video: str | None) -> Wrap | None:
        return immersive_wrap(self.projection_of(video), fov_deg=self.fov_of(video),
                              height=self.height_of(video))

    @property
    def wrap(self) -> Wrap | None:
        return self.wrap_of(str(self._video))

    @property
    def tilt_deg(self) -> float:
        return self._tilt_deg

    def apply(self, command: str) -> bool:
        return look_up(command, VERBS, self)

    def tick(self, now: float) -> None:
        if self._playback.loads != self._loads_seen:
            self._loads_seen = self._playback.loads
            self._remember_the_dial_before_leaving()
            self._video = self._playback.current_video
            self._arrive()
        self._remember_the_dial_once_still(now)

    def close(self) -> None:
        if self._look is not None:
            self._look.stop_looking()

    def _arrive(self) -> None:
        video = str(self._video)
        kept = self._remembered.kept_for(video)
        self._projections[video] = kept.resolve()
        self._restore_fov_and_height(video, kept)
        self._look_at_the_frame(self._video, kept)
        self._scene_starts = scene_starts_ms(kept.record)

    def _restore_fov_and_height(self, video: str, kept: KeptForAVideo) -> None:
        self._fovs.pop(video, None)
        self._heights.pop(video, None)
        if (fov := kept.saved_fov) is not None:
            self._fovs[video] = fov
        if (height := kept.saved_height) is not None:
            self._heights[video] = height
        self._dial_seen, self._dial_changed_at = self._dial(), None

    def _dial(self) -> tuple[float | None, float | None]:
        video = str(self._video)
        return self._fovs.get(video), self._heights.get(video)

    def _remember_the_dial_once_still(self, now: float) -> None:
        dial = self._dial()
        if dial != self._dial_seen:
            self._dial_seen, self._dial_changed_at = dial, now
        elif self._dial_changed_at is not None and now - self._dial_changed_at >= DIAL_STILL_S:
            self._dial_changed_at = None
            self._remember_fov_and_height()

    def _remember_the_dial_before_leaving(self) -> None:
        if self._dial_changed_at is not None or self._dial() != self._dial_seen:
            self._dial_seen, self._dial_changed_at = self._dial(), None
            self._remember_fov_and_height()

    def look_with(self, look) -> None:
        self._look = look
        self._look_at_the_frame(self._video)

    def _look_at_the_frame(self, video: Path, kept: KeptForAVideo | None = None) -> None:
        if self._look is None:
            return
        if (kept or self._remembered.kept_for(str(video))).wants_a_look():
            self._look.look_at(video, self._shape_found)
        else:
            self._look.stop_looking()

    def _shape_found(self, video: Path, shape: str) -> None:
        self._remembered.note_shape(str(video), shape)
        self._projections[str(video)] = self._remembered.resolve(str(video))
        logger.info(
            "Projection: %s (%s, off its frame)", self._projections[str(video)], video.name)

    def next_scene(self) -> None:
        position = self._playback.position_ms
        later = [start for start in self._scene_starts
                 if start > position + SCENE_JUMP_LANDS_WITHIN_MS]
        self._seek_to_scene(later[0] if later else None, "No next scene")

    def previous_scene(self) -> None:
        position = self._playback.position_ms
        earlier = [start for start in self._scene_starts
                   if start < position - SCENE_JUST_BEGUN_MS]
        self._seek_to_scene(earlier[-1] if earlier else None, "No previous scene")

    def _seek_to_scene(self, start: float | None, none_there: str) -> None:
        if start is not None:
            self._playback.seek_to(start)
        elif self._scene_starts:
            flash_message(logger, none_there, source=SOURCE_MAIN)
        else:
            flash_message(logger, "No scenes are marked in this video yet", source=SOURCE_MAIN)

    @property
    def choices(self) -> tuple[Projection, ...]:
        return self._choices_of(self._video)

    def _choices_of(self, video: Path) -> tuple[Projection, ...]:
        if (choices := self._choices.get(video)) is None:
            choices = self._choices[video] = choices_for(video, self._vr_dirs)
        return choices

    def cycle_projection(self, video: Path | None = None) -> None:
        self._step_projection(next_projection, video)

    def cycle_projection_back(self, video: Path | None = None) -> None:
        self._step_projection(previous_projection, video)

    def _step_projection(self, step, video: Path | None) -> None:
        video = video or self._video
        if choices := self._choices_of(video):
            self.watch_in(step(self.projection_of(str(video)), choices), video=video)

    def watch_in(self, projection: str, *, video: Path | None = None) -> None:
        video = video or self._video
        self._projections[str(video)] = projection
        self._projections_he_chose[Path(video)] = projection
        self._remembered.save(str(video), projection)
        logger.info("Projection: %s (%s)", projection, video.name)

    def file_what_was_watched_by_its_projection(self) -> None:
        for video, projection in self._projections_he_chose.items():
            if _is_filed_as_a_vr_video_of_another_projection(video, projection):
                try:
                    library_moves.filed_again_with_every_version(video, geometry=projection)
                except OSError:
                    logger.warning("Could not file %s under %s", video, projection, exc_info=True)

    def set_fov(self, degrees: float) -> None:
        self._fovs[str(self._video)] = degrees

    def set_height(self, height: float) -> None:
        self._heights[str(self._video)] = height

    def _remember_fov_and_height(self) -> None:
        video = str(self._video)
        fov, height = self._fovs.get(video), self._heights.get(video)
        if fov is not None:
            self._remembered.save_fov(video, round(fov, 1))
        if height is not None:
            self._remembered.save_height(video, round(height, 2))
        logger.info(
            "Projection: %s (%s) field of view %s, height %s", self.projection,
            self._video.name, "as mastered" if fov is None else f"{fov:.0f} degrees",
            "as mastered" if height is None else f"{height:.2f}")

    def nudge_tilt(self, degrees: float) -> None:
        self._tilt_deg = clamp_tilt(self._tilt_deg + degrees)

    def reset_tilt(self) -> None:
        self._tilt_deg = 0.0

    def reset_layout(self) -> None:
        self.reset_tilt()
        self.layout_reset.ask()


Act = Callable[[HeadsetVerbs, str], bool]


def _moves(move: Callable[[HeadsetVerbs], object]) -> Act:
    def act(verbs: HeadsetVerbs, _value: str) -> bool:
        move(verbs)
        return True
    return act


def _moves_the_video_it_names(move: Callable[[HeadsetVerbs, Path | None], object]) -> Act:
    def act(verbs: HeadsetVerbs, value: str) -> bool:
        move(verbs, Path(value.strip()) if value.strip() else None)
        return True
    return act


CONTROLS: tuple[Control, ...] = (
    Control(
        name="projection",
        verbs=(Verb(CYCLE_PROJECTION, _moves_the_video_it_names(HeadsetVerbs.cycle_projection),
                    may_name_its_item=True),
               Verb(CYCLE_PROJECTION_BACK,
                    _moves_the_video_it_names(HeadsetVerbs.cycle_projection_back),
                    may_name_its_item=True)),
    ),
    Control(name="heading", verbs=(Verb(RECENTER, _moves(lambda verbs: verbs.recenter.ask())),)),
    Control(name="layout", verbs=(Verb(LAYOUT_RESET, _moves(HeadsetVerbs.reset_layout)),)),
    Control(
        name="scene",
        verbs=(Verb(NEXT_SCENE, _moves(HeadsetVerbs.next_scene)),
               Verb(PREV_SCENE, _moves(HeadsetVerbs.previous_scene))),
    ),
    Control(
        name="tilt",
        verbs=(Verb(TILT_UP, _moves(lambda verbs: verbs.nudge_tilt(TILT_STEP_DEG))),
               Verb(TILT_DOWN, _moves(lambda verbs: verbs.nudge_tilt(-TILT_STEP_DEG))),
               Verb(TILT_RESET, _moves(HeadsetVerbs.reset_tilt))),
    ),
)


VERBS = bind(CONTROLS)
