from __future__ import annotations

from collections.abc import Callable

import pytest

Damage = Callable[[bytes], bytes]


def _zeroed(whole: bytes) -> bytes:
    return bytes(len(whole))


def _cut_short(whole: bytes) -> bytes:
    return whole[: len(whole) // 2]


def _not_utf_8(whole: bytes) -> bytes:
    return b"\xff\xfe" + whole


def _emptied(_whole: bytes) -> bytes:
    return b""


every_damage = pytest.mark.parametrize(
    "damage", [_zeroed, _cut_short, _not_utf_8, _emptied], ids=lambda damage: damage.__name__.strip("_"))
