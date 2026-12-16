"""SYNTHETIC identifiers exercise the real scan-to-receipt path."""

from hashlib import sha256

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from caesura_trace.core.checksums import digits_only, valid_acn, valid_tfn
from caesura_trace.core.models import ReceiptEntry
from caesura_trace.core.receipt import entry_line, next_entry
from caesura_trace.core.scan import scan
from caesura_trace.packs import DEFAULT_PACKS
from tests.trace import synthetic_documents, synthetic_names
from tests.trace.test_receipt import KNOWN_KINDS, POLICY, START, synthetic_run_id
from tests.trace.test_receipt_forward import json_bytes
from tests.trace.test_recognizers import written_forms

RECEIPT_FIELDS = {
    "command",
    "counts",
    "entry_hash",
    "format_version",
    "policy_version",
    "prev_hash",
    "run_id",
    "seq",
    "sig",
    "timestamp",
}


def test_receipt_model_fields_are_exactly_the_metadata_fields() -> None:
    assert set(ReceiptEntry.model_fields) == RECEIPT_FIELDS


@pytest.mark.parametrize("kind", KNOWN_KINDS)
@given(seed=st.integers())
def test_scan_receipt_omits_the_value_and_source_text(kind: str, seed: int) -> None:
    check_scan_receipt(kind, seed)


def test_planted_digits_can_coincide_with_expected_receipt_metadata() -> None:
    check_scan_receipt("AU_DVA", 2_262_928)


def check_scan_receipt(kind: str, seed: int) -> None:
    run_id = synthetic_run_id(seed)
    canary = "sourcecanary" + sha256(f"source-seed:{seed}".encode()).hexdigest()
    if kind == "NAME":
        forms = synthetic_names.written(seed)
    elif kind in synthetic_documents.KINDS:
        forms = synthetic_documents.written(seed, kind)
    else:
        forms = written_forms(seed)[kind]
    digits = digits_only(forms[0][1])
    # Use unambiguous seeds where the scanner can award these spans by kind.
    if kind == "AU_ACN":
        assume(not valid_tfn(digits))
    if kind == "AU_NDIS":
        assume(not valid_tfn(digits) and not valid_acn(digits))

    covered = {
        "command": "scan",
        "counts": {kind: 1},
        "format_version": 1,
        "policy_version": POLICY,
        "prev_hash": "0" * 64,
        "run_id": run_id,
        "seq": 0,
        "timestamp": START.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    digest = sha256(json_bytes(covered)).hexdigest()
    expected = json_bytes({**covered, "entry_hash": digest, "sig": None}) + b"\n"

    for label, value in forms:
        prefix = f"{canary} unrecorded\n{label}"
        source = f"{prefix}{value};\nprivatecanary"
        start, end = len(prefix), len(prefix) + len(value)
        scanned = scan(source, packs=DEFAULT_PACKS)
        assert [(f.kind, f.start, f.end) for f in scanned.findings] == [
            (kind, start, end)
        ]
        assert scanned.counts == {kind: 1}

        entry = next_entry(
            None,
            run_id=run_id,
            now=START,
            policy_version=POLICY,
            command="scan",
            counts=scanned.counts,
        )
        line = entry_line(entry)
        canaries = [canary, "unrecorded", "privatecanary", value]
        if kind != "EMAIL":
            canaries.append("".join(ch for ch in value if ch.isdecimal()))
        for marker in map(str.encode, canaries):
            if marker not in expected and marker in line:
                pytest.fail("Receipt contains a planted value or source text")
        # Exact bytes reject additional occurrences of a marker even when it
        # coincides with known metadata elsewhere in the expected line.
        if line != expected:
            pytest.fail("Receipt differs from the canonical metadata line")
