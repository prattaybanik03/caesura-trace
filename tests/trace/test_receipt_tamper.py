"""SYNTHETIC inputs for byte-level receipt tampering tests."""

from collections.abc import Mapping

import pytest

from caesura_trace.core import receipt
from caesura_trace.core.receipt import entry_line, verify_lines
from tests.trace.test_receipt import KNOWN_KINDS, three_entries


def test_every_single_byte_substitution_is_detected() -> None:
    data = b"".join(map(entry_line, three_entries()))
    for position, original in enumerate(data):
        for replacement in range(256):
            if replacement == original:
                continue
            changed = data[:position] + bytes([replacement]) + data[position + 1 :]
            if verify_lines(changed, known_kinds=KNOWN_KINDS).ok:
                pytest.fail(f"Single-byte substitution accepted at offset {position}")


def test_swapped_lines_fail_at_the_first_wrong_sequence() -> None:
    first, second, third = map(entry_line, three_entries())
    result = verify_lines(first + third + second, known_kinds=KNOWN_KINDS)
    assert not result.ok
    assert result.entries == 1
    assert result.first_bad_line == 2
    assert result.reason == "line 2: seq"


def test_crlf_is_refused_on_the_first_affected_line() -> None:
    first, second, third = map(entry_line, three_entries())
    result = verify_lines(
        first + second[:-1] + b"\r\n" + third, known_kinds=KNOWN_KINDS
    )
    assert not result.ok
    assert result.entries == 1
    assert result.first_bad_line == 2
    assert result.reason == "line 2: canonical JSON"


def test_missing_final_newline_is_refused_at_the_last_line() -> None:
    first, second, third = map(entry_line, three_entries())
    result = verify_lines(first + second + third[:-1], known_kinds=KNOWN_KINDS)
    assert not result.ok
    assert result.entries == 2
    assert result.first_bad_line == 3
    assert result.reason == "line 3: newline"


def test_digest_encoding_recursion_returns_a_safe_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The encoder can reach its recursion limit at a different depth by runtime.
    def at_limit(fields: Mapping[str, object]) -> str:
        raise RecursionError

    first = entry_line(three_entries()[0])
    monkeypatch.setattr(receipt, "_entry_hash", at_limit)
    result = verify_lines(first, known_kinds=KNOWN_KINDS)
    assert not result.ok
    assert result.entries == 0
    assert result.reason == "line 1: entry_hash"
