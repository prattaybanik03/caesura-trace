"""The ports: what the core needs from the outside world, as interfaces.

Adapters in ``caesura_trace.adapters`` implement them; the command line wires
them in. The core depends on these protocols only.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from caesura_trace.core.models import Finding, ReceiptEntry


class ClockPort(Protocol):
    def now(self) -> datetime:
        """The current time, timezone-aware, in UTC."""
        ...

    def monotonic_ns(self) -> int:
        """A clock that never goes back, for timing benchmark runs only."""
        ...


class AuditSinkPort(Protocol):
    def last(self) -> ReceiptEntry | None:
        """The last entry written, or None when there is none."""
        ...

    def append(self, entry: ReceiptEntry) -> None:
        """Write one entry after the last."""
        ...


class NerPort(Protocol):
    def find(self, text: str) -> Sequence[Finding]:
        """Findings from a named-entity recogniser."""
        ...
