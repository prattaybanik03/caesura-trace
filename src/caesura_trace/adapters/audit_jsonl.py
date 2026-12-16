"""A local JSON Lines audit sink for one writer at a time.

An I/O error can leave a complete or partial line on disk. Reopen and inspect
the receipt before deciding whether an append needs to be attempted again.
"""

from __future__ import annotations

import json
import os
from collections.abc import Collection, Iterator
from pathlib import Path
from typing import IO

from pydantic import ValidationError

from caesura_trace.core.models import ReceiptEntry, VerifyResult
from caesura_trace.core.receipt import (
    GENESIS,
    MAX_LINE_BYTES,
    entry_line,
    verify_stream,
)


def receipt_lines(stream: IO[bytes]) -> Iterator[bytes]:
    """Each line of stream, cut after MAX_LINE_BYTES and one more byte."""
    while line := stream.readline(MAX_LINE_BYTES + 1):
        yield line


def verify_receipt_file(
    path: Path, known_kinds: Collection[str]
) -> tuple[VerifyResult, bytes | None]:
    """Verify path a line at a time; return the result and the last line read."""
    last: bytes | None = None
    with path.open("rb") as stream:

        def lines() -> Iterator[bytes]:
            nonlocal last
            for line in receipt_lines(stream):
                last = line
                yield line

        result = verify_stream(lines(), known_kinds=known_kinds)
    return result, last


class JsonlAuditSink:
    """Append current-format entries to a verified local chain."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def last(self) -> ReceiptEntry | None:
        """Verify the file a line at a time, then use its last entry."""
        try:
            verified, tail = verify_receipt_file(self._path, ())
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            raise OSError("receipt read failed") from None
        if tail is None:
            return None

        if not verified.ok:
            raise ValueError(f"invalid receipt: {verified.reason}")
        # A command can also be named "sig". Check the validated raw rows to
        # distinguish it from a signature before refusing the file for writing.
        if "format_version" in verified.unknown or (
            "sig" in verified.unknown and self._signed()
        ):
            raise ValueError("receipt format is verification-only")

        try:
            return ReceiptEntry.model_validate_json(tail.removesuffix(b"\n"))
        except ValidationError:
            raise ValueError("invalid receipt tail") from None

    def _signed(self) -> bool:
        """Whether a verified line has a signature, read a line at a time."""
        try:
            with self._path.open("rb") as stream:
                return any(
                    json.loads(line)["sig"] is not None
                    for line in receipt_lines(stream)
                )
        except (OSError, ValueError, KeyError):
            raise OSError("receipt read failed") from None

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
