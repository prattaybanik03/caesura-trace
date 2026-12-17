"""SYNTHETIC: seeded identifiers written with Unicode digits, dashes and spaces.

Each value is found as if written in ASCII, at offsets into the text as given,
and a redaction of such text restores it byte for byte. IDs name kinds and
character classes only.
"""

import random
import time

import pytest
from hypothesis import given
from hypothesis import strategies as st

from caesura_trace.core.redact import redact, rehydrate
from caesura_trace.core.scan import scan
from caesura_trace.packs import DEFAULT_PACKS
from tests.trace.test_checksums import make_abn, make_acn, make_tfn
from tests.trace.test_overlaps import FakeNer, candidate
from tests.trace.test_recognizers import KINDS, grouped, written_forms


def digits_in(zero: int) -> dict[int, str]:
    return {ord("0") + d: chr(zero + d) for d in range(10)}


DIGITS = {
    "fullwidth": digits_in(0xFF10),
    "arabic-indic": digits_in(0x0660),
    "devanagari": digits_in(0x0966),
    "math-bold": digits_in(0x1D7CE),
}
DASHES = {
    "hyphen": "\u2010",
    "non-breaking-hyphen": "\u2011",
    "figure-dash": "\u2012",
    "en-dash": "\u2013",
    "em-dash": "\u2014",
    "horizontal-bar": "\u2015",
    "minus": "\u2212",
    "small-em-dash": "\ufe58",
    "small-hyphen-minus": "\ufe63",
    "fullwidth-hyphen-minus": "\uff0d",
}
SPACES = {f"space-u{code:04x}": chr(code) for code in range(0x2000, 0x200B)}
SPACES |= {
    "medium-math-space": "\u205f",
    "ideographic-space": "\u3000",
    "no-break-space": "\u00a0",
    "narrow-no-break-space": "\u202f",
}
ZERO_WIDTH = {
    "zero-width-space": "\u200b",
    "zero-width-non-joiner": "\u200c",
    "zero-width-joiner": "\u200d",
    "word-joiner": "\u2060",
    "byte-order-mark": "\ufeff",
}


def forms(kind: str) -> list[tuple[str, str]]:
    """Every written form of a kind from two seeds, hyphenated ones added."""
    found = [form for seed in (7, 8) for form in written_forms(seed)[kind]]
    rng = random.Random(9)
    extra = {
        "AU_ABN": ("", grouped(make_abn(rng), 2, 3, 3, 3, sep="-")),
        "AU_ACN": ("ACN: ", grouped(make_acn(rng), 3, 3, 3, sep="-")),
        "AU_PHONE": ("", grouped(f"04{rng.randrange(10**8):08d}", 4, 3, 3, sep="-")),
    }
    return found + ([extra[kind]] if kind in extra else [])


def findings(text: str) -> list[tuple[str, int, int, str]]:
    return [
        (f.kind, f.start, f.end, f.basis)
        for f in scan(text, packs=DEFAULT_PACKS).findings
    ]


def assert_found_as_ascii(label: str, value: str, written: str) -> None:
    """The written value is found where its ASCII spelling is, and as it is."""
    prefix = f"(\u00e9) {label}"
    start = len(prefix)
    ascii_found = findings(f"{prefix}{value}; done")
    assert [(s, e) for _, s, e, _ in ascii_found] == [(start, start + len(value))]
    kind, _, _, basis = ascii_found[0]
    end = start + len(written)
    assert findings(f"{prefix}{written}; done") == [(kind, start, end, basis)]


def _check_kind(kind: str, sep: str, replacement: str) -> None:
    applicable = [(label, value) for label, value in forms(kind) if sep in value]
    assert applicable, "the kind has a form with this separator"
    for label, value in applicable:
        assert_found_as_ascii(label, value, value.replace(sep, replacement))


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("digits", DIGITS.values(), ids=DIGITS.keys())
def test_other_decimal_digits(kind: str, digits: dict[int, str]) -> None:
    for label, value in forms(kind):
        assert_found_as_ascii(label, value, value.translate(digits))


def test_digits_may_mix_scripts() -> None:
    rng = random.Random(10)
    families = list(DIGITS.values())
    for kind in KINDS:
        for label, value in forms(kind):
            mixed = "".join(ch.translate(rng.choice(families)) for ch in value)
            assert_found_as_ascii(label, value, mixed)


DASH_KINDS = ["AU_TFN", "AU_ABN", "AU_ACN", "AU_MEDICARE", "AU_BSB", "AU_PHONE", "DOB"]


@pytest.mark.parametrize("kind", DASH_KINDS)
@pytest.mark.parametrize("dash", DASHES.values(), ids=DASHES.keys())
def test_unicode_dashes_separate_groups(kind: str, dash: str) -> None:
    _check_kind(kind, "-", dash)


SPACE_KINDS = [kind for kind in KINDS if kind != "EMAIL"]


@pytest.mark.parametrize("kind", SPACE_KINDS)
@pytest.mark.parametrize("space", SPACES.values(), ids=SPACES.keys())
def test_unicode_spaces_separate_groups(kind: str, space: str) -> None:
    _check_kind(kind, " ", space)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("mark", ZERO_WIDTH.values(), ids=ZERO_WIDTH.keys())
def test_zero_width_characters_inside_a_value(kind: str, mark: str) -> None:
    for label, value in forms(kind):
        for cut in range(1, len(value)):
            assert_found_as_ascii(label, value, value[:cut] + mark + value[cut:])
        assert_found_as_ascii(label, value, mark.join(value))


# Thai and Chinese use a zero-width space between words.
EDGES = {
    "word-before": "note word{mark}{value} end",
    "word-after": "note {value}{mark}word end",
    "thai-around": "\u0e42\u0e17\u0e23{mark}{value}{mark}\u0e04\u0e23\u0e31\u0e1a",
    "cjk-around": "\u7535\u8bdd{mark}{value}{mark}\u8c22\u8c22",
    "label-before": "{label}{mark}{value} end",
}


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("edge", EDGES.values(), ids=EDGES.keys())
@pytest.mark.parametrize("mark", ZERO_WIDTH.values(), ids=ZERO_WIDTH.keys())
def test_a_zero_width_character_at_a_value_edge_separates_it(
    kind: str, edge: str, mark: str
) -> None:
    """At a value's edge the character parts it from its neighbour, as a space.

    An address can also be read across it, word and all, as it could be with
    the character inside the address: that span covers the address.
    """
    for label, value in forms(kind):
        text = edge.format(label=label.rstrip(": "), value=value, mark=mark)
        spaced = findings(text.replace(mark, " "))
        if kind != "EMAIL":
            assert findings(text) == spaced
            continue
        assert spaced
        assert all(
            any(
                (found, begin <= start, stop <= end) == (want, True, True)
                for found, begin, end, _ in findings(text)
            )
            for want, start, stop, _ in spaced
        )


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("mark", ZERO_WIDTH.values(), ids=ZERO_WIDTH.keys())
def test_a_value_before_a_zero_width_character_and_a_digit_is_masked(
    kind: str, mark: str
) -> None:
    for label, value in forms(kind):
        text = f"x {label}{value}{mark}7 y"
        start = text.index(value)
        assert any(
            found == kind and begin <= start and start + len(value) <= end
            for found, begin, end, _ in findings(text)
        )


SIGNS = {
    "fullwidth-plus": ("+", "\uff0b"),
    "fullwidth-solidus": ("/", "\uff0f"),
    "fullwidth-commercial-at": ("@", "\uff20"),
}


@pytest.mark.parametrize("sign", SIGNS.values(), ids=SIGNS.keys())
def test_fullwidth_signs_read_as_ascii(sign: tuple[str, str]) -> None:
    ascii_sign, wide = sign
    applicable = [
        (label, value)
        for kind in KINDS
        for label, value in forms(kind)
        if ascii_sign in value
    ]
    assert applicable, "some form holds the sign"
    for label, value in applicable:
        assert_found_as_ascii(label, value, value.replace(ascii_sign, wide))


def test_a_label_may_use_unicode_spaces_and_dashes() -> None:
    value = make_tfn(random.Random(11))
    for label in ("Tax\u3000file\u2011number:\u2003", "TFN\u2013"):
        assert_found_as_ascii(label, value, value)


def kinds_at(text: str) -> list[tuple[str, int, int]]:
    return [(kind, start, end) for kind, start, end, _ in findings(text)]


def test_a_repeat_is_matched_by_its_folded_value() -> None:
    value = make_tfn(random.Random(12))
    wide = value.translate(DIGITS["fullwidth"])
    hidden = "\u200b".join(value)
    for first, again in ((wide, value), (value, wide), (value, hidden)):
        text = f"TFN: {first}\nsee {again}."
        repeat = text.rindex(again)
        assert kinds_at(text) == [
            ("AU_TFN", 5, 5 + len(first)),
            ("AU_TFN", repeat, repeat + len(again)),
        ]


def test_a_recogniser_span_stays_in_the_text_as_given() -> None:
    _, email = written_forms(7)["EMAIL"][0]
    text = f"\u200b\uff11\u2013 {email}\u200b \u3000marker\u200b"
    start, end = text.index("marker"), len(text)
    found = scan(text, packs=DEFAULT_PACKS, ner=FakeNer(candidate(start, end)))
    assert [(f.kind, f.start, f.end) for f in found.findings] == [
        ("EMAIL", text.index(email), text.index(email) + len(email)),
        ("AU_ACN", start, end),
    ]


TRANSFORMS = {
    "digits": lambda value, rng: value.translate(rng.choice(list(DIGITS.values()))),
    "dashes": lambda value, rng: value.replace("-", rng.choice(list(DASHES.values()))),
    "spaces": lambda value, rng: value.replace(" ", rng.choice(list(SPACES.values()))),
    "zero-width": lambda value, rng: (
        "".join(
            ch + (rng.choice(list(ZERO_WIDTH.values())) if rng.random() < 0.4 else "")
            for ch in value[:-1]
        )
        + value[-1]
    ),
}
FILLER = st.text(
    st.sampled_from(
        "ab \u00e9\U0001f642\u0301"
        + "".join(ZERO_WIDTH.values())
        + "".join(DASHES.values())
        + "".join(SPACES.values())
        + "\uff11\u0663"
    ),
    max_size=12,
)


@given(
    planted=st.lists(
        st.tuples(
            st.sampled_from(KINDS),
            st.sampled_from(sorted(TRANSFORMS)),
            st.integers(0, 2**32),
            FILLER,
        ),
        min_size=1,
        max_size=4,
    )
)
def test_redact_then_rehydrate_is_byte_identical(
    planted: list[tuple[str, str, int, str]],
) -> None:
    text = ""
    written = []
    for kind, transform, seed, filler in planted:
        rng = random.Random(seed)
        label, value = rng.choice(written_forms(seed)[kind])
        written.append(TRANSFORMS[transform](value, rng))
        text += f"{filler}\n{label}{written[-1]};\n"

    redaction = redact(text, scan(text, packs=DEFAULT_PACKS).findings, "K7QW2M")
    restored = rehydrate(redaction.text, redaction.token_map)

    assert all(value not in redaction.text for value in written)
    assert restored.text.encode("utf-8") == text.encode("utf-8")
    assert restored.unknown_tokens == ()


def mixed_megabyte() -> tuple[str, str]:
    """About 1 MB of text with identifiers, and the same text in ASCII."""
    rng = random.Random(15)
    plain, mixed = [], []
    for seed in range(40):
        for values in written_forms(seed).values():
            for label, value in values:
                words = " ".join(
                    rng.choice(("caf\u00e9", "\u4e2d\u6587", "note", "on file"))
                    for _ in range(6)
                )
                name = rng.choice(sorted(TRANSFORMS))
                plain.append(f"{words} {label}{value}.\n")
                mixed.append(f"{words} {label}{TRANSFORMS[name](value, rng)}.\n")
    repeat = 1_000_000 // len("".join(plain)) + 1
    return "".join(mixed) * repeat, "".join(plain) * repeat


ROUNDS = 3


def cpu_time(text: str) -> float:
    """The processor time one scan takes, which other processes barely move."""
    started = time.process_time()
    scan(text, packs=DEFAULT_PACKS)
    return time.process_time() - started


def best_times(*texts: str) -> list[float]:
    """The fastest of several scans of each text, taken in turn.

    Taking the texts in turn gives each the same share of a busy machine, and
    the fastest round is the one least slowed by it.
    """
    rounds = [[cpu_time(text) for text in texts] for _ in range(ROUNDS)]
    return [min(column) for column in zip(*rounds, strict=True)]


def test_scanning_unicode_text_costs_at_most_about_twice_ascii() -> None:
    """ASCII text skips folding, so its time stands in for the time before it.

    The time also grows in step with the text: twice the text costs about
    twice the time, not four times.
    """
    mixed, plain = mixed_megabyte()
    assert len(mixed) >= 1_000_000
    half = mixed[: mixed.index("\n", len(mixed) // 2) + 1]
    whole, ascii_only, halved = best_times(mixed, plain, half)
    assert whole <= 2 * ascii_only
    assert whole / len(mixed) <= 1.5 * halved / len(half)
