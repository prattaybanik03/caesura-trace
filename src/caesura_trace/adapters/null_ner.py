"""A named-entity recogniser that finds nothing, behind NerPort."""

from __future__ import annotations

from collections.abc import Sequence

from caesura_trace.core.models import Finding


class NullNer:
    def find(self, text: str) -> Sequence[Finding]:
        return ()
