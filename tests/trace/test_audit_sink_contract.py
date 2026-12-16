"""SYNTHETIC entries exercise both audit sinks and file failure handling."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from caesura_trace.adapters.audit_jsonl import JsonlAuditSink
from caesura_trace.core.models import VerifyResult
from caesura_trace.core.ports import AuditSinkPort
from caesura_trace.core.receipt import entry_line, verify_lines
from tests.trace.fakes import MemoryAuditSink
from tests.trace.test_receipt import KNOWN_KINDS, synthetic_run_id, three_entries
from tests.trace.test_receipt_forward import json_bytes, row, seal


@contextmanager
def safe_error(expected: type[Exception], message: str) -> Iterator[None]:
    try:
        yield
    except Exception as error:
        context_hidden = error.__context__ is None or error.__suppress_context__
        if (
            type(error) is expected
            and str(error) == message
            and context_hidden
            and error.__cause__ is None
        ):
            return
    else:
        pytest.fail("Receipt operation should have raised an exception")
    pytest.fail("Receipt exception differed from the expected safe diagnostic")


@pytest.fixture(params=["memory", "jsonl"])
def sink(request: pytest.FixtureRequest, tmp_path: Path) -> AuditSinkPort:
    if request.param == "memory":
        return MemoryAuditSink()
    return JsonlAuditSink(tmp_path / "receipt.jsonl")


def test_sink_is_empty_before_any_append(sink: AuditSinkPort) -> None:
    assert sink.last() is None


def test_sink_returns_the_last_appended_entry(sink: AuditSinkPort) -> None:
    for entry in three_entries():
        sink.append(entry)
        assert sink.last() == entry


def test_missing_and_empty_files_are_empty_sinks(tmp_path: Path) -> None:
    path = tmp_path / "receipt.jsonl"
    assert JsonlAuditSink(path).last() is None
    assert not path.exists()
    path.touch()
    sink = JsonlAuditSink(path)
    assert sink.last() is None
    first = three_entries()[0]
    sink.append(first)
    assert sink.last() == first


def test_reopened_sink_keeps_a_canonical_chain(tmp_path: Path) -> None:
    path = tmp_path / "receipt.jsonl"
    entries = three_entries()
    for entry in entries:
        JsonlAuditSink(path).append(entry)
    assert JsonlAuditSink(path).last() == entries[-1]
    data = path.read_bytes()
    assert data == b"".join(map(entry_line, entries))
    assert verify_lines(data, known_kinds=KNOWN_KINDS) == VerifyResult(
        ok=True, entries=3, first_bad_line=None, reason=None
    )


@pytest.mark.parametrize(
    ("damage", "fault"),
    [
        pytest.param("malformed", "canonical JSON", id="malformed"),
        pytest.param("truncated", "newline", id="truncated"),
        pytest.param("digest", "entry_hash", id="incorrect-digest"),
    ],
)
def test_invalid_files_refuse_reads_and_appends_without_changes(
    tmp_path: Path, damage: str, fault: str
) -> None:
    path = tmp_path / "receipt.jsonl"
    first, second, third = three_entries()
    first_line, second_line, third_line = map(entry_line, (first, second, third))
    if damage == "malformed":
        marker = synthetic_run_id(0).encode()
        initial = b"{" + marker + b"\n" + second_line + third_line
    elif damage == "truncated":
        initial = first_line[:-1]
    else:
        bad_digest = first_line.replace(first.entry_hash.encode(), b"0" * 64)
        initial = bad_digest + second_line + third_line
    path.write_bytes(initial)
    with safe_error(ValueError, f"invalid receipt: line 1: {fault}"):
        JsonlAuditSink(path).last()
    with safe_error(ValueError, f"invalid receipt: line 1: {fault}"):
        JsonlAuditSink(path).append(second)
    if path.read_bytes() != initial:
        pytest.fail("Reading or attempting to append changed the invalid file")


def test_read_failure_stops_append_without_touching_existing_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "receipt.jsonl"
    first, second, _ = three_entries()
    initial = entry_line(first)
    path.write_bytes(initial)

    original = Path.open

    def denied(path: Path, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        if mode == "rb":
            raise PermissionError(synthetic_run_id(0))
        return original(path, mode, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", denied)
        with safe_error(OSError, "receipt read failed"):
            JsonlAuditSink(path).last()
        with safe_error(OSError, "receipt read failed"):
            JsonlAuditSink(path).append(second)
    assert path.read_bytes() == initial


def test_rejected_writer_input_never_creates_a_file(tmp_path: Path) -> None:
    path = tmp_path / "receipt.jsonl"
    entry = three_entries()[0]
    entry.counts[f"{int(synthetic_run_id(0)[:12], 16) % 10**9:09d}"] = 1
    with safe_error(ValueError, "invalid receipt entry"):
        JsonlAuditSink(path).append(entry)
    assert not path.exists()


@pytest.mark.parametrize("fault", ["seq", "prev_hash"])
def test_valid_writer_entry_must_continue_the_existing_chain(
    tmp_path: Path, fault: str
) -> None:
    path = tmp_path / "receipt.jsonl"
    first, second, third = three_entries()
    initial = entry_line(first)
    path.write_bytes(initial)
    if fault == "seq":
        bad_entry = third
    else:
        wrong_link = row(1)
        bad_entry = type(second).model_validate(wrong_link)
    with safe_error(ValueError, f"invalid receipt append: {fault}"):
        JsonlAuditSink(path).append(bad_entry)
    assert path.read_bytes() == initial


@pytest.mark.parametrize(
    "changes",
    [
        pytest.param({"format_version": 2, "revision": 1}, id="new-format"),
        pytest.param({"sig": synthetic_run_id(0)}, id="signature"),
    ],
)
def test_forward_files_are_verification_only_even_with_a_current_tail(
    tmp_path: Path, changes: dict[str, object]
) -> None:
    path = tmp_path / "receipt.jsonl"
    first = row(**changes)
    last = row(1, seal(first))
    data = json_bytes(first) + b"\n" + json_bytes(last) + b"\n"
    assert verify_lines(data, known_kinds=KNOWN_KINDS).ok
    path.write_bytes(data)
    with safe_error(ValueError, "receipt format is verification-only"):
        JsonlAuditSink(path).last()
    with safe_error(ValueError, "receipt format is verification-only"):
        JsonlAuditSink(path).append(three_entries()[-1])
    assert path.read_bytes() == data


def test_unknown_command_can_share_the_signature_field_name(tmp_path: Path) -> None:
    path = tmp_path / "receipt.jsonl"
    fields = row(command="sig")
    path.write_bytes(json_bytes(fields) + b"\n")
    entry = JsonlAuditSink(path).last()
    assert entry is not None
    assert entry.command == "sig"


def test_open_failure_has_a_safe_write_error(tmp_path: Path) -> None:
    path = tmp_path / "missing" / "receipt.jsonl"
    with safe_error(OSError, "receipt write failed"):
        JsonlAuditSink(path).append(three_entries()[0])
    assert not path.exists()


@pytest.mark.parametrize(
    ("fault", "expected_steps"),
    [
        pytest.param(None, ["open", "write", "flush", "sync", "close"], id="success"),
        pytest.param("write", ["open", "write", "close"], id="write-error"),
        pytest.param("short", ["open", "write", "close"], id="short-write"),
        pytest.param("flush", ["open", "write", "flush", "close"], id="flush-error"),
        pytest.param(
            "close", ["open", "write", "flush", "sync", "close"], id="close-error"
        ),
    ],
)
def test_append_uses_one_binary_write_then_flush_and_sync(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fault: str | None,
    expected_steps: list[str],
) -> None:
    path = tmp_path / "receipt.jsonl"
    first = three_entries()[0]
    steps: list[str] = []

    class AppendFile:
        def __enter__(self) -> AppendFile:
            return self

        def __exit__(self, *_exc: object) -> None:
            steps.append("close")
            if fault == "close":
                raise OSError(synthetic_run_id(0))

        def write(self, data: bytes) -> int:
            steps.append("write")
            if data != entry_line(first):
                pytest.fail("Append must write one canonical entry")
            if fault == "write":
                raise OSError(synthetic_run_id(0))
            return len(data) - int(fault == "short")

        def flush(self) -> None:
            steps.append("flush")
            if fault == "flush":
                raise OSError(synthetic_run_id(0))

        def fileno(self) -> int:
            return 7

    def open_file(_: Path, mode: str, *, buffering: int = -1) -> AppendFile:
        if mode == "rb":
            raise FileNotFoundError
        assert (mode, buffering) == ("ab", 0)
        steps.append("open")
        return AppendFile()

    def sync(fd: int) -> None:
        assert fd == 7
        steps.append("sync")

    monkeypatch.setattr(Path, "open", open_file)
    monkeypatch.setattr(os, "fsync", sync)
    if fault is None:
        JsonlAuditSink(path).append(first)
    else:
        message = (
            "receipt close failed (append outcome uncertain)"
            if fault == "close"
            else "receipt write failed"
        )
        with safe_error(OSError, message):
            JsonlAuditSink(path).append(first)
    assert steps == expected_steps


def test_sync_failure_preserves_a_write_that_may_already_be_visible(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "receipt.jsonl"
    first, second, _ = three_entries()
    sink = JsonlAuditSink(path)
    sink.append(first)
    syncs = 0

    def sync_failure(_: int) -> None:
        nonlocal syncs
        syncs += 1
        raise OSError(synthetic_run_id(0))

    monkeypatch.setattr(os, "fsync", sync_failure)
    with safe_error(OSError, "receipt sync failed (append outcome uncertain)"):
        sink.append(second)
    with safe_error(ValueError, "invalid receipt append: seq"):
        sink.append(second)
    assert syncs == 1
    assert path.read_bytes() == entry_line(first) + entry_line(second)
    assert JsonlAuditSink(path).last() == second
