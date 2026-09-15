"""Session clock: monotonic high-resolution elapsed time plus wall clock.

`time.perf_counter()` maps to QueryPerformanceCounter on Windows, which is
monotonic and sub-microsecond. All editing synchronisation is expressed in
elapsed session seconds ("t"); wall-clock UTC is recorded only for humans.
"""

import time
from datetime import datetime, timezone


def utc_iso(ts: float | None = None) -> str:
    """ISO-8601 UTC timestamp with millisecond precision and a Z suffix."""
    if ts is None:
        ts = time.time()
    dt = datetime.fromtimestamp(ts, tz=timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


class SessionClock:
    """Elapsed-seconds clock anchored at the moment START was pressed."""

    def __init__(self) -> None:
        self.perf0 = time.perf_counter()
        self.wall0 = time.time()

    def now(self) -> float:
        return time.perf_counter() - self.perf0

    def wall(self, t: float | None = None) -> float:
        """Approximate wall-clock time for an elapsed time t (debug only)."""
        if t is None:
            return time.time()
        return self.wall0 + t

    def utc(self, t: float | None = None) -> str:
        return utc_iso(self.wall(t))
