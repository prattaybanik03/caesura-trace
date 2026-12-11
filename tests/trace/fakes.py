"""Fakes for the ports, for tests: a clock that moves by a fixed step, and an
audit sink that keeps entries in a list."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from caesura_trace.core.models import ReceiptEntry


class FixedClock:
    """Starts at ``start``; each ``now()`` and ``monotonic_ns()`` moves on by step."""

    def __init__(self, start: datetime, step: timedelta) -> None:
        if start.utcoffset() != timedelta(0):
            raise ValueError("start must be timezone-aware, in UTC")
        if step < timedelta(0):
            raise ValueError("step must not be negative")
        self._next = start.astimezone(UTC)
        self._step = step
        self._step_ns = step // timedelta(microseconds=1) * 1000
        self._next_ns = 0

    def now(self) -> datetime:
        current = self._next
        self._next = current + self._step
        return current

    def monotonic_ns(self) -> int:
        current = self._next_ns
        self._next_ns = current + self._step_ns
        return current


class MemoryAuditSink:
    """Keeps every entry appended, in order, in ``entries``."""

    def __init__(self) -> None:
        self.entries: list[ReceiptEntry] = []

    def last(self) -> ReceiptEntry | None:
        return self.entries[-1] if self.entries else None

    def append(self, entry: ReceiptEntry) -> None:
        self.entries.append(entry)
