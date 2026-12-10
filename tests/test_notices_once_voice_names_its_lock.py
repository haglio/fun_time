from __future__ import annotations

import logging
import threading

from app_support.threading_utils import wait_until
from funestra.messages import MessageWriter
from funestra.modes import MessageLevel

from fun_time.fun_time_funestras import FunTimeFunestra
from tests.test_windows_bridge_dispatch_loop import make_runner


def _origenerators_line_was_logged(records) -> bool:
    return any(record.getMessage() == "Request: or say submit" for record in records)


def test_a_line_origenerator_says_reaches_the_event_log_once_voice_has_named_its_lock(
        tmp_path, caplog):
    runner = make_runner(tmp_path)
    runner.answering.hear_as_a_lock(frozenset({"lock it"}))
    notice = runner.answering.config.satellite(FunTimeFunestra.PORTRAIT).origenerator_notice_file
    loop = threading.Thread(target=runner.run, daemon=True)
    caplog.set_level(logging.DEBUG)
    loop.start()
    try:
        wait_until(lambda: runner.answering.config.news is not None)
        MessageWriter(notice).say("Request: or say submit", level=MessageLevel.NORMAL, mark="mic")
        wait_until(lambda: _origenerators_line_was_logged(caplog.records))
    finally:
        runner.stop()
        loop.join()
