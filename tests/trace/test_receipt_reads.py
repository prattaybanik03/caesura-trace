"""SYNTHETIC receipts are read a line at a time, never whole.

verify-receipt and the sink's last() stream the file with a bound on each
line, so a large receipt never sits in memory at once.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import IO, Any

import pytest

from caesura_trace import cli
from caesura_trace.adapters.audit_jsonl import JsonlAuditSink
from caesura_trace.core.models import ReceiptEntry
from caesura_trace.core.receipt import (
    MAX_LINE_BYTES,
    entry_line,
    next_entry,
    verify_lines,
)
from tests.trace.fakes import FixedClock
from tests.trace.test_receipt import KNOWN_KINDS, POLICY, START, synthetic_run_id

ENTRIES = 300
TOO_LONG = "line 2: longer than 1 MiB"


def chain(count: int) -> list[ReceiptEntry]:
    clock = FixedClock(START, timedelta(seconds=1))
    entries: list[ReceiptEntry] = []
    for seq in range(count):
        entries.append(
            next_entry(
                entries[-1] if entries else None,
                run_id=synthetic_run_id(seq),
                now=clock.now(),
                policy_version=POLICY,
                command="scan",
                counts={KNOWN_KINDS[seq % len(KNOWN_KINDS)]: seq + 1},
            )
        )
    return entries


class LineReader:
    """A file object that records the size asked of every read."""

    def __init__(self, stream: IO[bytes], sizes: list[int]) -> None:
        self._stream, self._sizes = stream, sizes

    def __enter__(self) -> LineReader:
        return self

    def __exit__(self, *exc: object) -> None:
        self._stream.close()

    def readline(self, size: int = -1) -> bytes:
        self._sizes.append(size)
        return self._stream.readline(size)

    def read(self, size: int = -1) -> bytes:
        self._sizes.append(size)
        return self._stream.read(size)


def watched(path: Path, monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """The read sizes asked of path; reading it whole is refused."""
    sizes: list[int] = []
    original = Path.open

    def opened(self: Path, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        stream = original(self, mode, *args, **kwargs)
        return LineReader(stream, sizes) if self == path and mode == "rb" else stream

    def whole(self: Path) -> bytes:
        raise PermissionError("synthetic: the whole file was read")

    monkeypatch.setattr(Path, "open", opened)
    monkeypatch.setattr(Path, "read_bytes", whole)
    return sizes


def bounded(sizes: list[int], lines: int) -> bool:
    return len(sizes) >= lines and all(0 <= s <= MAX_LINE_BYTES + 1 for s in sizes)


def test_verify_receipt_reads_a_line_at_a_time(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    entries = chain(ENTRIES)
    path = tmp_path / "receipt.jsonl"
    path.write_bytes(b"".join(entry_line(entry) for entry in entries))
    sizes = watched(path, monkeypatch)
    capsys.readouterr()
    assert cli.main(["verify-receipt", str(path)]) == 0
    out = capsys.readouterr().out
    assert f"intact: {ENTRIES} entries" in out
    assert f"last entry hash: {entries[-1].entry_hash}" in out
    assert bounded(sizes, ENTRIES)


def test_the_sink_reads_its_last_entry_a_line_at_a_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entries = chain(ENTRIES)
    path = tmp_path / "receipt.jsonl"
    path.write_bytes(b"".join(entry_line(entry) for entry in entries))
    sizes = watched(path, monkeypatch)
    assert JsonlAuditSink(path).last() == entries[-1]
    assert bounded(sizes, ENTRIES)


def long_line(path: Path, length: int) -> bytes:
    """A valid first entry, then a line of length filler bytes."""
    first = entry_line(chain(1)[0])
    data = first + b"~" * length + b"\n"
    path.write_bytes(data)
    return data


def test_an_over_long_line_is_named_by_its_number_only(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "receipt.jsonl"
    data = long_line(path, MAX_LINE_BYTES + 1)
    result = verify_lines(data, known_kinds=KNOWN_KINDS)
    assert (result.ok, result.first_bad_line, result.reason) == (False, 2, TOO_LONG)
    sizes = watched(path, monkeypatch)
    capsys.readouterr()
    assert cli.main(["verify-receipt", str(path)]) == 1
    err = capsys.readouterr().err
    assert f"receipt file: {TOO_LONG}" in err
    assert "~~" not in err
    with pytest.raises(ValueError, match=f"^invalid receipt: {TOO_LONG}$"):
        JsonlAuditSink(path).last()
    assert bounded(sizes, 2)


def test_a_line_at_the_limit_is_read_as_a_line(tmp_path: Path) -> None:
    path = tmp_path / "receipt.jsonl"
    data = long_line(path, MAX_LINE_BYTES)
    result = verify_lines(data, known_kinds=KNOWN_KINDS)
    assert result.reason == "line 2: canonical JSON"
    with pytest.raises(ValueError, match="^invalid receipt: line 2: canonical JSON$"):
        JsonlAuditSink(path).last()
