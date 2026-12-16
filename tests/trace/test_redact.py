"""SYNTHETIC values generated from seeds for the redact and rehydrate tests."""

from random import Random

import pytest

from caesura_trace.core.models import TOKEN_MAX_LENGTH, Finding, TokenMap
from caesura_trace.core.redact import TokenCollision, TokenMismatch, redact, rehydrate
from tests.trace.test_checksums import make_medicare, make_tfn

TAG = "K7QW2M"
OTHER = "B3XZ5P"


def tok(kind: str, number: int, tag: str = TAG) -> str:
    return f"[{kind}_{number}_{tag}]"


def _finding(kind: str, start: int, end: int) -> Finding:
    return Finding(
        kind=kind, start=start, end=end, basis="format", recognizer="example"
    )


def _parts(*items: tuple[str, str]) -> tuple[str, list[Finding]]:
    text = ""
    findings = []
    for kind, value in items:
        findings.append(_finding(kind, len(text), len(text) + len(value)))
        text += value + "\n"
    return text, findings


def test_tfn_and_medicare_numbering() -> None:
    rng = Random(0)
    first, second, medicare = make_tfn(rng), make_tfn(rng), make_medicare(rng)
    text, findings = _parts(
        ("AU_TFN", first), ("AU_TFN", second), ("AU_MEDICARE", medicare)
    )

    result = redact(text, findings, TAG)

    tokens = [tok("AU_TFN", 1), tok("AU_TFN", 2), tok("AU_MEDICARE", 1)]
    assert result.text.splitlines() == tokens
    assert result.token_map.tag == TAG
    assert result.token_map.tokens == dict(
        zip(tokens, (first, second, medicare), strict=True)
    )
    assert rehydrate(result.text, result.token_map).text == text


def test_number_per_kind_and_reuse_exact_values() -> None:
    first, second, other = (f"synthetic-{seed:x}" for seed in range(3))
    text, findings = _parts(
        ("AU_TFN", first),
        ("AU_MEDICARE", other),
        ("AU_TFN", second),
        ("AU_TFN", first),
        ("AU_MEDICARE", first),
    )

    result = redact(text, findings, TAG)

    assert result.text.splitlines() == [
        tok("AU_TFN", 1),
        tok("AU_MEDICARE", 1),
        tok("AU_TFN", 2),
        tok("AU_TFN", 1),
        tok("AU_MEDICARE", 2),
    ]
    assert result.token_map.tokens == {
        tok("AU_TFN", 1): first,
        tok("AU_TFN", 2): second,
        tok("AU_MEDICARE", 1): other,
        tok("AU_MEDICARE", 2): first,
    }


def test_spelling_is_preserved() -> None:
    digits = "".join(str(seed % 10) for seed in range(9))
    grouped = " ".join(digits[i : i + 3] for i in range(0, len(digits), 3))
    text, findings = _parts(("AU_TFN", grouped), ("AU_TFN", digits))

    result = redact(text, findings, TAG)

    assert result.token_map.tokens == {
        tok("AU_TFN", 1): grouped,
        tok("AU_TFN", 2): digits,
    }
    assert rehydrate(result.text, result.token_map).text == text


@pytest.mark.parametrize("ending", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_collision_error_names_only_the_line(ending: str) -> None:
    token = tok("AU_TFN", 1, OTHER)
    text = ending.join((f"synthetic-{3:x}", token))

    with pytest.raises(TokenCollision) as error:
        redact(text, (), TAG)

    assert str(error.value) == "Token collision on line 2"
    assert token not in repr(error.value)


def test_untagged_brackets_are_plain_text() -> None:
    text = "[AU_TFN_1] and [EMAIL_2] stay as written"
    result = redact(text, (), TAG)
    restored = rehydrate(text, result.token_map)
    assert restored.text == text
    assert restored.unknown_tokens == ()


@pytest.mark.parametrize(
    ("spans", "bad_index"),
    [
        ([(3, 5), (0, 2)], 1),
        ([(0, 3), (2, 4)], 1),
        ([(0, 2), (2, 7)], 1),
        ([(6, 7)], 0),
    ],
    ids=["unsorted", "overlap", "end_past_text", "start_past_text"],
)
def test_invalid_findings_error_names_only_the_index(
    spans: list[tuple[int, int]], bad_index: int
) -> None:
    text = f"syn-{4:x}"
    findings = [_finding("X", *span) for span in spans]

    with pytest.raises(ValueError, match="Invalid finding at index") as error:
        redact(text, findings, TAG)

    assert str(error.value) == f"Invalid finding at index {bad_index}"
    assert text not in repr(error.value)


def test_token_length_limit_applies_in_both_directions() -> None:
    limit = tok("X" * (TOKEN_MAX_LENGTH - 11), 0)
    assert len(limit) == TOKEN_MAX_LENGTH
    too_long = f"[X{limit[1:]}"

    with pytest.raises(TokenCollision):
        redact(limit, (), TAG)

    result = redact(too_long, (), TAG)
    restored = rehydrate(limit + result.text, result.token_map)

    assert result.text == too_long
    assert restored.text == limit + too_long
    assert restored.unknown_tokens == (limit,)
    # Too long to be a token, it still holds the map's tag: checked by hand.
    assert restored.not_restored == 1


def test_max_length_kind_with_digits_and_adjacent_findings() -> None:
    kind = "X1" * 20
    value = f"synthetic-{5:x}"
    text = value * 2
    findings = [_finding(kind, 0, len(value)), _finding(kind, len(value), len(text))]

    result = redact(text, findings, TAG)

    assert result.text == tok(kind, 1) * 2
    assert rehydrate(result.text, result.token_map).text == text


def test_unknown_tokens_are_preserved_in_occurrence_order() -> None:
    value = f"synthetic-{6:x}"
    zero, one, nine = tok("X", 0), tok("X", 1), tok("X", 9)
    text = zero + one + nine + zero + one
    token_map = TokenMap(tag=TAG, tokens={zero: f"synthetic-{0:x}", one: value})

    result = rehydrate(text, token_map)

    assert result.text == f"{zero}{value}{nine}{zero}{value}"
    assert result.restored == 2
    assert result.unknown_tokens == (zero, nine, zero)


def test_tokens_from_another_redaction_are_refused() -> None:
    value = f"synthetic-{9:x}"
    text, findings = _parts(("AU_TFN", value))
    mine = redact(text, findings, TAG)
    theirs = redact(text, findings, OTHER)
    assert mine.text != theirs.text

    for foreign in (theirs.text, mine.text + theirs.text * 2):
        with pytest.raises(TokenMismatch) as error:
            rehydrate(foreign, mine.token_map)
        assert "from another redaction" in str(error.value)
        assert value not in str(error.value)
        assert OTHER not in str(error.value)


def test_edited_text_from_the_same_redaction_is_restored() -> None:
    first, second = (f"synthetic-{seed:x}" for seed in (10, 11))
    text, findings = _parts(("AU_TFN", first), ("EMAIL", second))
    result = redact(text, findings, TAG)
    lines = result.text.splitlines()
    edited = f"Reply about {lines[1]}, then {lines[0]} twice: {lines[0]}"

    restored = rehydrate(edited, result.token_map)

    assert restored.text == f"Reply about {second}, then {first} twice: {first}"
    assert restored.restored == 3


def test_result_displays_hide_values() -> None:
    text, findings = _parts(("X", f"synthetic-{7:x}"))
    unmasked = f"synthetic-{8:x}"
    result = redact(text + unmasked, findings, TAG)
    restored = rehydrate(result.text, result.token_map)

    for item in (result, result.token_map, restored):
        assert text.strip() not in repr(item)
        assert text.strip() not in str(item)
        assert unmasked not in repr(item)
        assert unmasked not in str(item)


def test_unknown_token_display_hides_supplied_map_original() -> None:
    known, original = tok("X", 1), tok("X", 2)
    result = rehydrate(known + original, TokenMap(tag=TAG, tokens={known: original}))

    assert result.text == original * 2
    assert result.restored == 1
    assert result.unknown_tokens == (original,)
    assert original not in repr(result)
    assert original not in str(result)
