from __future__ import annotations

import logging
from pathlib import Path
from unittest.mock import patch

from fun_time.bridge_records import BridgeConfig
from fun_time.genaumacher_save import save_and_say, save_clip_session
from tests.bridge_configs import made_up_bridge_config


def _make_config(tmp_path: Path) -> BridgeConfig:
    state_dir = tmp_path / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    return made_up_bridge_config(
        state_dir,
        main_sources=str(tmp_path / "primary"),
    )


def _saved_from(tmp_path: Path, status: str) -> tuple:
    config = _make_config(tmp_path)
    config.main_funestra.status_file.write_text(status, encoding="utf-8")
    with patch("fun_time.genaumacher_save.save_a_stroke", return_value="Genaumacher: test") as save:
        message = save_clip_session(config)
    return message, save.call_args.args


def test_the_save_takes_the_main_funestras_video_and_position(tmp_path: Path):
    message, asked = _saved_from(
        tmp_path, "video=C:\\videos\\test.mp4\nposition_ms=42500\nsnippet_state=normal\npaused=0\n")

    assert asked == ("C:\\videos\\test.mp4", 42500, None)
    assert message == "Genaumacher: test"


def test_a_save_while_a_snippet_repeats_takes_that_snippet(tmp_path: Path):
    _message, asked = _saved_from(
        tmp_path, "video=C:\\videos\\test.mp4\nposition_ms=42500\nsnippet_state=repeating\n"
                  "snippet_in_ms=41000\nsnippet_out_ms=44500\npaused=0\n")

    assert asked[2] == (41000, 44500)


def test_a_failed_save_flashes_no_empty_box(tmp_path: Path, caplog):
    with patch("fun_time.genaumacher_save.save_clip_session", return_value=""), \
         caplog.at_level(logging.DEBUG, logger="fun_time.genaumacher_save"):
        save_and_say(_make_config(tmp_path))

    assert [record.message for record in caplog.records] == []
