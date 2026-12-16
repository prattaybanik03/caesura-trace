"""The system clock, behind ClockPort."""

from __future__ import annotations

import time
from datetime import UTC, datetime


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)

    def monotonic_ns(self) -> int:
        # perf_counter is monotonic and has sub-microsecond resolution on every
        # supported platform; time.monotonic ticks every 15.6 ms on some.
        return time.perf_counter_ns()
