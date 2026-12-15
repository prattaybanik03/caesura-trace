"""Validation errors are shown only through safe_errors, which repeats no input.

SYNTHETIC: every value here is drawn from a seeded generator.
"""

from __future__ import annotations

import json
import random
from collections.abc import Callable

import pytest
from pydantic import ValidationError

from caesura_trace.core.errors import safe_errors
from caesura_trace.core.models import ReceiptEntry, ScanResult, TokenMap

RNG = random.Random(17)
TAG = "K7QW2M"


def secret() -> str:
    return "".join(RNG.choice("0123456789") for _ in range(9))


def lower_secret() -> str:
    return "x" + secret()


CASES: list[tuple[Callable[[str], object], str]] = [
    (
        lambda v: TokenMap.model_validate({"tag": TAG, "tokens": {v: "x"}}),
        "tokens.<key>.[key]",
    ),
    (lambda v: TokenMap.model_validate({"tag": TAG, "tokens": {}, v: 1}), "<key>"),
    (
        lambda v: ReceiptEntry.model_validate_json(json.dumps({"counts": {v: 1}})),
        "counts.<key>.[key]",
    ),
    (lambda v: ReceiptEntry.model_validate({"run_id": v}), "run_id"),
    (lambda v: ReceiptEntry.model_validate_json(json.dumps({v: 1})), "<key>"),
]


@pytest.mark.parametrize(
    ("build", "where"),
    CASES,
    ids=["token-key", "extra-field", "count-key", "run-id-value", "receipt-extra"],
)
def test_safe_errors_repeat_no_input(
    build: Callable[[str], object], where: str
) -> None:
    value = lower_secret()
    with pytest.raises(ValidationError) as caught:
        build(value)
    lines = safe_errors(caught.value)
    assert lines != []
    assert all(value not in line for line in lines)
    assert any(f": {where}: " in line for line in lines)


def test_str_of_the_error_does_leak_a_key() -> None:
    # Why safe_errors exists: Pydantic names a bad key in the error location,
    # and hide_input_in_errors does not hide a location.
    value = lower_secret()
    with pytest.raises(ValidationError) as caught:
        TokenMap.model_validate({"tag": TAG, "tokens": {value: "x"}})
    assert value in str(caught.value)


def test_a_line_names_the_model_the_place_and_the_error_type() -> None:
    with pytest.raises(ValidationError) as caught:
        ReceiptEntry.model_validate({"seq": "1"})
    lines = safe_errors(caught.value)
    assert "ReceiptEntry: seq: int_type" in lines
    assert "ReceiptEntry: run_id: missing" in lines


def test_strict_models_still_hide_input() -> None:
    value = lower_secret()
    with pytest.raises(ValidationError) as caught:
        ReceiptEntry.model_validate({"run_id": value})
    assert value not in str(caught.value)


def test_an_int_dict_key_is_hidden() -> None:
    value = int(secret())
    with pytest.raises(ValidationError) as caught:
        ScanResult.model_validate({"findings": (), "counts": {value: 1}})
    lines = safe_errors(caught.value)
    assert all(str(value) not in line for line in lines)
    assert "ScanResult: counts.<key>.[key]: string_type" in lines


def test_a_small_list_index_is_kept() -> None:
    bad = {"kind": "AU_TFN", "start": 4, "end": 1, "basis": "x", "recognizer": "t"}
    with pytest.raises(ValidationError) as caught:
        ScanResult.model_validate({"findings": [bad], "counts": {}})
    assert any(
        line.startswith("ScanResult: findings.0.") for line in safe_errors(caught.value)
    )
