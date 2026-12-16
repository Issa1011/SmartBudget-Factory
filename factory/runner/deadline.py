"""One monotonic deadline shared by preparation, agent, tests and Git."""
from contextlib import contextmanager
from contextvars import ContextVar
from time import monotonic

TOTAL_SECONDS = 30 * 60
_current = ContextVar("task_deadline", default=None)


def remaining(cap=TOTAL_SECONDS):
    deadline = _current.get()
    seconds = cap if deadline is None else min(cap, deadline - monotonic())
    if seconds <= 0:
        raise TimeoutError("Total task timeout: 30 minutes exceeded.")
    return seconds


@contextmanager
def scope(deadline):
    token = _current.set(deadline)
    try:
        remaining()
        yield
    finally:
        _current.reset(token)
