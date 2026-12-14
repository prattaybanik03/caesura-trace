"""SYNTHETIC values generated from seeds for the redact and rehydrate tests."""

from random import Random

import pytest

from caesura_trace.core.models import TOKEN_MAX_LENGTH, Finding, TokenMap
from caesura_trace.core.redact import TokenCollision, redact, rehydrate
from tests.trace.test_checksums import make_medicare, make_tfn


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

    result = redact(text, findings)

    assert result.text.splitlines() == ["[AU_TFN_1]", "[AU_TFN_2]", "[AU_MEDICARE_1]"]
    assert result.token_map.tokens == {
        "[AU_TFN_1]": first,
        "[AU_TFN_2]": second,
        "[AU_MEDICARE_1]": medicare,
    }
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

    result = redact(text, findings)

    assert result.text.splitlines() == [
        "[AU_TFN_1]",
        "[AU_MEDICARE_1]",
        "[AU_TFN_2]",
        "[AU_TFN_1]",
        "[AU_MEDICARE_2]",
    ]
    assert result.token_map.tokens == {
        "[AU_TFN_1]": first,
        "[AU_TFN_2]": second,
        "[AU_MEDICARE_1]": other,
        "[AU_MEDICARE_2]": first,
    }


def test_spelling_is_preserved() -> None:
    digits = "".join(str(seed % 10) for seed in range(9))
    grouped = " ".join(digits[i : i + 3] for i in range(0, len(digits), 3))
    text, findings = _parts(("AU_TFN", grouped), ("AU_TFN", digits))

    result = redact(text, findings)

    assert result.token_map.tokens == {"[AU_TFN_1]": grouped, "[AU_TFN_2]": digits}
    assert rehydrate(result.text, result.token_map).text == text


@pytest.mark.parametrize("ending", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_collision_error_names_only_the_line(ending: str) -> None:
    text = ending.join((f"synthetic-{3:x}", "[AU_TFN_1]"))

    with pytest.raises(TokenCollision) as error:
        redact(text, ())

    assert str(error.value) == "Token collision on line 2"
    assert "[AU_TFN_1]" not in repr(error.value)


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
        redact(text, findings)

    assert str(error.value) == f"Invalid finding at index {bad_index}"
    assert text not in repr(error.value)


def test_token_length_limit_applies_in_both_directions() -> None:
    limit = f"[{'X' * (TOKEN_MAX_LENGTH - 4)}_0]"
    too_long = f"[X{limit[1:]}"

    with pytest.raises(TokenCollision):
        redact(limit, ())

    result = redact(too_long, ())
    restored = rehydrate(limit + result.text, result.token_map)

    assert result.text == too_long
    assert restored.text == limit + too_long
    assert restored.unknown_tokens == (limit,)


def test_max_length_kind_with_digits_and_adjacent_findings() -> None:
    kind = "X1" * 20
    value = f"synthetic-{5:x}"
    text = value * 2
    findings = [_finding(kind, 0, len(value)), _finding(kind, len(value), len(text))]
    token = f"[{kind}_1]"

    result = redact(text, findings)

    assert result.text == token * 2
    assert rehydrate(result.text, result.token_map).text == text


def test_unknown_tokens_are_preserved_in_occurrence_order() -> None:
    value = f"synthetic-{6:x}"
    text = "[X_0][X_1][X_9][X_0][X_1]"
    token_map = TokenMap(tokens={"[X_0]": f"synthetic-{0:x}", "[X_1]": value})

    result = rehydrate(text, token_map)

    assert result.text == f"[X_0]{value}[X_9][X_0]{value}"
    assert result.restored == 2
    assert result.unknown_tokens == ("[X_0]", "[X_9]", "[X_0]")


def test_result_displays_hide_values() -> None:
    text, findings = _parts(("X", f"synthetic-{7:x}"))
    unmasked = f"synthetic-{8:x}"
    result = redact(text + unmasked, findings)
    restored = rehydrate(result.text, result.token_map)

    for item in (result, result.token_map, restored):
        assert text.strip() not in repr(item)
        assert text.strip() not in str(item)
        assert unmasked not in repr(item)
        assert unmasked not in str(item)


def test_unknown_token_display_hides_supplied_map_original() -> None:
    known, original = (f"[X_{seed}]" for seed in range(1, 3))
    result = rehydrate(known + original, TokenMap(tokens={known: original}))

    assert result.text == original * 2
    assert result.restored == 1
    assert result.unknown_tokens == (original,)
    assert original not in repr(result)
    assert original not in str(result)
