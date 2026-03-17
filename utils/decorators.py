from __future__ import annotations

import inspect
from collections.abc import Callable
from functools import wraps
from time import perf_counter
from typing import Any, TypeVar, cast

from utils.logger import get_logger

F = TypeVar("F", bound=Callable[..., Any])


def log_step(func: F) -> F:
    """Log when a pipeline step starts and completes."""
    logger = get_logger(func.__module__)
    step_name = func.__name__

    if inspect.iscoroutinefunction(func):

        @wraps(func)
        async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
            logger.info("Starting step: %s", step_name)
            result = await func(*args, **kwargs)
            logger.info("Completed step: %s", step_name)
            return result

        return cast(F, async_wrapper)

    @wraps(func)
    def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
        logger.info("Starting step: %s", step_name)
        result = func(*args, **kwargs)
        logger.info("Completed step: %s", step_name)
        return result

    return cast(F, sync_wrapper)


def time_execution(func: F) -> F:
    """Log execution time for any function."""
    logger = get_logger(func.__module__)

    if inspect.iscoroutinefunction(func):

        @wraps(func)
        async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
            start = perf_counter()
            try:
                return await func(*args, **kwargs)
            finally:
                elapsed = perf_counter() - start
                logger.info("Execution time: %.2fs", elapsed)

        return cast(F, async_wrapper)

    @wraps(func)
    def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
        start = perf_counter()
        try:
            return func(*args, **kwargs)
        finally:
            elapsed = perf_counter() - start
            logger.info("Execution time: %.2fs", elapsed)

    return cast(F, sync_wrapper)


# Backward-compatible alias for earlier placeholder code.
timed = time_execution
