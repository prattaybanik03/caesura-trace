"""SYNTHETIC inputs for canonical receipt creation and verification."""

import warnings
from datetime import UTC, datetime, timedelta, timezone
from hashlib import sha256

import pytest

from caesura_trace.core.models import ReceiptEntry, VerifyResult
from caesura_trace.core.packs import kind_order, policy_version
from caesura_trace.core.receipt import GENESIS, entry_line, next_entry, verify_lines
from caesura_trace.packs import DEFAULT_PACKS
from tests.trace.fakes import FixedClock

KNOWN_KINDS = kind_order(DEFAULT_PACKS)
POLICY = policy_version(DEFAULT_PACKS)
START = datetime.fromtimestamp(1_800_000_000, UTC)


def synthetic_run_id(seq: int) -> str:
    return sha256(f"receipt-seed:{seq}".encode()).hexdigest()[:32]


def three_entries() -> list[ReceiptEntry]:
    clock = FixedClock(START, timedelta(seconds=1))
    entries: list[ReceiptEntry] = []
    for seq in range(3):
        entries.append(
            next_entry(
                entries[-1] if entries else None,
                run_id=synthetic_run_id(seq),
                now=clock.now(),
                policy_version=POLICY,
                command="scan",
                counts={KNOWN_KINDS[-1]: seq + 1},
            )
        )
    return entries


def test_three_entries_verify_with_contiguous_sequence_and_links() -> None:
    entries = three_entries()
    assert [entry.seq for entry in entries] == [0, 1, 2]
    assert [entry.prev_hash for entry in entries] == [
        GENESIS,
        entries[0].entry_hash,
        entries[1].entry_hash,
    ]
    data = b"".join(map(entry_line, entries))
    assert verify_lines(data, known_kinds=KNOWN_KINDS) == VerifyResult(
        ok=True, entries=3, first_bad_line=None, reason=None
    )


def test_current_entry_uses_utc_seconds_and_omits_zero_counts() -> None:
    local = START.astimezone(timezone(timedelta(hours=10)))
    entry = next_entry(
        None,
        run_id=synthetic_run_id(0),
        now=local + timedelta(microseconds=15),
        policy_version=POLICY,
        command="scan",
        counts={KNOWN_KINDS[-1]: 2, KNOWN_KINDS[0]: 0},
    )
    assert entry.timestamp == START.isoformat(timespec="seconds").replace("+00:00", "Z")
    assert entry.counts == {KNOWN_KINDS[-1]: 2}
    fields = (
        b'{"command":"scan","counts":{"%b":2},"format_version":1,'
        b'"policy_version":"%b","prev_hash":"%b","run_id":"%b",'
        b'"seq":0,"timestamp":"%b"}'
    ) % (
        KNOWN_KINDS[-1].encode(),
        POLICY.encode(),
        GENESIS.encode(),
        entry.run_id.encode(),
        entry.timestamp.encode(),
    )
    expected_hash = sha256(fields).hexdigest()
    assert entry.entry_hash == expected_hash
    expected_line = fields.replace(
        b'"format_version"',
        b'"entry_hash":"%b","format_version"' % expected_hash.encode(),
    ).replace(b',"timestamp"', b',"sig":null,"timestamp"')
    assert entry_line(entry) == expected_line + b"\n"


def test_empty_receipt_verifies() -> None:
    assert verify_lines(b"", known_kinds=KNOWN_KINDS) == VerifyResult(
        ok=True, entries=0, first_bad_line=None, reason=None
    )


def test_receipt_timestamp_pads_the_year() -> None:
    year = START.year % 10
    entry = next_entry(
        None,
        run_id=synthetic_run_id(0),
        now=START.replace(year=year),
        policy_version=POLICY,
        command="scan",
        counts={},
    )
    assert entry.timestamp.startswith(f"{year:04d}-")


def test_entry_line_refuses_a_mutated_count_key_safely() -> None:
    marker = f"{int(synthetic_run_id(0)[:12], 16) % 10**9:09d}"
    entry = three_entries()[0]
    entry.counts[marker] = 1
    with warnings.catch_warnings(record=True) as emitted:
        warnings.simplefilter("always")
        try:
            entry_line(entry)
        except ValueError as error:
            if str(error) != "invalid receipt field: counts":
                pytest.fail("The error must name only the invalid counts field")
        else:
            pytest.fail("Serialising an invalid count key must fail")
    if emitted:
        pytest.fail("Serialising an invalid count key must not issue a warning")


def test_entry_line_refuses_a_stale_digest_after_count_changes() -> None:
    entry = three_entries()[0]
    entry.counts[KNOWN_KINDS[-1]] += 1
    with pytest.raises(ValueError, match=r"^invalid receipt field: entry_hash$"):
        entry_line(entry)


@pytest.mark.parametrize("field", ["sig", "format_version"])
def test_entry_line_refuses_fields_reserved_for_future_writers(field: str) -> None:
    value = synthetic_run_id(0) if field == "sig" else 2
    entry = three_entries()[0].model_copy(update={field: value})
    with pytest.raises(ValueError, match=rf"^invalid receipt field: {field}$"):
        entry_line(entry)
