"""The shared models: fields, defaults and the patterns they refuse.

SYNTHETIC: the values placed in a token map are drawn from a seeded generator.
"""

from __future__ import annotations

import random
import re
from typing import Any, get_args

import pytest
from pydantic import ValidationError

from caesura_trace.core.models import (
    KNOWN_COMMANDS,
    RECEIPT_FORMAT_VERSION,
    TOKEN_BODY,
    TOKEN_MAX_LENGTH,
    TOKEN_PATTERN,
    Finding,
    ReceiptEntry,
    Redaction,
    Rehydration,
    ScanResult,
    Token,
    TokenMap,
    VerifyResult,
    token_parts,
)

RNG = random.Random(11)


def secret() -> str:
    return "".join(RNG.choice("0123456789") for _ in range(9))


def finding(**changes: Any) -> Finding:
    fields: dict[str, Any] = {
        "kind": "AU_TFN",
        "start": 4,
        "end": 13,
        "basis": "checksum",
        "recognizer": "tfn",
    }
    return Finding.model_validate(fields | changes)


def entry(**changes: Any) -> ReceiptEntry:
    fields: dict[str, Any] = {
        "format_version": RECEIPT_FORMAT_VERSION,
        "seq": 0,
        "run_id": "a" * 32,
        "timestamp": "2026-01-01T00:00:00Z",
        "policy_version": "trace-0.1+AU-1+COMMON-1",
        "command": "scan",
        "counts": {"AU_TFN": 1},
        "prev_hash": "0" * 64,
        "entry_hash": "b" * 64,
    }
    return ReceiptEntry.model_validate(fields | changes)


def test_a_valid_finding_parses() -> None:
    assert finding().end - finding().start == 9


@pytest.mark.parametrize(("start", "end"), [(5, 5), (6, 5)], ids=["equal", "before"])
def test_finding_refuses_end_not_after_start(start: int, end: int) -> None:
    with pytest.raises(ValidationError):
        finding(start=start, end=end)


def test_finding_has_no_field_that_could_hold_a_value() -> None:
    assert set(Finding.model_fields) == {
        "kind",
        "start",
        "end",
        "basis",
        "recognizer",
    }
    with pytest.raises(ValidationError):
        finding(value=secret())


def test_token_map_repr_shows_no_value() -> None:
    value = secret()
    token_map = TokenMap(tag="K7QW2M", tokens={"[AU_TFN_1_K7QW2M]": value})
    assert token_map.tokens["[AU_TFN_1_K7QW2M]"] == value
    assert value not in repr(token_map)
    assert value not in str(token_map)


def test_rehydration_repr_shows_no_restored_text() -> None:
    value = secret()
    result = Rehydration(text=f"TFN {value}", restored=1, unknown_tokens=())
    assert value not in repr(result)


def test_receipt_entry_has_exactly_the_receipt_fields() -> None:
    assert list(ReceiptEntry.model_fields) == [
        "format_version",
        "seq",
        "run_id",
        "timestamp",
        "policy_version",
        "command",
        "counts",
        "prev_hash",
        "entry_hash",
        "sig",
    ]


def test_receipt_sig_defaults_to_none() -> None:
    assert entry().sig is None


@pytest.mark.parametrize(
    "key",
    ["au_tfn", "AU TFN", "1AU", "AU__TFN", "AU_", "_AU", "A" * 41, ""],
    ids=[
        "lower",
        "space",
        "leading-digit",
        "double-underscore",
        "trailing",
        "leading",
        "too-long",
        "empty",
    ],
)
def test_a_bad_kind_key_is_refused(key: str) -> None:
    with pytest.raises(ValidationError):
        finding(kind=key)
    with pytest.raises(ValidationError):
        entry(counts={key: 1})


@pytest.mark.parametrize(
    "key", ["AU_TFN", "EMAIL", "ZZ_TEST", "AU_MEDICARE"], ids=lambda key: key
)
def test_a_good_kind_key_parses(key: str) -> None:
    assert finding(kind=key).kind == key
    assert entry(counts={key: 2}).counts == {key: 2}


@pytest.mark.parametrize(
    "name",
    ["Scan", "sc an", "1scan", "-scan", "scan_all", "a" * 33, ""],
    ids=[
        "upper",
        "space",
        "leading-digit",
        "leading-hyphen",
        "underscore",
        "too-long",
        "empty",
    ],
)
def test_a_bad_command_name_is_refused(name: str) -> None:
    with pytest.raises(ValidationError):
        entry(command=name)


def test_an_unknown_command_name_still_parses() -> None:
    assert entry(command="future-command").command not in KNOWN_COMMANDS


def test_known_commands_and_format_version() -> None:
    assert {"scan", "redact", "rehydrate", "demo"} == KNOWN_COMMANDS
    assert RECEIPT_FORMAT_VERSION == 1


@pytest.mark.parametrize(
    "changes",
    [{"format_version": 0}, {"seq": -1}],
    ids=["format-version-zero", "negative-seq"],
)
def test_receipt_entry_refuses_out_of_range_numbers(changes: dict[str, int]) -> None:
    with pytest.raises(ValidationError):
        entry(**changes)


def test_models_are_frozen_and_refuse_extra_fields() -> None:
    model = entry()
    with pytest.raises(ValidationError):
        model.__setattr__("seq", 1)
    assert model.seq == 0
    with pytest.raises(ValidationError):
        entry(extra="x")


def test_verify_result_unknown_defaults_to_empty() -> None:
    result = VerifyResult(ok=True, entries=1, first_bad_line=None, reason=None)
    assert result.unknown == ()


@pytest.mark.parametrize(
    "build",
    [
        lambda v: Redaction.model_validate(
            {"token_map": {"tag": "K7QW2M", "tokens": {"[AU_TFN_1_K7QW2M]": v}}}
        ),
        lambda v: TokenMap.model_validate(
            {"tag": "K7QW2M", "tokens": {"[AU_TFN_1_K7QW2M]": int(v)}}
        ),
        lambda v: TokenMap.model_validate({"tag": "K7QW2M", "tokens": {}, "extra": v}),
    ],
    ids=["missing-field", "wrong-type", "extra-field"],
)
def test_a_validation_error_never_shows_the_input(build: Any) -> None:
    value = secret()
    with pytest.raises(ValidationError) as caught:
        build(value)
    assert value not in str(caught.value)
    assert value not in repr(caught.value)


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("run_id", "SEEDED"),
        ("run_id", "A" * 32),
        ("prev_hash", "0" * 63),
        ("entry_hash", "g" * 64),
        ("timestamp", "2026-01-01T00:00:00"),
        ("timestamp", "2026-01-01 00:00:00Z"),
        ("policy_version", "trace-0.1"),
        ("policy_version", "trace-0.1+au-1"),
        ("sig", ""),
    ],
    ids=[
        "run-id-value",
        "run-id-upper",
        "prev-hash-short",
        "entry-hash-not-hex",
        "timestamp-no-z",
        "timestamp-space",
        "policy-no-pack",
        "policy-lower-pack",
        "sig-empty",
    ],
)
def test_receipt_free_text_fields_take_only_their_shape(field: str, bad: str) -> None:
    value = secret() if bad == "SEEDED" else bad
    with pytest.raises(ValidationError):
        entry(**{field: value})


@pytest.mark.parametrize(
    "changes",
    [{"seq": "1"}, {"format_version": True}, {"counts": {"AU_TFN": "1"}}],
    ids=["seq-as-string", "format-version-as-bool", "count-as-string"],
)
def test_receipt_entry_refuses_coerced_types(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        entry(**changes)


def test_a_receipt_line_parses_from_json_in_strict_mode() -> None:
    line = entry().model_dump_json()
    assert ReceiptEntry.model_validate_json(line) == entry()


def test_counts_are_above_zero() -> None:
    with pytest.raises(ValidationError):
        entry(counts={"AU_TFN": 0})
    with pytest.raises(ValidationError):
        ScanResult(findings=(), counts={"AU_TFN": 0})


@pytest.mark.parametrize(
    "name",
    ["tfn x", "1tfn", "TFN", "a" * 33, ""],
    ids=["space", "leading-digit", "upper", "too-long", "empty"],
)
def test_a_bad_recognizer_name_is_refused(name: str) -> None:
    with pytest.raises(ValidationError):
        finding(recognizer=name)


def test_verify_result_fields_hold_no_value() -> None:
    value = secret()
    with pytest.raises(ValidationError):
        VerifyResult(
            ok=False, entries=1, first_bad_line=1, reason=None, unknown=(value,)
        )
    with pytest.raises(ValidationError):
        VerifyResult(ok=False, entries=1, first_bad_line=1, reason="x" * 201)
    with pytest.raises(ValidationError):
        VerifyResult(ok=False, entries=1, first_bad_line=0, reason=None)
    known = ("AU_X", "future-command", "sig", "format_version")
    result = VerifyResult(
        ok=True, entries=1, first_bad_line=None, reason=None, unknown=known
    )
    assert result.unknown == known


def test_token_shapes_are_enforced() -> None:
    value = secret()
    with pytest.raises(ValidationError):
        TokenMap(tag="K7QW2M", tokens={value: "x"})
    with pytest.raises(ValidationError):
        TokenMap(tag="K7QW2M", tokens={"[AU_TFN_1_B3XZ5P]": "x"})
    with pytest.raises(ValidationError):
        TokenMap(tag="K7QW21", tokens={})
    with pytest.raises(ValidationError):
        Rehydration(text="", restored=0, unknown_tokens=(value,))
    with pytest.raises(ValidationError):
        Rehydration(text="", restored=-1, unknown_tokens=())
    assert (
        Rehydration(
            text="", restored=0, unknown_tokens=("[ZZ_TEST_3_K7QW2M]",)
        ).restored
        == 0
    )


def test_redaction_repr_shows_no_text() -> None:
    value = secret()
    empty = TokenMap(tag="K7QW2M", tokens={})
    redaction = Redaction(text=f"missed {value}", token_map=empty)
    assert value not in repr(redaction)


def test_the_token_pattern_is_shared_with_the_token_type() -> None:
    constraint = next(m for m in get_args(Token)[1:] if hasattr(m, "pattern"))
    assert constraint.pattern is TOKEN_PATTERN
    assert f"^{TOKEN_BODY}$" == TOKEN_PATTERN
    text = "see [AU_TFN_1_K7QW2M] and [EMAIL_2_K7QW2M], not [x_3_K7QW2M] or [X_1]"
    found = re.findall(TOKEN_BODY, text)
    assert found == ["[AU_TFN_1_K7QW2M]", "[EMAIL_2_K7QW2M]"]
    assert re.fullmatch(TOKEN_PATTERN, "[AU_TFN_1_K7QW2M]")
    assert not re.fullmatch(TOKEN_PATTERN, "[au_tfn_1_K7QW2M]")
    assert not re.fullmatch(TOKEN_PATTERN, "[AU_TFN_1_K7QW21]")
    assert token_parts("[X_1_2_K7QW2M]") == ("X_1", 2, "K7QW2M")
    too_long = "[" + "A" * TOKEN_MAX_LENGTH + "_1_K7QW2M]"
    with pytest.raises(ValidationError):
        Rehydration(text="", restored=0, unknown_tokens=(too_long,))
