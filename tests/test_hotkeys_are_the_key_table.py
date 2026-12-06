from __future__ import annotations

import re

from funestra.keys import FUN_TIME_HOTKEYS

from tests.ahk_script import script_text

_HOTKEY = re.compile(r"^(?P<key>[^\s;][^:]*)::\s*(?P<does>.*)$")
_QUEUED = re.compile(r'QueueCommand\("(?P<command>[^"]+)"\)')
_CALLED = re.compile(r"^(?P<function>[A-Za-z]+)\(\)")


def _snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def _what_each_hotkey_does() -> dict[str, str]:
    lines = script_text().splitlines()
    does = {}
    for at, line in enumerate(lines):
        hotkey = _HOTKEY.match(line)
        if hotkey is None:
            continue
        body = hotkey["does"] if hotkey["does"] != "{" else "\n".join(lines[at + 1:at + 8])
        queued, called = _QUEUED.search(body), _CALLED.match(body)
        command = queued["command"] if queued else _snake(called["function"]) if called else body
        does[hotkey["key"].removeprefix("$")] = command
    return does


def test_every_hotkey_does_what_the_key_table_both_apps_read_says():
    assert _what_each_hotkey_does() == FUN_TIME_HOTKEYS
