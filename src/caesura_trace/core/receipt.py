"""Build and verify a local chain of canonical JSON Lines.

An outside anchor is needed to detect removal of the last lines or a rewrite
of the chain with recomputed hashes. The sig field is outside the hash: this
build writes it as null and does not check any other value there, so changing
that field alone leaves the chain intact.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Iterable, Iterator, Mapping
from datetime import UTC, datetime
from hashlib import sha256

from pydantic import ValidationError

from caesura_trace.core.errors import safe_errors
from caesura_trace.core.models import (
    KNOWN_COMMANDS,
    MAX_UNKNOWN_NAMES,
    RECEIPT_FORMAT_VERSION,
    ReceiptEntry,
    VerifyResult,
)

GENESIS = "0" * 64
_FIELDS = frozenset(ReceiptEntry.model_fields)
# The longest receipt line read, in bytes without its newline. An entry
# Trace writes is far shorter; the limit bounds what a reader holds at once.
MAX_LINE_BYTES = 1024 * 1024
_TOO_LONG = f"longer than {MAX_LINE_BYTES // (1024 * 1024)} MiB"


def _canonical(fields: Mapping[str, object]) -> bytes:
    return json.dumps(
        fields,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("utf-8")


def _entry_hash(fields: Mapping[str, object]) -> str:
    covered = {
        name: value
        for name, value in fields.items()
        if name not in {"entry_hash", "sig"}
    }
    return sha256(_canonical(covered)).hexdigest()


def _invalid_field(safe_error: str) -> str:
    location = safe_error.split(": ", 2)[1]
    field = location.split(".", 1)[0]
    return field if field in _FIELDS else "fields"


def _validate_for_writing(fields: Mapping[str, object]) -> ReceiptEntry:
    try:
        return ReceiptEntry.model_validate(fields)
    except ValidationError as error:
        field = _invalid_field(safe_errors(error)[0])
        raise ValueError(f"invalid receipt field: {field}") from None


def next_entry(
    prev: ReceiptEntry | None,
    *,
    run_id: str,
    now: datetime,
    policy_version: str,
    command: str,
    counts: Mapping[str, int],
) -> ReceiptEntry:
    """Build a receipt entry using only its supplied metadata."""
    if now.utcoffset() is None:
        raise ValueError("receipt timestamp requires a timezone")
    utc = now.astimezone(UTC)
    # strftime's year padding varies by platform.
    timestamp = f"{utc.year:04d}" + utc.strftime("-%m-%dT%H:%M:%SZ")
    fields: dict[str, object] = {
        "format_version": RECEIPT_FORMAT_VERSION,
        "seq": 0 if prev is None else prev.seq + 1,
        "run_id": run_id,
        "timestamp": timestamp,
        "policy_version": policy_version,
        "command": command,
        "counts": {
            kind: count
            for kind, count in counts.items()
            if type(count) is not int or count != 0
        },
        "prev_hash": GENESIS if prev is None else prev.entry_hash,
        "entry_hash": GENESIS,
        "sig": None,
    }
    entry = _validate_for_writing(fields)
    return entry.model_copy(update={"entry_hash": _entry_hash(entry.model_dump())})


def entry_line(entry: ReceiptEntry) -> bytes:
    """Validate a fresh snapshot before serialising one canonical line."""
    # A frozen entry still contains a mutable counts dict. Validate its plain
    # fields to copy that dict before invoking Pydantic's serializer.
    checked = _validate_for_writing(vars(entry).copy())
    if checked.format_version != RECEIPT_FORMAT_VERSION:
        raise ValueError("invalid receipt field: format_version")
    if checked.sig is not None:
        raise ValueError("invalid receipt field: sig")
    fields = checked.model_dump()
    if checked.entry_hash != _entry_hash(fields):
        raise ValueError("invalid receipt field: entry_hash")
    return _canonical(fields) + b"\n"


def _read_fields(line: bytes) -> dict[str, object] | None:
    try:
        fields = json.loads(line)
        # Exact bytes also reject duplicate keys, alternate escapes and whitespace.
        if isinstance(fields, dict) and line == _canonical(fields):
            return fields
    except (ValueError, RecursionError):
        return None
    return None


def _verify_fields(
    line: bytes, fields: dict[str, object], seq: int, prev_hash: str
) -> ReceiptEntry | str:
    raw_hash = fields.get("entry_hash")
    try:
        if not isinstance(raw_hash, str) or raw_hash != _entry_hash(fields):
            return "entry_hash"
    except RecursionError:
        # The digest encoder can exhaust the stack on a deeply nested extension.
        return "entry_hash"
    raw_seq = fields.get("seq")
    if type(raw_seq) is not int or raw_seq != seq:
        return "seq"
    if fields.get("prev_hash") != prev_hash:
        return "prev_hash"

    if "sig" not in fields:
        return "sig"
    try:
        version = fields.get("format_version")
        if type(version) is int and version > RECEIPT_FORMAT_VERSION:
            # Extensions have already been included in the digest.
            understood = {
                name: value for name, value in fields.items() if name in _FIELDS
            }
            return ReceiptEntry.model_validate(understood)
        return ReceiptEntry.model_validate_json(line)
    except ValidationError as error:
        return _invalid_field(safe_errors(error)[0])


def _split(data: bytes) -> Iterator[bytes]:
    """Each line of data with its newline; the last may have none."""
    start = 0
    while start < len(data):
        end = data.find(b"\n", start)
        if end == -1:
            yield data[start:]
            return
        yield data[start : end + 1]
        start = end + 1


class _Unknown:
    """The names a receipt uses that this build does not know, in order seen.

    Kind keys and command names are listed up to MAX_UNKNOWN_NAMES; any other
    seen after that is only counted, so the list cannot grow without limit.
    """

    def __init__(self) -> None:
        self.names: dict[str, None] = {}
        self.listed = 0
        self.more = 0

    def add(self, name: str, *, limited: bool = True) -> None:
        if name in self.names:
            return
        if not limited:
            self.names[name] = None
        elif self.listed < MAX_UNKNOWN_NAMES:
            self.names[name] = None
            self.listed += 1
        else:
            self.more += 1

    def result(self, **fields: object) -> VerifyResult:
        return VerifyResult.model_validate(
            {**fields, "unknown": tuple(self.names), "unknown_more": self.more}
        )


def verify_lines(data: bytes, *, known_kinds: Collection[str]) -> VerifyResult:
    """Verify a receipt held in memory; see verify_stream."""
    return verify_stream(_split(data), known_kinds=known_kinds)


def verify_stream(
    lines: Iterable[bytes], *, known_kinds: Collection[str]
) -> VerifyResult:
    """Verify framing, canonical bytes and links before interpreting metadata.

    lines yields each line with its newline, as a file read a line at a
    time does. A reader may cut a line after MAX_LINE_BYTES and one more
    byte: a line longer than MAX_LINE_BYTES is refused by its number. No
    line is taken after the first that fails.
    """
    previous_hash = GENESIS
    unknown = _Unknown()
    entries = 0
    for raw in lines:
        entry: ReceiptEntry | str
        line = raw.removesuffix(b"\n")
        if len(line) > MAX_LINE_BYTES:
            entry = _TOO_LONG
        elif line == raw:
            entry = "newline"
        else:
            fields = _read_fields(line)
            entry = (
                "canonical JSON"
                if fields is None
                else _verify_fields(line, fields, entries, previous_hash)
            )
        if isinstance(entry, str):
            line_number = entries + 1
            return unknown.result(
                ok=False,
                entries=entries,
                first_bad_line=line_number,
                reason=f"line {line_number}: {entry}",
            )
        for kind in entry.counts:
            if kind not in known_kinds:
                unknown.add(kind)
        if entry.command not in KNOWN_COMMANDS:
            unknown.add(entry.command)
        if entry.format_version > RECEIPT_FORMAT_VERSION:
            unknown.add("format_version", limited=False)
        if entry.sig is not None:
            unknown.add("sig", limited=False)
        previous_hash = entry.entry_hash
        entries += 1
    return unknown.result(ok=True, entries=entries, first_bad_line=None, reason=None)
