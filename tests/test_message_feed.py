from __future__ import annotations

import subprocess
import sys

from fun_time.event_log import MESSAGE, EventRecord, event_line, start_event_log
from fun_time.message_feed import MessageFeed


def test_the_feeds_rules_run_without_qt():
    probe = ("import sys, fun_time.message_feed; "
             "print(sorted(m for m in sys.modules if m.startswith('PySide6')))")

    result = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True,
                            check=True)

    assert result.stdout.strip() == "[]"


def test_the_end_of_a_message_that_stayed_up_is_no_line_of_the_log(tmp_path):
    start_event_log(tmp_path).write_text(
        "\n".join(event_line(EventRecord(ts, MESSAGE, "portrait", message, stays=True))
                  for ts, message in ((1.0, "working out no hat"), (2.0, ""))) + "\n",
        encoding="utf-8")
    listed = []
    feed = MessageFeed(tmp_path, None, make_overlay=lambda: None, held=False,
                       list_what_was_heard=lambda _records: None, list_records=listed.extend)

    feed.poll()

    assert [record.message for record in listed] == ["working out no hat"]
