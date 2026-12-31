"""Sets the time zone of the computer a test runs on, and puts it back."""

import os
import time
from collections.abc import Generator
from contextlib import contextmanager


@contextmanager
def computer_on(zone: str) -> Generator[None]:
    """This computer on `zone` while the block runs. Afterwards the zone it had, also when the test fails: first
    the variable, then the clock that reads it, or a later test in the same worker runs on this one's zone."""
    before = os.environ.get('TZ')
    os.environ['TZ'] = zone
    time.tzset()
    try:
        yield
    finally:
        if before is None:
            del os.environ['TZ']
        else:
            os.environ['TZ'] = before
        time.tzset()
