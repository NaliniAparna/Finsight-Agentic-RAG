"""One place to configure logging.

Why: the old code used print(). Log lines carry a time, a level and the module name,
and the level can be changed in settings.toml.

Only the "finsight" logger is configured. Configuring the root logger (Stage 1) also switched
on INFO messages from other libraries (httpx, datasets) and printed some lines twice in Colab.
"""

import logging

_FORMAT = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"


def setup_logging(level: str = "INFO") -> None:
    """Configure the project's logger once. Calling it again only changes the level."""
    logger = logging.getLogger("finsight")
    if not any(getattr(h, "_finsight", False) for h in logger.handlers):
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter(_FORMAT, datefmt="%H:%M:%S"))
        handler._finsight = True
        logger.addHandler(handler)
    logger.setLevel(level.upper())
    logger.propagate = False   # do not pass our lines on to Colab's own handler (no duplicates)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
