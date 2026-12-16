"""SYNTHETIC: values come from seeded generators; test IDs name forms only."""

import random

import pytest

from caesura_trace.core.checksums import valid_tfn
from caesura_trace.core.scan import scan
from caesura_trace.packs import DEFAULT_PACKS
from tests.trace.test_checksums import make_abn, make_acn, make_medicare, make_tfn
from tests.trace.test_recognizers import grouped

RNG = random.Random(21)
TFN, ABN = make_tfn(RNG), make_abn(RNG)
# Unlabelled, a 9-digit number that passes both checks is read as a TFN.
ACN = next(acn for _ in range(100) if not valid_tfn(acn := make_acn(RNG)))
CARD = make_medicare(RNG)
MOBILE = f"4{RNG.randrange(10**8):08d}"
SUBSCRIBER = f"{RNG.randrange(10**8):08d}"
YEAR = RNG.randrange(1970, 2000)


def found(text: str) -> list[tuple[str, str]]:
    return [
        (f.kind, text[f.start : f.end])
        for f in scan(text, packs=DEFAULT_PACKS).findings
    ]


@pytest.mark.parametrize("space", [" ", " ", " "], ids=["no-break", "narrow", "figure"])
@pytest.mark.parametrize(
    ("kind", "value", "widths"),
    [
        ("AU_TFN", TFN, (3, 3, 3)),
        ("AU_ABN", ABN, (2, 3, 3, 3)),
        ("AU_MEDICARE", CARD, (4, 5, 1)),
        ("AU_PHONE", "0" + MOBILE, (4, 3, 3)),
    ],
    ids=["tfn", "abn", "medicare", "mobile"],
)
def test_other_spaces_group_a_value(
    space: str, kind: str, value: str, widths: tuple[int, ...]
) -> None:
    written = grouped(value, *widths, sep=space)
    assert found(f"on file: {written}.") == [(kind, written)]
    assert found(f"ref 7{space}{written}") == []  # joined to the number before


@pytest.mark.parametrize(
    ("kind", "written"),
    [
        ("AU_ACN", grouped(ACN, 3, 3, 3, sep="-")),
        ("AU_ABN", grouped(ABN, 2, 3, 3, 3, sep="-")),
        ("AU_PHONE", grouped("0" + MOBILE, 4, 3, 3, sep="-")),
        ("AU_PHONE", grouped("0" + MOBILE, 2, 4, 4)),
        ("AU_PHONE", "+61 (0)" + grouped(MOBILE, 3, 3, 3)),
        ("AU_PHONE", "+61(0)" + MOBILE),
        ("AU_PHONE", "+61 (0)2 " + grouped(SUBSCRIBER, 4, 4)),
    ],
    ids=[
        "acn-hyphens",
        "abn-hyphens",
        "mobile-hyphens",
        "mobile-2-4-4",
        "plus-zero",
        "plus-zero-compact",
        "plus-zero-landline",
    ],
)
def test_more_written_forms(kind: str, written: str) -> None:
    assert found(f"on file: {written}.") == [(kind, written)]


@pytest.mark.parametrize(
    "written",
    [
        f"3.2.{YEAR}",
        f"03.02.{YEAR}",
        f"3rd February {YEAR}",
        f"3 Feb. {YEAR}",
        f"February 3, {YEAR}",
        f"Feb 3rd {YEAR}",
        f"1st jan {YEAR}",
    ],
    ids=[
        "dots",
        "dots-padded",
        "ordinal",
        "abbrev-dot",
        "month-first",
        "month-first-ordinal",
        "lower-case",
    ],
)
def test_more_date_spellings(written: str) -> None:
    assert found(f"DOB: {written}") == [("DOB", written)]


@pytest.mark.parametrize(
    "written",
    [f"30.2.{YEAR}", f"February 30, {YEAR}", f"3rd Smarch {YEAR}"],
    ids=["no-such-day", "no-such-day-month-first", "no-such-month"],
)
def test_impossible_dates_are_not_found(written: str) -> None:
    assert found(f"DOB: {written}") == []
