"""A local JSON Lines audit sink for one writer at a time.

An I/O error can leave a complete or partial line on disk. Reopen and inspect
the receipt before deciding whether an append needs to be attempted again.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from pydantic import ValidationError

from caesura_trace.core.models import ReceiptEntry
from caesura_trace.core.receipt import GENESIS, entry_line, verify_lines


class JsonlAuditSink:
    """Append current-format entries to a verified local chain."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def last(self) -> ReceiptEntry | None:
        """Read and verify the file before using its last entry as a predecessor."""
        try:
            data = self._path.read_bytes()
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            raise OSError("receipt read failed") from None
        if not data:
            return None

        verified = verify_lines(data, known_kinds=())
        if not verified.ok:
            raise ValueError(f"invalid receipt: {verified.reason}")
        # A command can also be named "sig". Check the validated raw rows to
        # distinguish it from a signature before refusing the file for writing.
        if "format_version" in verified.unknown or (
            "sig" in verified.unknown
            and any(json.loads(line)["sig"] is not None for line in data.splitlines())
        ):
            raise ValueError("receipt format is verification-only")

        start = data.rfind(b"\n", 0, len(data) - 1) + 1
        try:
            return ReceiptEntry.model_validate_json(data[start:-1])
        except ValidationError:
            raise ValueError("invalid receipt tail") from None

    def append(self, entry: ReceiptEntry) -> None:
        """Append and sync one line after checking the entry and its predecessor."""
        try:
            line = entry_line(entry)
        except ValueError:
            raise ValueError("invalid receipt entry") from None
        previous = self.last()
        expected_seq = 0 if previous is None else previous.seq + 1
        expected_hash = GENESIS if previous is None else previous.entry_hash
        if entry.seq != expected_seq:
            raise ValueError("invalid receipt append: seq")
        if entry.prev_hash != expected_hash:
            raise ValueError("invalid receipt append: prev_hash")

        failure = "receipt write failed"
        try:
            # One unbuffered write avoids implicit retries from close's flush.
            with self._path.open("ab", buffering=0) as file:
                if file.write(line) != len(line):
                    raise OSError(failure)
                file.flush()
                failure = "receipt sync failed (append outcome uncertain)"
                os.fsync(file.fileno())
                failure = "receipt close failed (append outcome uncertain)"
        except OSError:
            raise OSError(failure) from None
