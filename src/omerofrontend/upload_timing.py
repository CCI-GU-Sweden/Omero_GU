"""Lightweight per-attempt timings for diagnosing upload performance."""

from contextlib import contextmanager
from contextvars import ContextVar
from time import perf_counter

from common import logger

_attempt_id = ContextVar("upload_attempt_id", default="untracked")


@contextmanager
def upload_attempt(attempt_id):
    token = _attempt_id.set(attempt_id)
    try:
        yield
    finally:
        _attempt_id.reset(token)


@contextmanager
def stage(name):
    start = perf_counter()
    outcome = "ok"
    try:
        yield
    except BaseException:
        outcome = "error"
        raise
    finally:
        logger.info(f"upload_timing attempt={_attempt_id.get()} stage={name} outcome={outcome} duration_s={perf_counter() - start:.6f}")


def elapsed(name, start):
    logger.info(f"upload_timing attempt={_attempt_id.get()} stage={name} outcome=ok duration_s={perf_counter() - start:.6f}")
