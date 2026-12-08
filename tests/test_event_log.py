from __future__ import annotations

import json
import logging
import threading
from pathlib import Path

import pytest
from shared_ui.message_shape import HEARD_MARK, answering_his_command, answering_what_he_said

from fun_time.event_log import (
    FAVORITE,
    LEVEL_NAMES,
    MESSAGE,
    SOURCES,
    EventLogHandler,
    QueuedEventLog,
    event_log_path,
    flash_message,
    is_announcement,
    list_message,
    read_events,
    start_event_log,
)


@pytest.fixture
def log_path(tmp_path: Path) -> Path:
    return tmp_path / "event_log.jsonl"


def _logger(log_path: Path, name: str) -> logging.Logger:
    logger = logging.getLogger(name)
    logger.handlers.clear()
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    logger.addHandler(EventLogHandler(log_path))
    return logger


class TestNoticeLevel:
    def test_message_sits_between_info_and_warning(self):
        assert logging.INFO < MESSAGE < logging.WARNING

    def test_message_level_has_a_name(self):
        assert logging.getLevelName(MESSAGE) == "NOTICE"

    def test_level_names_are_ordered_least_to_most_severe(self):
        assert LEVEL_NAMES == ("DEBUG", "INFO", "NOTICE", "WARNING", "ERROR")


class TestEventLogHandler:
    def test_emit_appends_one_json_line_per_record(self, log_path: Path):
        logger = _logger(log_path, "test.event_log.emit")

        logger.warning("disk is %s", "full")

        lines = log_path.read_text(encoding="utf-8").splitlines()
        assert len(lines) == 1
        payload = json.loads(lines[0])
        assert payload["msg"] == "disk is full"
        assert payload["level"] == logging.WARNING

    def test_emit_defaults_the_source_to_system(self, log_path: Path):
        logger = _logger(log_path, "test.event_log.default_source")

        logger.info("no source given")

        payload = json.loads(log_path.read_text(encoding="utf-8").splitlines()[0])
        assert payload["source"] == "system"

    def test_emit_carries_an_explicit_source(self, log_path: Path):
        logger = _logger(log_path, "test.event_log.explicit_source")

        logger.info("locked", extra={"source": "landscape"})

        payload = json.loads(log_path.read_text(encoding="utf-8").splitlines()[0])
        assert payload["source"] == "landscape"

    def test_emit_never_raises_when_the_file_cannot_be_written(self, tmp_path: Path):
        logger = _logger(tmp_path / "missing_dir" / "deep" / "e.jsonl", "test.event_log.unwritable")
        logger.handlers[0].path = tmp_path

        logger.info("swallowed")


class TestNotice:
    def test_message_logs_at_notice_level_with_its_source(self, log_path: Path):
        logger = _logger(log_path, "test.event_log.flash_message")

        flash_message(logger, "Clip saved", source="main")

        payload = json.loads(log_path.read_text(encoding="utf-8").splitlines()[0])
        assert payload["level"] == MESSAGE
        assert payload["source"] == "main"
        assert payload["msg"] == "Clip saved"

    def test_a_message_flashed_by_other_means_is_listed_but_not_announced(self, log_path: Path):
        logger = _logger(log_path, "test.event_log.flashed_elsewhere")

        list_message(logger, "unrecognized voice command (3 words)", source="main",
                     level=logging.WARNING)

        [record], _offset = read_events(log_path)
        assert record.message == "unrecognized voice command (3 words)"
        assert not is_announcement(record)

    def test_a_line_about_something_said_carries_when_it_was_said(self, log_path: Path):
        logger = _logger(log_path, "test.event_log.said")

        list_message(logger, "unrecognized voice command (3 words)", source="main",
                     level=logging.WARNING, spoken_at=12.5)

        [record], _offset = read_events(log_path)
        assert record.spoken_at == 12.5

    def test_a_message_given_a_drawing_carries_it(self, log_path: Path):
        logger = _logger(log_path, "test.event_log.marked")

        flash_message(logger, "couldn't delete that one", source="portrait", mark="trash")

        [record], _offset = read_events(log_path)
        assert record.mark == "trash"

    def test_a_message_said_while_answering_what_he_said_starts_with_the_microphone(
            self, log_path: Path):
        logger = _logger(log_path, "test.event_log.answering")

        with answering_what_he_said():
            flash_message(logger, "next", source="portrait")
        flash_message(logger, "Clip saved", source="main")

        answered, pressed = read_events(log_path)[0]
        assert (answered.mark, pressed.mark) == (HEARD_MARK, "")

    def test_while_his_command_is_answered_only_his_words_and_what_went_wrong_are_shown(
            self, log_path: Path):
        logger = _logger(log_path, "test.event_log.his_command")

        with answering_his_command():
            logger.info("Dispatching command: robot_hand_unpark")
            flash_message(logger, "OSR2 on", source="main")
            flash_message(logger, "Favorited", source="main", level=FAVORITE)
            flash_message(logger, "the OSR2 is not connected", source="main",
                          level=logging.WARNING)
            flash_message(logger, "unpark", source="main", his_words=True)

        assert [record.message for record in read_events(log_path)[0]] == [
            "Dispatching command: robot_hand_unpark", "the OSR2 is not connected", "unpark"]

    def test_a_message_that_stays_up_carries_that_it_stays(self, log_path: Path):
        logger = _logger(log_path, "test.event_log.staying")

        flash_message(logger, "working out no hat", source="portrait", stays=True)
        flash_message(logger, "Clip saved", source="main")

        staying, flashed = read_events(log_path)[0]
        assert (staying.stays, flashed.stays) == (True, False)

    def test_a_message_with_no_drawing_writes_no_mark_at_all(self, log_path: Path):
        logger = _logger(log_path, "test.event_log.unmarked")

        flash_message(logger, "Clip saved", source="main")

        assert "mark" not in json.loads(log_path.read_text(encoding="utf-8"))


class TestReadEvents:
    def test_reads_records_and_reports_the_new_offset(self, log_path: Path):
        logger = _logger(log_path, "test.event_log.read")
        flash_message(logger, "Clip saved", source="main")

        records, offset = read_events(log_path)

        assert [r.message for r in records] == ["Clip saved"]
        assert records[0].source == "main"
        assert records[0].level == MESSAGE
        assert offset == log_path.stat().st_size

    def test_a_second_read_from_the_offset_returns_only_new_records(self, log_path: Path):
        logger = _logger(log_path, "test.event_log.tail")
        flash_message(logger, "first", source="main")
        _first, offset = read_events(log_path)

        flash_message(logger, "second", source="portrait")
        records, _offset = read_events(log_path, offset)

        assert [r.message for r in records] == ["second"]

    def test_a_missing_file_reads_as_empty(self, tmp_path: Path):
        assert read_events(tmp_path / "absent.jsonl") == ([], 0)

    def test_a_truncated_file_is_re_read_from_the_start(self, log_path: Path):
        stamped_by_hand_to_a_known_length = (
            '{"ts": 1.0, "level": 25, "source": "main", "msg": "a long line from the old session"}\n')
        stamped_by_hand_to_a_shorter_one = (
            '{"ts": 2.0, "level": 25, "source": "main", "msg": "new"}\n')
        log_path.write_text(stamped_by_hand_to_a_known_length, encoding="utf-8")
        _records, stale_offset = read_events(log_path)

        log_path.write_text(stamped_by_hand_to_a_shorter_one, encoding="utf-8")
        assert log_path.stat().st_size < stale_offset, (
            "read_events knows a new session's file only by its being shorter")

        records, _offset = read_events(log_path, stale_offset)
        assert [r.message for r in records] == ["new"]

    def test_a_half_written_trailing_line_is_left_for_the_next_read(self, log_path: Path):
        log_path.write_text('{"ts": 1.0, "level": 20, "source": "dash", "msg": "whole"}\n{"ts": 2.0, "lev',
                            encoding="utf-8")

        records, offset = read_events(log_path)

        assert [r.message for r in records] == ["whole"]
        assert offset < log_path.stat().st_size

    def test_a_corrupt_line_is_skipped_rather_than_killing_the_read(self, log_path: Path):
        log_path.write_text(
            'not json at all\n{"ts": 2.0, "level": 20, "source": "dash", "msg": "kept"}\n',
            encoding="utf-8",
        )

        records, _offset = read_events(log_path)

        assert [r.message for r in records] == ["kept"]


class TestStartEventLog:
    def test_start_truncates_the_previous_session_and_returns_the_path(self, tmp_path: Path):
        path = event_log_path(tmp_path)
        path.write_text('{"ts": 1.0, "level": 20, "source": "dash", "msg": "last session"}\n', encoding="utf-8")

        returned = start_event_log(tmp_path)

        assert returned == path
        assert path.read_text(encoding="utf-8") == ""

    def test_start_creates_the_state_dir_when_absent(self, tmp_path: Path):
        state_dir = tmp_path / "state"

        path = start_event_log(state_dir)

        assert path.exists()


class TestSources:
    def test_the_four_windows_plus_a_catch_all(self):
        assert SOURCES == ("main", "portrait", "landscape", "dash", "system")


class _ThreadSpy(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.threads: list[int] = []
        self.marks: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.threads.append(threading.get_ident())
        self.marks.append(getattr(record, "mark", ""))


class TestQueuedEventLog:
    def test_the_thread_that_logs_never_touches_the_file(self):
        spy = _ThreadSpy()
        queued = QueuedEventLog(writer=spy)
        logger = logging.getLogger("test.event_log.queued")
        logger.handlers.clear()
        logger.propagate = False
        logger.setLevel(logging.DEBUG)
        logger.addHandler(queued)
        try:
            for word in ("one", "two", "three"):
                logger.info(word)
            queued.flush()
        finally:
            queued.close()

        assert len(spy.threads) == 3
        assert threading.get_ident() not in spy.threads

    def test_a_line_said_while_answering_keeps_the_microphone_on_its_way_to_the_file(
            self, log_path: Path):
        queued = QueuedEventLog(writer=EventLogHandler(log_path))
        logger = logging.getLogger("test.event_log.queued_mark")
        logger.handlers.clear()
        logger.propagate = False
        logger.setLevel(logging.DEBUG)
        logger.addHandler(queued)
        try:
            with answering_what_he_said():
                flash_message(logger, "next", source="portrait")
            flash_message(logger, "Clip saved", source="main")
            queued.flush()
        finally:
            queued.close()

        answered, pressed = read_events(log_path)[0]
        assert (answered.message, answered.mark, pressed.mark) == ("next", HEARD_MARK, "")



    def test_an_answer_to_his_command_is_left_out_on_the_logging_thread(self, log_path: Path):
        queued = QueuedEventLog(writer=EventLogHandler(log_path))
        logger = logging.getLogger("test.event_log.queued_his_command")
        logger.handlers.clear()
        logger.propagate = False
        logger.setLevel(logging.DEBUG)
        logger.addHandler(queued)
        try:
            with answering_his_command():
                flash_message(logger, "OSR2 on", source="main")
                flash_message(logger, "unpark", source="main", his_words=True)
            queued.flush()
        finally:
            queued.close()

        assert [record.message for record in read_events(log_path)[0]] == ["unpark"]


class TestTheWakeAfterAnAnnouncement:
    def test_only_a_line_that_flashes_wakes_the_dashboard(self, log_path: Path):
        woken: list[str] = []
        logger = logging.getLogger("test.event_log.wakes")
        logger.handlers.clear()
        logger.propagate = False
        logger.setLevel(logging.DEBUG)
        logger.addHandler(EventLogHandler(log_path, after_an_announcement=lambda: woken.append("woken")))

        logger.info("chatter")
        list_message(logger, "listed only", source="main")
        flash_message(logger, "Clip saved", source="main")

        assert woken == ["woken"]
