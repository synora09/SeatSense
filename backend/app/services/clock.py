"""Injectable UTC clock dependency for deterministic time handling and testing."""

from collections.abc import Callable
from datetime import datetime

from app.models import utc_now

ClockFn = Callable[[], datetime]


def get_clock() -> ClockFn:
    """Return the current UTC clock callable (overrideable in tests)."""
    return utc_now
