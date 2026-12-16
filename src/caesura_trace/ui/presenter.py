"""Everything the desktop window does, without a window, so it runs headless.

Open the sample or a file, scan it and redact it. Values appear
only in the texts the view shows. Messages, logs and receipts hold none.
"""

from __future__ import annotations

import json
import sys
import uuid
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Literal

from pydantic import ValidationError

from caesura_trace.adapters.clock import SystemClock
from caesura_trace.adapters.demo import demo_text
from caesura_trace.adapters.files import (
    SafeError,
    check_local_paths,
    collision_message,
    new_tag,
    read_input_file,
)
from caesura_trace.adapters.null_ner import NullNer
from caesura_trace.core.errors import safe_errors
from caesura_trace.core.models import Finding, TokenMap
from caesura_trace.core.packs import policy_version
from caesura_trace.core.redact import TokenCollision, redact
from caesura_trace.core.scan import scan
from caesura_trace.packs import DEFAULT_PACKS

SAMPLE_SEED = 1


@dataclass(frozen=True)
class Segment:
    """A piece of the shown text: the user's text, a finding, or its kind."""

    text: str
    role: Literal["plain", "finding", "label"]
    kind: str | None = None


def describe(error: BaseException) -> str:
    """A message for any failure that cannot hold a value."""
    if isinstance(error, SafeError):
        return str(error)
    if isinstance(error, ValidationError):
        return "\n".join(safe_errors(error))
    return f"{type(error).__name__}: the action failed; nothing more is shown"


def _stderr(line: str) -> None:
    # A windowed Python can run with no stderr at all.
    if sys.stderr is not None:
        print(line, file=sys.stderr, flush=True)


class _Record:
    """Log one action by name, run ID, counts and error type only."""

    def __init__(self, log: Callable[[str], None], policy: str, action: str) -> None:
        self._log, self._clock = log, SystemClock()
        self.entry: dict[str, object] = {
            "run_id": uuid.uuid4().hex,
            "action": action,
            "counts": {},
            "policy_version": policy,
            "error": None,
        }

    def __enter__(self) -> dict[str, object]:
        self._start = self._clock.monotonic_ns()
        return self.entry

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        # Only the type's name is kept: the error itself may hold a value.
        self.entry["error"] = None if kind is None else kind.__name__
        elapsed = self._clock.monotonic_ns() - self._start
        self.entry["elapsed_ms"] = elapsed // 1_000_000
        with suppress(Exception):
            self._log(json.dumps(self.entry))


class Presenter:
    def __init__(
        self,
        *,
        log: Callable[[str], None] = _stderr,
        tag: Callable[[], str] = new_tag,
    ) -> None:
        self._log = log
        self._tag = tag
        self._policy = policy_version(DEFAULT_PACKS)
        self.source_text = ""
        self.source_label = "Nothing open"
        self.findings: tuple[Finding, ...] = ()
        self.can_redact = False
        self.result_kind: Literal["none", "redacted", "restored"] = "none"
        self.result_text = ""
        self._source_path: Path | None = None
        self._counts: dict[str, int] = {}
        self._token_map: TokenMap | None = None

    def _record(self, action: str) -> _Record:
        return _Record(self._log, self._policy, action)

    def _show(self, text: str, label: str, path: Path | None) -> str:
        result = scan(text, packs=DEFAULT_PACKS, ner=NullNer())
        self.source_text, self.source_label = text, label
        self.findings, self._counts = result.findings, dict(result.counts)
        self._source_path, self.can_redact = path, True
        self.result_kind, self.result_text, self._token_map = "none", "", None
        return self.summary()

    def load_sample(self, seed: int = SAMPLE_SEED) -> str:
        """Show the seeded synthetic sample, scanned. Writes nothing."""
        with self._record("sample") as entry:
            message = self._show(demo_text(seed), "Built-in sample (SYNTHETIC)", None)
            entry["counts"] = self._counts
        return message

    def open_file(self, path: Path) -> str:
        with self._record("open") as entry:
            check_local_paths(str(path))
            text = read_input_file(path, "scan input")
            message = self._show(text, path.name, path)
            entry["counts"] = self._counts
        return message

    def summary(self) -> str:
        if not self.findings:
            return "No identifiers found."
        noun = "finding" if len(self.findings) == 1 else "findings"
        kinds = ", ".join(f"{k} {n}" for k, n in sorted(self._counts.items()))
        return f"{len(self.findings)} {noun}: {kinds}"

    def segments(self) -> list[Segment]:
        """The shown text in order, each finding followed by its kind as text."""
        parts: list[Segment] = []
        cursor = 0
        text = self.source_text
        for item in self.findings:
            if item.start > cursor:
                parts.append(Segment(text[cursor : item.start], "plain"))
            parts.append(Segment(text[item.start : item.end], "finding", item.kind))
            parts.append(Segment(f"‹{item.kind}›", "label", item.kind))
            cursor = item.end
        if cursor < len(text):
            parts.append(Segment(text[cursor:], "plain"))
        return parts

    def redact(self) -> str:
        with self._record("redact") as entry:
            if not self.can_redact:
                raise SafeError("open a file or the sample to redact first")
            try:
                result = redact(self.source_text, self.findings, self._tag())
            except TokenCollision as error:
                raise SafeError(collision_message(error)) from None
            self.result_kind, self.result_text = "redacted", result.text
            self._token_map = result.token_map
            entry["counts"] = self._counts
        if not self.findings:
            return "No identifiers found; the output is the same as the input."
        return "Redacted. Review the result, then save it with its map."
