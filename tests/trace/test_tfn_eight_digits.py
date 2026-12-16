"""Older 8-digit tax file numbers: found only beside a TFN label.

SYNTHETIC: every value is computed from a seed by the makers in
test_checksums, never typed. Test IDs name the written form, never a value.
"""

import random
from collections.abc import Callable

import pytest

from caesura_trace.core.checksums import valid_tfn
from caesura_trace.core.policy import MONTHS
from caesura_trace.core.scan import scan
from caesura_trace.packs import DEFAULT_PACKS
from tests.trace.test_checksums import TFN8_WEIGHTS, make_tfn, make_tfn8
from tests.trace.test_recognizers import grouped

RNG = random.Random(808)
TFN8 = make_tfn8(RNG)
OTHER8 = make_tfn8(RNG)
WRONG8 = TFN8[:-1] + str((int(TFN8[-1]) + 1) % 10)  # one digit off: fails the check
WRITTEN: dict[str, Callable[[str], str]] = {
    "compact": lambda value: value,
    "spaced": lambda value: grouped(value, 3, 3, 2),
    "no-break-spaced": lambda value: grouped(value, 3, 3, 2, sep="\u00a0"),
    "hyphenated": lambda value: grouped(value, 3, 3, 2, sep="-"),
}


def found(text: str) -> list[tuple[str, int, int]]:
    return [(f.kind, f.start, f.end) for f in scan(text, packs=DEFAULT_PACKS).findings]


@pytest.mark.parametrize("form", sorted(WRITTEN))
@pytest.mark.parametrize(
    "label", ["TFN: ", "Tax file number ", "tax_file_no="], ids=["tfn", "words", "key"]
)
def test_labelled_eight_digit_tfn_is_found(label: str, form: str) -> None:
    written = WRITTEN[form](TFN8)
    text = f"{label}{written} on file."
    assert found(text) == [("AU_TFN", len(label), len(label) + len(written))]


@pytest.mark.parametrize("form", sorted(WRITTEN))
def test_eight_digit_tfn_is_found_under_a_label_above_or_a_column(form: str) -> None:
    written = WRITTEN[form](TFN8)
    above = f"Tax file number:\n{written}"
    assert found(above) == [("AU_TFN", above.index(written), len(above))]
    table = f"name,tfn\nA,{written}"
    assert found(table) == [("AU_TFN", table.index(written), len(table))]


@pytest.mark.parametrize("form", sorted(WRITTEN))
def test_unlabelled_eight_digit_number_is_not_found(form: str) -> None:
    assert found(f"Order {WRITTEN[form](TFN8)} shipped.") == []


@pytest.mark.parametrize("form", sorted(WRITTEN))
def test_eight_digit_value_failing_the_check_is_not_found(form: str) -> None:
    assert not valid_tfn(WRONG8)
    assert found(f"TFN: {WRITTEN[form](WRONG8)}") == []


def test_a_labelled_eight_digit_tfn_is_found_where_it_repeats() -> None:
    text = f"TFN: {TFN8}\nsee {grouped(TFN8, 3, 3, 2)} and {OTHER8}."
    repeat = text.index(" and ") - len(grouped(TFN8, 3, 3, 2))
    assert found(text) == [
        ("AU_TFN", 5, 5 + len(TFN8)),
        ("AU_TFN", repeat, repeat + len(grouped(TFN8, 3, 3, 2))),
    ]


def test_a_nine_digit_tfn_is_not_read_as_eight_digits() -> None:
    tfn = make_tfn(random.Random(809))
    for written in (tfn, grouped(tfn, 3, 3, 3), grouped(tfn, 3, 3, 3, sep="-")):
        text = f"TFN: {written}"
        assert found(text) == [("AU_TFN", 5, len(text))]


def test_a_compact_date_of_birth_beside_a_tfn_label_stays_a_date() -> None:
    rng = random.Random(810)
    while True:  # a DDMMYYYY date whose digits also pass the 8-digit TFN check
        day, month = rng.randrange(13, 29), rng.randrange(1, 13)
        date = f"{day:02d}{month:02d}{rng.randrange(1950, 2000)}"
        weighted = zip(map(int, date), TFN8_WEIGHTS, strict=True)
        if sum(d * w for d, w in weighted) % 11 == 0:
            break
    tfn = make_tfn(rng)
    text = f"TFN: {tfn}, DOB: {date}"
    assert found(text) == [
        ("AU_TFN", 5, 5 + len(tfn)),
        ("DOB", len(text) - len(date), len(text)),
    ]


def nine_digit_tfn_on_an_eight_digit_one() -> str:
    """A 9-digit TFN whose first eight digits also pass the 8-digit check."""
    rng = random.Random(811)
    return next(
        tfn for tfn in (make_tfn(rng) for _ in range(10_000)) if valid_tfn(tfn[:8])
    )


GROUPED_3_3_2_1 = {
    "spaced": lambda value: grouped(value, 3, 3, 2, 1),
    "no-break-spaced": lambda value: grouped(value, 3, 3, 2, 1, sep="\u00a0"),
    "hyphenated": lambda value: grouped(value, 3, 3, 2, 1, sep="-"),
}


@pytest.mark.parametrize("form", sorted(GROUPED_3_3_2_1))
def test_a_labelled_nine_digit_tfn_grouped_3_3_2_1_is_found_whole(form: str) -> None:
    written = GROUPED_3_3_2_1[form](nine_digit_tfn_on_an_eight_digit_one())
    text = f"TFN: {written} on file."
    assert found(text) == [("AU_TFN", 5, 5 + len(written))]


@pytest.mark.parametrize("form", sorted(GROUPED_3_3_2_1))
def test_an_unlabelled_nine_digit_tfn_grouped_3_3_2_1_is_not_found(form: str) -> None:
    written = GROUPED_3_3_2_1[form](nine_digit_tfn_on_an_eight_digit_one())
    assert found(f"Order {written} shipped.") == []


LONGER = {
    **GROUPED_3_3_2_1,
    "compact-then-digit": lambda value: grouped(value, 8, 1),
    "spaced-then-hyphen-digit": lambda value: (
        f"{grouped(value[:8], 3, 3, 2)}-{value[8]}"
    ),
}


@pytest.mark.parametrize("form", sorted(LONGER))
def test_an_eight_digit_tfn_is_not_taken_from_a_longer_number(form: str) -> None:
    # Nine digits whose first eight pass the 8-digit check and whose nine fail
    # the 9-digit check: masking the eight would leave the last digit in clear.
    value = next(TFN8 + str(d) for d in range(10) if not valid_tfn(TFN8 + str(d)))
    assert found(f"TFN: {LONGER[form](value)} on file.") == []


def separate_numbers() -> dict[str, str]:
    """A year or a date written after a value, drawn from a seed."""
    rng = random.Random(812)
    day, month, year = (
        rng.randrange(1, 10),
        rng.randrange(1, 13),
        rng.randrange(1950, 2000),
    )
    return {
        "year": f"{year}",
        "date": f"{day:02d}/{month:02d}/{year}",
        "one-digit-day-date": f"{day}/{month:02d}/{year}",
        "spelled-date": f"{day} {MONTHS[month - 1].title()} {year}",
        "two-digit-day-spelled-date": f"{day + 10} {MONTHS[month - 1][:3]} {year}",
        "hyphenated-spelled-date": f"{day + 10}-{MONTHS[month - 1][:3]}-{year}",
        "iso-date": f"{year}-{month:02d}-{day:02d}",
        "time": f"{day + 10}:{month + 30}",
    }


@pytest.mark.parametrize("after", sorted(separate_numbers()))
@pytest.mark.parametrize("form", sorted(WRITTEN))
def test_an_eight_digit_tfn_before_a_separate_number_is_found(
    form: str, after: str
) -> None:
    written = WRITTEN[form](TFN8)
    text = f"TFN: {written} {separate_numbers()[after]}"
    assert found(text) == [("AU_TFN", 5, 5 + len(written))]


@pytest.mark.parametrize("after", sorted(separate_numbers()))
@pytest.mark.parametrize("form", sorted(WRITTEN))
def test_an_eight_digit_tfn_joined_by_a_hyphen_to_a_number_is_not_found(
    form: str, after: str
) -> None:
    # A hyphen joins what follows to the eight digits: no year or date reading.
    text = f"TFN: {WRITTEN[form](TFN8)}-{separate_numbers()[after]} on file."
    assert found(text) == []


NINE_SPLIT = {
    "compact-space-digit": lambda value: grouped(value, 8, 1),
    "compact-hyphen-digit": lambda value: grouped(value, 8, 1, sep="-"),
    "spaced-then-hyphen-digit": lambda value: (
        f"{grouped(value[:8], 3, 3, 2)}-{value[8]}"
    ),
    "hyphenated-then-space-digit": lambda value: (
        f"{grouped(value[:8], 3, 3, 2, sep='-')} {value[8]}"
    ),
}


@pytest.mark.parametrize("form", sorted(NINE_SPLIT))
def test_a_labelled_nine_digit_tfn_with_a_last_lone_digit_is_found_whole(
    form: str,
) -> None:
    written = NINE_SPLIT[form](nine_digit_tfn_on_an_eight_digit_one())
    text = f"TFN: {written} on file."
    assert found(text) == [("AU_TFN", 5, 5 + len(written))]


@pytest.mark.parametrize("form", sorted(NINE_SPLIT))
def test_an_unlabelled_nine_digit_tfn_with_a_last_lone_digit_is_not_found(
    form: str,
) -> None:
    written = NINE_SPLIT[form](nine_digit_tfn_on_an_eight_digit_one())
    assert found(f"Order {written} shipped.") == []


def longer_value() -> str:
    """An 8-digit TFN followed by six more digits, drawn from a seed."""
    rng = random.Random(813)
    return TFN8 + "".join(str(rng.randrange(10)) for _ in range(6))


# A longer number whose first eight digits pass the 8-digit check, written
# with a short group of one to three digits after them.
LONGER_GROUPS = {
    "spaced-3-3-2-2": lambda value: grouped(value, 3, 3, 2, 2),
    "no-break-spaced-3-3-2-2": lambda value: grouped(value, 3, 3, 2, 2, sep="\u00a0"),
    "hyphenated-3-3-2-2": lambda value: grouped(value, 3, 3, 2, 2, sep="-"),
    "spaced-3-3-2-2-2": lambda value: grouped(value, 3, 3, 2, 2, 2),
    "spaced-3-3-2-3": lambda value: grouped(value, 3, 3, 2, 3),
    "compact-then-two": lambda value: grouped(value, 8, 2),
    "compact-then-three": lambda value: grouped(value, 8, 3),
    "compact-hyphen-two": lambda value: grouped(value, 8, 2, sep="-"),
    # After a hyphen, any further digit refuses the eight: no date, time or
    # year reading of the groups after it.
    "hyphenated-3-3-2-2-2": lambda value: grouped(value, 3, 3, 2, 2, 2, sep="-"),
    "hyphenated-3-3-2-1-1": lambda value: grouped(value, 3, 3, 2, 1, 1, sep="-"),
    "hyphenated-3-3-2-2-3": lambda value: grouped(value, 3, 3, 2, 2, 3, sep="-"),
    "hyphenated-3-3-2-4": lambda value: grouped(value, 3, 3, 2, 4, sep="-"),
    "compact-hyphen-two-two": lambda value: grouped(value, 8, 2, 2, sep="-"),
}


@pytest.mark.parametrize("form", sorted(LONGER_GROUPS))
def test_no_tfn_is_masked_in_part_of_a_longer_grouped_number(form: str) -> None:
    # Masking the eight digits would leave the rest of the number in clear.
    assert found(f"TFN: {LONGER_GROUPS[form](longer_value())} on file.") == []


def four_digit_groups() -> dict[str, str]:
    """Four digits after a space, drawn from a seed: years and others."""
    rng = random.Random(814)
    other = next(
        group
        for group in (f"{rng.randrange(10_000):04d}" for _ in range(1_000))
        if group[:2] not in ("19", "20")
    )
    return {
        "year-1900s": f"{rng.randrange(1900, 2000)}",
        "year-2000s": f"{rng.randrange(2000, 2100)}",
        "other": other,
        "leading-zero": f"0{rng.randrange(1000):03d}",
    }


@pytest.mark.parametrize("form", sorted(WRITTEN))
@pytest.mark.parametrize("group", ["year-1900s", "year-2000s"])
def test_an_eight_digit_tfn_before_a_plausible_year_is_found(
    form: str, group: str
) -> None:
    written = WRITTEN[form](TFN8)
    text = f"TFN: {written} {four_digit_groups()[group]} on file."
    assert found(text) == [("AU_TFN", 5, 5 + len(written))]


@pytest.mark.parametrize("sep", [" ", "\u00a0"], ids=["space", "no-break-space"])
@pytest.mark.parametrize("form", sorted(WRITTEN))
@pytest.mark.parametrize("group", ["other", "leading-zero"])
def test_an_eight_digit_tfn_before_four_digits_that_are_no_year_is_not_found(
    form: str, group: str, sep: str
) -> None:
    # 3-3-2-4 or 8-4: the four digits may be the rest of a longer number.
    text = f"TFN: {WRITTEN[form](TFN8)}{sep}{four_digit_groups()[group]} on file."
    assert found(text) == []
