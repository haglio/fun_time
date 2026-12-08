from __future__ import annotations

import argparse
import sys
from collections.abc import Callable

from app_support.one_copy import ANOTHER_COPY_RUNS
from app_support.win32 import is_mutex_held

from fun_time.config import DEFAULT_CONFIG_PATH, load_config
from fun_time.single_instance import the_one_sessions_mutex


def main(argv: list[str] | None = None, *, held: Callable[[str], bool] = is_mutex_held) -> int:
    parser = argparse.ArgumentParser(prog="python -m fun_time.another_copy")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH))
    config = load_config(parser.parse_args(argv).config)
    return ANOTHER_COPY_RUNS if held(the_one_sessions_mutex(config)) else 0


if __name__ == "__main__":
    sys.exit(main())
