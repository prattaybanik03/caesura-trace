"""SYNTHETIC values from seeds: tokens a reply wrote in another case or escaped."""

from collections.abc import Callable
from itertools import product

import pytest
from pydantic import ValidationError

from caesura_trace.core.models import Rehydration, TokenMap
from caesura_trace.core.redact import (
    TokenCollision,
    TokenMismatch,
    redact,
    rehydrate,
    token_spans,
)

TAG = "K7QW2M"
OTHER = "B3XZ5P"
Write = Callable[[str], str]


def tok(kind: str, number: int, tag: str = TAG) -> str:
    return f"[{kind}_{number}_{tag}]"


def value(seed: int) -> str:
    return f"synthetic-{seed:x}"


def escaped(token: str, brackets: bool = True, underscores: bool = True) -> str:
    """Write a token the way Markdown escapes it."""
    if underscores:
        token = token.replace("_", "\\_")
    if brackets:
        token = f"\\[{token[1:-1]}\\]"
    return token


def one_map(tag: str = TAG) -> tuple[str, str, TokenMap]:
    token, original = tok("AU_TFN", 1, tag), value(1)
    return token, original, TokenMap(tag=tag, tokens={token: original})


def counts(result: Rehydration) -> tuple[int, int, int]:
    return result.restored, result.rewritten, result.not_restored


@pytest.mark.parametrize(
    "write",
    [str.lower, str.title, lambda t: t[:4].lower() + t[4:], str.swapcase],
    ids=["lower", "title", "kind_part_lower", "swapped"],
)
def test_a_token_in_another_case_is_restored(write: Write) -> None:
    token, original, token_map = one_map()
    written = write(token)
    assert written != token

    result = rehydrate(f"see {written} here", token_map)

    assert result.text == f"see {original} here"
    assert counts(result) == (1, 1, 0)
    assert result.unknown_tokens == ()


ESCAPES = [c for c in product((False, True), repeat=3) if c[1] or c[2]]


@pytest.mark.parametrize(
    ("opening", "closing", "underscores"),
    ESCAPES,
    ids=["-".join("ny"[flag] for flag in c) for c in ESCAPES],
)
def test_a_token_with_markdown_escapes_is_restored(
    opening: bool, closing: bool, underscores: bool
) -> None:
    token, original, token_map = one_map()
    written = escaped(token, brackets=False, underscores=underscores)
    if opening:
        written = "\\" + written
    if closing:
        written = written[:-1] + "\\]"

    result = rehydrate(f"*{written}*", token_map)

    assert result.text == f"*{original}*"
    assert counts(result) == (1, 1, 0)


def test_a_backslash_before_an_exact_token_is_kept() -> None:
    token, original, token_map = one_map()

    result = rehydrate(f"a\\{token}", token_map)

    assert result.text == f"a\\{original}"
    assert counts(result) == (1, 0, 0)


def test_mixed_forms_are_restored_and_counted_apart() -> None:
    tfn, email = tok("AU_TFN", 1), tok("EMAIL", 1)
    token_map = TokenMap(tag=TAG, tokens={tfn: value(2), email: value(3)})
    forms = [tfn, tfn.lower(), escaped(email), escaped(email.lower()), email]

    result = rehydrate("\n".join(forms), token_map)

    assert result.text.splitlines() == [value(2)] * 2 + [value(3)] * 3
    assert counts(result) == (5, 3, 0)


@pytest.mark.parametrize(
    "write",
    [
        lambda t: t[:-1],
        lambda t: t[1:],
        lambda t: t.replace("_1_", "_7_").lower(),
        lambda t: escaped(t.replace("_1_", "_0_")),
        lambda t: t[:12] + "\n" + t[12:],
        lambda t: t[:-3] + " " + t[-3:],
        lambda t: t.replace("_", " "),
        lambda t: t.replace("_", "-"),
        lambda t: t[1:-1].replace("_", ".").lower(),
        lambda t: t.replace("_", "-")[:-1] + ".",
    ],
    ids=[
        "no_closing_bracket",
        "no_opening_bracket",
        "changed_number_lower",
        "number_zero_escaped",
        "split_in_tag",
        "space_in_tag",
        "spaces_for_underscores",
        "hyphens_for_underscores",
        "dots_for_underscores",
        "hyphens_no_closing_bracket",
    ],
)
def test_other_rewrites_are_left_as_written_and_counted(write: Write) -> None:
    token, original, token_map = one_map()
    written = write(token)

    result = rehydrate(f"{token} then {written}.", token_map)

    assert result.text == f"{original} then {written}."
    assert counts(result) == (1, 0, 1)
    assert result.unknown_tokens == ()


def test_each_leftover_is_counted_once() -> None:
    token, _, token_map = one_map()
    leftovers = [token[:-1], token.lower()[1:], token[:10] + "\n" + token[10:]]
    text = " and ".join(leftovers)

    result = rehydrate(text, token_map)

    assert result.text == text
    assert counts(result) == (0, 0, 3)


def test_the_tag_as_an_ordinary_word_is_not_counted() -> None:
    _, _, token_map = one_map("STRONG")
    text = "a strong reply. STRONG words, s t r o n g; strongly [strong]"

    result = rehydrate(text, token_map)

    assert result.text == text
    assert counts(result) == (0, 0, 0)


@pytest.mark.parametrize(
    "write",
    [str.lower, escaped, lambda t: escaped(t.lower()), lambda t: "\\" + t],
    ids=["lower", "escaped", "escaped_lower", "escaped_opening"],
)
def test_a_rewritten_token_from_another_redaction_is_refused(write: Write) -> None:
    token, original, token_map = one_map()
    foreign = write(tok("AU_TFN", 1, OTHER))

    for text in (foreign, f"{token} {foreign}"):
        with pytest.raises(TokenMismatch) as error:
            rehydrate(text, token_map)
        assert str(error.value) == "1 token is from another redaction"
        assert original not in repr(error.value)
        assert OTHER not in str(error.value)


LOOK_ALIKES = ["[row_1_column]", "[Step_2_Upload]", "\\[test\\_3\\_result\\]"]


@pytest.mark.parametrize("word", LOOK_ALIKES, ids=["lower", "title", "escaped"])
def test_bracketed_words_that_only_look_like_tokens_round_trip(word: str) -> None:
    text = f"see data{word} here"
    result = redact(text, (), TAG)
    assert rehydrate(result.text, result.token_map).text == text

    token, original, token_map = one_map()
    restored = rehydrate(f"{token} {word}", token_map)

    assert restored.text == f"{original} {word}"
    assert counts(restored) == (1, 0, 0)
    assert restored.unknown_tokens == ()


def test_a_rewritten_token_of_a_known_kind_is_refused_when_not_in_the_map() -> None:
    token, original, token_map = one_map()
    foreign = tok("EMAIL", 1, OTHER).lower()
    text = f"{token} {foreign}"

    with pytest.raises(TokenMismatch, match="^1 token is from another redaction$"):
        rehydrate(text, token_map, kinds=("AU_TFN", "EMAIL"))
    assert rehydrate(text, token_map).text == f"{original} {foreign}"


def test_text_without_tokens_is_unchanged() -> None:
    _, _, token_map = one_map()
    text = f"no tokens here [AU_TFN_1] {value(4)} [x] \\_ \\[ \\]"

    result = rehydrate(text, token_map)

    assert result.text == text
    assert counts(result) == (0, 0, 0)
    assert result.unknown_tokens == ()


def test_exact_unknown_tokens_are_still_reported_by_themselves() -> None:
    token, original, token_map = one_map()
    unknown = tok("AU_TFN", 9)

    result = rehydrate(f"{token} {unknown}", token_map)

    assert result.text == f"{original} {unknown}"
    assert result.unknown_tokens == (unknown,)
    assert counts(result) == (1, 0, 0)


def test_token_spans_give_each_token_in_its_exact_form() -> None:
    token = tok("AU_TFN", 1)
    text = f"{token} {escaped(token.lower())} {tok('X', 2, OTHER)}"

    spans = list(token_spans(text))

    assert [found for _, _, found in spans] == [token, token, tok("X", 2, OTHER)]
    assert [text[start:end] for start, end, _ in spans] == text.split()


def test_rehydration_counts_are_consistent() -> None:
    with pytest.raises(ValidationError):
        Rehydration(text="", restored=1, rewritten=2, unknown_tokens=())
    with pytest.raises(ValidationError):
        Rehydration(text="", restored=0, not_restored=-1, unknown_tokens=())
    plain = Rehydration(text="", restored=0, unknown_tokens=())
    assert (plain.rewritten, plain.not_restored) == (0, 0)


KNOWN = ("AU_TFN", "EMAIL")
REWRITES: dict[str, Write] = {
    "lower": str.lower,
    "title": str.title,
    "escaped": escaped,
    "escaped-lower": lambda t: escaped(t.lower()),
}


@pytest.mark.parametrize("kind", KNOWN)
@pytest.mark.parametrize("number", [0, 1], ids=["number-zero", "number-one"])
@pytest.mark.parametrize("write", REWRITES.values(), ids=REWRITES.keys())
def test_redact_refuses_a_rewritten_token_of_a_known_kind(
    kind: str, number: int, write: Write
) -> None:
    """What rehydrate would refuse as another redaction's, redact refuses first."""
    written = write(tok(kind, number, OTHER))
    text = f"{value(number)}\n{written}\n"
    with pytest.raises(TokenMismatch):
        rehydrate(text, TokenMap(tag=TAG, tokens={}), KNOWN)

    with pytest.raises(TokenCollision) as error:
        redact(text, (), TAG, KNOWN)

    assert str(error.value) == "Token collision on line 2"


@pytest.mark.parametrize("write", REWRITES.values(), ids=REWRITES.keys())
def test_redact_refuses_a_rewritten_token_with_its_own_tag(write: Write) -> None:
    text = f"{value(3)}\n{write(tok('ROW', 1))}\n"
    with pytest.raises(TokenCollision, match="line 2"):
        redact(text, (), TAG)


@pytest.mark.parametrize("write", REWRITES.values(), ids=REWRITES.keys())
def test_a_rewritten_token_of_an_unknown_kind_round_trips(write: Write) -> None:
    text = f"{value(4)}\n{write(tok('ROW', 1, OTHER))}\n"
    result = redact(text, (), TAG, KNOWN)
    assert rehydrate(result.text, result.token_map, KNOWN).text == text
