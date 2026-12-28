from __future__ import annotations

import argparse
import sys
from collections.abc import Callable

from app_support.logging_utils import configure_logging
from app_support.one_copy import ANOTHER_COPY_RUNS as STAYS_CLOSED

from fun_time.config import DEFAULT_CONFIG_PATH, load_config
from fun_time.monitor_needed import refused_over_a_missing_monitor
from fun_time.single_instance import (
    ANOTHER_COPY_IS_RUNNING,
    claim_the_session_or_end_the_other,
    let_the_session_go,
    the_one_sessions_mutex,
)


def main(argv: list[str] | None = None, *,
         claim_or_ask: Callable[..., int | None] = claim_the_session_or_end_the_other,
         let_go: Callable[[int | None], None] = let_the_session_go) -> int:
    parser = argparse.ArgumentParser(prog="python -m fun_time.may_it_open")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH))
    config = load_config(parser.parse_args(argv).config)
    logger = configure_logging("fun_time.may_it_open", config.log_file("orchestrator"))
    if refused_over_a_missing_monitor(log=logger.info):
        return STAYS_CLOSED
    claimed = claim_or_ask(the_one_sessions_mutex(config), ANOTHER_COPY_IS_RUNNING,
                           log=logger.info, before_asking=lambda: None)
    if claimed is None:
        return STAYS_CLOSED
    let_go(claimed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
