"""SYNTHETIC receipt rows exercising forward compatibility and raw checks."""

import json
from hashlib import sha256

import pytest
from pydantic import ValidationError

from caesura_trace.core import models
from caesura_trace.core.models import VerifyResult
from caesura_trace.core.packs import check_packs, kind_order, policy_version
from caesura_trace.core.receipt import entry_line, next_entry, verify_lines
from caesura_trace.packs import DEFAULT_PACKS
from tests.trace.test_packs import ZZ
from tests.trace.test_receipt import KNOWN_KINDS, POLICY, START, synthetic_run_id

GENESIS_HASH = "0" * 64
ZZ_KIND = ZZ.kinds[0]


def json_bytes(fields: dict[str, object]) -> bytes:
    return json.dumps(
        fields, ensure_ascii=True, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")


def seal(fields: dict[str, object]) -> str:
    covered = fields.copy()
    covered.pop("sig", None)
    covered.pop("entry_hash", None)
    digest = sha256(json_bytes(covered)).hexdigest()
    fields["entry_hash"] = digest
    return digest


def row(
    seq: int = 0, prev_hash: str = GENESIS_HASH, /, **changes: object
) -> dict[str, object]:
    fields: dict[str, object] = {
        "format_version": 1,
        "seq": seq,
        "run_id": synthetic_run_id(seq),
        "timestamp": START.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "policy_version": POLICY,
        "command": "scan",
        "counts": {KNOWN_KINDS[0]: 1},
        "prev_hash": prev_hash,
        "sig": None,
    }
    fields.update(changes)
    seal(fields)
    return fields


def verify(*lines: dict[str, object]) -> VerifyResult:
    return verify_lines(
        b"".join(json_bytes(fields) + b"\n" for fields in lines),
        known_kinds=KNOWN_KINDS,
    )


@pytest.mark.parametrize(
    ("changes", "unknown"),
    [
        pytest.param({"counts": {ZZ_KIND: 1}}, ZZ_KIND, id="kind"),
        pytest.param({"command": "replay"}, "replay", id="command"),
        pytest.param(
            {"format_version": 2, "revision": 1}, "format_version", id="version"
        ),
        pytest.param({"sig": synthetic_run_id(0)}, "sig", id="signature"),
    ],
)
def test_each_unknown_is_reported_only_after_an_intact_chain(
    changes: dict[str, object], unknown: str
) -> None:
    first = row()
    second = row(1, seal(first), **changes)
    last = row(2, seal(second))
    assert verify(first, second, last) == VerifyResult(
        ok=True, entries=3, first_bad_line=None, reason=None, unknown=(unknown,)
    )


def test_adding_or_replacing_a_signature_preserves_the_digest() -> None:
    unsigned = row()
    first_sig = row(sig=synthetic_run_id(0))
    second_sig = row(sig=synthetic_run_id(1))
    assert unsigned["entry_hash"] == first_sig["entry_hash"] == second_sig["entry_hash"]
    next_row = row(1, seal(unsigned))
    assert verify(unsigned, next_row).unknown == ()
    for signed in (first_sig, second_sig):
        assert verify(signed, next_row) == VerifyResult(
            ok=True, entries=2, first_bad_line=None, reason=None, unknown=("sig",)
        )


def test_single_byte_change_to_a_forward_extension_is_detected() -> None:
    first = row()
    second = row(1, seal(first), format_version=2, revision=1)
    assert verify(first, second).ok
    original = json_bytes(first) + b"\n" + json_bytes(second) + b"\n"
    changed = original.replace(b'"revision":1', b'"revision":2')
    assert verify_lines(changed, known_kinds=KNOWN_KINDS) == VerifyResult(
        ok=False, entries=1, first_bad_line=2, reason="line 2: entry_hash"
    )


def test_digest_failure_precedes_an_unknown_kind() -> None:
    first = row()
    second = row(1, seal(first), counts={ZZ_KIND: 1})
    second["entry_hash"] = GENESIS_HASH
    assert verify(first, second) == VerifyResult(
        ok=False, entries=1, first_bad_line=2, reason="line 2: entry_hash"
    )


def test_a_rehashed_wrong_link_fails_before_an_unknown_command() -> None:
    first = row()
    assert seal(first) != GENESIS_HASH
    second = row(1, GENESIS_HASH, command="replay")
    assert verify(first, second) == VerifyResult(
        ok=False, entries=1, first_bad_line=2, reason="line 2: prev_hash"
    )


@pytest.mark.parametrize(
    ("changes", "fault"),
    [
        pytest.param({"counts": {"zz test": 1}}, "counts", id="kind-pattern"),
        pytest.param({"command": "Replay"}, "command", id="command-pattern"),
        pytest.param({"revision": 1}, "fields", id="extra-field"),
    ],
)
def test_invalid_current_schema_with_intact_digest(
    changes: dict[str, object], fault: str
) -> None:
    assert verify(row(**changes)) == VerifyResult(
        ok=False, entries=0, first_bad_line=1, reason=f"line 1: {fault}"
    )


@pytest.mark.parametrize("field", ["sig", "command"])
def test_current_schema_requires_its_declared_fields(field: str) -> None:
    fields = row()
    del fields[field]
    seal(fields)
    assert verify(fields) == VerifyResult(
        ok=False, entries=0, first_bad_line=1, reason=f"line 1: {field}"
    )


def test_loaded_test_pack_makes_its_kind_known_without_a_core_change() -> None:
    packs = check_packs((*DEFAULT_PACKS, ZZ))
    entry = next_entry(
        None,
        run_id=synthetic_run_id(0),
        now=START,
        policy_version=policy_version(packs),
        command="scan",
        counts={ZZ_KIND: 1},
    )
    data = entry_line(entry)
    assert verify_lines(data, known_kinds=kind_order(packs)) == VerifyResult(
        ok=True, entries=1, first_bad_line=None, reason=None
    )
    assert verify_lines(data, known_kinds=KNOWN_KINDS) == VerifyResult(
        ok=True, entries=1, first_bad_line=None, reason=None, unknown=(ZZ_KIND,)
    )


def kinds_unknown(start: int, count: int) -> dict[str, object]:
    """Counts for count kind keys this build does not know, numbered from start."""
    return {f"ZZ_K{number:04d}": 1 for number in range(start, start + count)}


def test_unknown_names_are_listed_up_to_a_limit_and_the_rest_counted() -> None:
    limit = models.MAX_UNKNOWN_NAMES
    first = row(counts=kinds_unknown(0, limit + 5), command="replay")
    second = row(
        1,
        seal(first),
        counts=kinds_unknown(0, limit + 5),
        format_version=2,
        sig=synthetic_run_id(1),
    )
    result = verify(first, second)
    assert result.ok
    assert result.unknown == (
        *kinds_unknown(0, limit),
        "format_version",
        "sig",
    )
    # Six names past the limit on the first line, five again on the second.
    assert result.unknown_more == 11


def test_a_long_receipt_of_new_kinds_holds_only_the_limit() -> None:
    limit = models.MAX_UNKNOWN_NAMES
    rows = [row(counts=kinds_unknown(0, limit))]
    for seq in range(1, 4):
        rows.append(row(seq, seal(rows[-1]), counts=kinds_unknown(seq * limit, limit)))
    result = verify(*rows)
    assert result.ok
    assert len(result.unknown) == limit
    assert result.unknown_more == 3 * limit


def test_a_verify_result_refuses_a_list_past_the_limit() -> None:
    names = tuple(kinds_unknown(0, models.MAX_UNKNOWN_NAMES + 3))
    with pytest.raises(ValidationError):
        VerifyResult(
            ok=True, entries=1, first_bad_line=None, reason=None, unknown=names
        )
    with pytest.raises(ValidationError):
        VerifyResult(
            ok=True, entries=1, first_bad_line=None, reason=None, unknown_more=-1
        )
