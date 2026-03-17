from __future__ import annotations

import logging
import sys


def get_logger(name: str = "proxy_mapping_pipeline") -> logging.Logger:
    """Return a simple console logger for the pipeline."""
    logger = logging.getLogger(name)

    if logger.handlers:
        return logger

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(message)s"))

    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    return logger
