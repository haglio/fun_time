from __future__ import annotations

import logging
from pathlib import Path
from unittest.mock import patch

import pytest
from shared_ui.testing import alert_shown

from fun_time import orchestrator as desktop_orchestrator
from fun_time import single_instance
from fun_time.config import load_config
from fun_time_vr import orchestrator as vr_orchestrator
from tests.monitors import LANDSCAPE_MONITOR, only_these_monitors


@pytest.mark.parametrize(("starts", "marker_name"), [
    (desktop_orchestrator, desktop_orchestrator.STARTUP_MARKER_NAME),
    (vr_orchestrator, vr_orchestrator.VR_STARTUP_MARKER_NAME),
], ids=["desktop", "headset"])
def test_a_start_that_skipped_the_launchers_step_still_stays_closed_over_a_missing_monitor(
        cfg_path: Path, monkeypatch, starts, marker_name):
    only_these_monitors(monkeypatch, LANDSCAPE_MONITOR)
    marker = desktop_orchestrator.startup_marker_path(load_config(cfg_path), marker_name)
    launcher_was_told = []

    with patch.object(starts, "set_up_logging", return_value=logging.getLogger(__name__)), \
         patch.object(starts, "off_the_screen_for_this_start") as origenerator_told, \
         patch.object(single_instance, "claim_the_session", return_value=None) as claimed, \
         patch.object(single_instance, "end_the_other_copy_if_asked", return_value=None), \
         alert_shown(side_effect=lambda *_a, **_k: launcher_was_told.append(marker.is_file())) as shown:
        answer = starts.main(["--config", str(cfg_path)])

    assert (answer, launcher_was_told) == (1, [True])
    assert shown.call_args.args[1] == "The portrait monitor is missing. Fun Time needs both monitors to open."
    claimed.assert_not_called()
    origenerator_told.assert_not_called()
