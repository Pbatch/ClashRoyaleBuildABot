import os
import sys
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING

from loguru import logger

from clashroyalebuildabot.config import Config
from clashroyalebuildabot.constants.paths import DEBUG_DIR

if TYPE_CHECKING:
    from loguru import Message

    from clashroyalebuildabot.bot.controller import BotController


def setup_logger(
    config: Config, sinks: Sequence[Callable[["Message"], None]] = ()
) -> None:
    """Log to the console and debug/bot.log, and to each of ``sinks``, such
    as the API's event stream."""
    log_level = config.bot.log_level
    logger.remove()
    logger.add(sys.stdout, level=log_level)
    logger.add(
        os.path.join(DEBUG_DIR, "bot.log"),
        rotation="500 MB",
        level=log_level,
    )
    for sink in sinks:
        logger.add(
            sink,
            format="{time} {level} {module}:{function}:{line} - {message}",
            level=log_level,
        )


def follow_log_level(
    controller: "BotController",
    sinks: Sequence[Callable[["Message"], None]] = (),
) -> None:
    """Set the logger up now, and again whenever the controller's log level
    changes."""
    setup_logger(controller.config, sinks)
    level = controller.config.bot.log_level

    def on_config(config: Config) -> None:
        nonlocal level
        if config.bot.log_level != level:
            level = config.bot.log_level
            setup_logger(config, sinks)

    controller.add_config_listener(on_config)
