"""SYNTHETIC: written forms are generated from seeds, with kind-only test IDs."""

import random
import re

import pytest

from caesura_trace.core.checksums import digits_only
from caesura_trace.core.policy import label_distance
from caesura_trace.core.recognizers import CHECKSUMS, recognize
from caesura_trace.packs import DEFAULT_PACKS
from tests.trace.test_checksums import (
    make_abn,
    make_acn,
    make_dva,
    make_ihi,
    make_medicare,
    make_tfn,
)


def grouped(value: str, *widths: int, sep: str = " ") -> str:
    pieces = []
    start = 0
    for width in widths:
        pieces.append(value[start : start + width])
        start += width
    return sep.join(pieces)


def written_forms(seed: int) -> dict[str, list[tuple[str, str]]]:
    rng = random.Random(seed)
    tfn, abn, acn = make_tfn(rng), make_abn(rng), make_acn(rng)
    medicare = make_medicare(rng, irn=True)[:10] + str(0)  # an IRN of 0
    card, irn = medicare[:-1], medicare[-1]
    grouped_card = grouped(card, 4, 5, 1)
    ihi = make_ihi(rng)
    bsb = f"{rng.randrange(10**6):06d}"
    ndis = f"43{rng.randrange(10**7):07d}"
    mobile = f"04{rng.randrange(10**8):08d}"
    subscriber = f"{rng.randrange(10**8):08d}"
    landline = f"0{rng.choice('2378')}"
    day, year = rng.randrange(1, 10), rng.randrange(1970, 2000)
    return {
        "AU_TFN": [
            ("TFN: ", tfn),
            ("", grouped(tfn, 3, 3, 3)),
            ("", grouped(tfn, 3, 3, 3, sep="-")),
        ],
        "AU_ABN": [("ABN: ", abn), ("", grouped(abn, 2, 3, 3, 3))],
        "AU_ACN": [("ACN: ", acn), ("", grouped(acn, 3, 3, 3))],
        "AU_MEDICARE": [
            ("Medicare: ", card),
            ("Medicare: ", medicare),
            ("", grouped_card),
            *[
                (label, f"{number}{sep}{irn}")
                for label, number in (("Medicare: ", card), ("", grouped_card))
                for sep in "/-"
            ],
        ],
        "AU_IHI": [("", ihi), ("", grouped(ihi, 4, 4, 4, 4))],
        "AU_DVA": [
            ("DVA: ", make_dva(rng, letters, dependant))
            for letters in range(4)
            for dependant in (False, True)
        ],
        "AU_BSB": [
            ("BSB: ", bsb),
            ("BSB: ", grouped(bsb, 3, 3)),
            ("BSB: ", grouped(bsb, 3, 3, sep="-")),
        ],
        "AU_NDIS": [("NDIS: ", ndis), ("NDIS: ", grouped(ndis, 3, 3, 3))],
        "AU_PHONE": [
            ("", value)
            for value in (
                grouped(mobile, 4, 3, 3),
                mobile,
                "+61 " + grouped(mobile[1:], 3, 3, 3),
                "+61" + mobile[1:],
                f"({landline}) {grouped(subscriber, 4, 4)}",
                f"({landline}){subscriber}",
                f"{landline} {grouped(subscriber, 4, 4)}",
                landline + subscriber,
                f"+61 {landline[1]} {grouped(subscriber, 4, 4)}",
                "+61" + landline[1] + subscriber,
            )
        ],
        "EMAIL": [("", f"sample.{rng.randrange(10**6)}+tag@sub.example.com")],
        "DOB": [
            ("DOB: ", value)
            for value in (
                f"{day}/2/{year}",
                f"{day:02d}-02-{year}",
                f"{year}-02-{day:02d}",
                f"{day} Feb {year}",
                f"{day} February {year}",
            )
        ],
    }


KINDS = tuple(written_forms(7))
DATE_ORDERS = frozenset(order for pack in DEFAULT_PACKS for order in pack.date_orders)
BASIS = {"AU_DVA": "label", "AU_BSB": "label", "AU_NDIS": "label", "DOB": "label"}
BASIS |= {"AU_PHONE": "format", "EMAIL": "format"}


def spans(text: str, kind: str) -> list[tuple[int, int]]:
    return [(found.start, found.end) for found in recognize(text, kind, DATE_ORDERS)]


@pytest.mark.parametrize("kind", KINDS)
def test_written_forms(kind: str) -> None:
    for label, value in written_forms(7)[kind]:
        prefix = f"(\u00e9) {label}"
        found = recognize(f"{prefix}{value}; done", kind, DATE_ORDERS)
        assert [(f.start, f.end, f.basis) for f in found] == [
            (len(prefix), len(prefix) + len(value), BASIS.get(kind, "checksum"))
        ]


# Only digit-only identifiers and phones can continue a longer grouped number.
CONTINUES = frozenset(KINDS) - {"AU_DVA", "EMAIL", "DOB"}


def expected_end(kind: str, value: str, before: str, after: str) -> int | None:
    """The written boundary rule, restated as an oracle for one planted value."""
    end = len(value)
    if kind == "AU_MEDICARE":  # the IRN is optional
        if " " in value and value[-2] == " " and re.match(r" [0-9](?![^\W_])", after):
            end, after = end + 2, after[2:]  # the IRN, written after a space
        elif value[-2] in "/-" and after[:1].isalnum():
            end, after = end - 2, value[-2:] + after  # an IRN it cannot take is dropped
        elif len(value) == 10 and after[:1].isdigit() and not after[1:2].isalnum():
            end, after = end + 1, after[1:]  # the written 11-digit form
        elif len(digits_only(value)) == 10 and after == "-7":
            end += 2  # a following "-d" is the card's IRN
    if kind == "AU_DVA" and value[-1].isdigit() and re.match(r"[A-Za-z](?!\w)", after):
        end, after = end + 1, after[1:]  # a letter in either case is a dependant's
    hyphen_grouped = kind in {"AU_TFN", "AU_BSB"} and "-" in value
    grouped = kind in CONTINUES and (" " in value or hyphen_grouped)
    own = "-" if hyphen_grouped else " "
    if before[-1:].isalnum() or after[:1].isalnum():
        return None
    if before == "+" and value[0].isdigit():
        return None
    if kind == "EMAIL" and before[-1:] in "+-":  # address characters
        return None
    # A digit and a space or hyphen join a grouped value to the number before.
    if grouped and value[0].isdigit() and re.search(r"[0-9][ -]$", before):
        return None
    last = len(re.split(r"[ -]", value)[-1])  # the size another group would have
    if (
        grouped
        and kind != "AU_MEDICARE"
        and re.match(rf"[{own}][0-9]{{{last}}}(?![^\W_])", after)
    ):
        return None
    if kind == "EMAIL" and after[:1] == "-":
        return None
    return end


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("before", ["a", "7", "7 ", "7-", "+", "(", "x ", "\u0663 "])
@pytest.mark.parametrize(
    "after",
    ["a", "7", " 7", "-7", " 7am", ";", " x", " 7_", " 777", "-777", " 7777", " 77/7"],
    ids=lambda after: "then-" + re.sub("[0-9]", "d", after).replace(" ", "_"),
)
def test_boundary_matrix(kind: str, before: str, after: str) -> None:
    for label, value in written_forms(7)[kind]:
        start = len(label) + len(before)
        end = expected_end(kind, value, before, after)
        found = spans(f"{label}{before}{value}{after}", kind)
        if end is not None:
            assert found == [(start, start + end)]
        elif kind == "EMAIL" or (kind == "AU_BSB" and after[1:] == "777"):
            # Touching address characters make a longer address, and a BSB's last
            # group and the next group can be another written BSB.
            assert (start, start + len(value)) not in found
        else:
            assert found == []


@pytest.mark.parametrize(
    ("label", "found"),
    [
        pytest.param("tAx FiLe" + "." * 40, True, id="gap-40"),
        pytest.param("TFN" + "." * 41, False, id="gap-41"),
        pytest.param("TFN:\n", True, id="new-line"),
        pytest.param("TFN:\r", True, id="carriage-return"),
        pytest.param("TFN:\u2028", True, id="unicode-line-break"),
        pytest.param("TFN:\nx ", False, id="value-not-first-on-its-line"),
        pytest.param("nottfn: ", False, id="embedded-label"),
        pytest.param("TFNs: ", False, id="label-suffix"),
        pytest.param("", False, id="unlabelled-compact"),
    ],
)
def test_tfn_label_scope(label: str, found: bool) -> None:
    value = make_tfn(random.Random(7))
    assert bool(spans(label + value, "AU_TFN")) is found


@pytest.mark.parametrize(
    ("kind", "label"),
    [
        ("AU_IHI", "hEaLtHcArE IdEnTiFiEr"),
        ("AU_DVA", "VeTeRaN"),
        ("AU_DVA", "GoLd CaRd"),
        ("AU_DVA", "WhItE CaRd"),
        ("DOB", "D.o.B"),
        ("DOB", "DaTe Of BiRtH"),
        ("DOB", "BoRn"),
    ],
)
def test_label_aliases(kind: str, label: str) -> None:
    _, value = written_forms(7)[kind][0]
    text = f"{label}: {value}"
    assert spans(text, kind)
    assert label_distance(kind, text, len(label) + 2) == 2


def test_invalid_tfn_and_calendar_date() -> None:
    value = make_tfn(random.Random(7))
    altered = value[:-1] + str((int(value[-1]) + 1) % 10)
    assert spans(f"TFN: {value[:-1]}", "AU_TFN") == []
    assert spans(f"TFN: {altered}", "AU_TFN") == []
    year = random.Random(7).randrange(1970, 2000)
    assert spans(f"DOB: 30/2/{year}", "DOB") == []


@pytest.mark.parametrize(
    ("before", "after", "found"),
    [
        ("", "0", False),
        ("0", "", False),
        ("", " 0", True),
        ("", " 00/00", True),
        ("", " 000", False),
        ("", " 0000", True),
        ("0 ", "", False),
        ("0-", "", False),
        ("+", "", False),
        ("\u00e9", "", False),
        ("", "\u0663", False),
        ("", "/0", True),
        ("", ".0", True),
        ("", "-0", True),
        ("", " 0am", True),
        ("0/", "", True),
    ],
)
def test_numeric_boundaries(before: str, after: str, found: bool) -> None:
    value = grouped(make_tfn(random.Random(7)), 3, 3, 3)
    assert bool(spans(f"TFN: {before}{value}{after}", "AU_TFN")) is found


@pytest.mark.parametrize(
    "after",
    [" 2 dependants", " 12/3/2024", " 2000", " 10 am"],
    ids=["count", "date", "postcode", "time"],
)
def test_a_separate_number_does_not_hide_a_grouped_value(after: str) -> None:
    for kind in ("AU_TFN", "AU_ABN", "AU_ACN", "AU_MEDICARE", "AU_NDIS", "AU_PHONE"):
        label, value = next(
            (label, value) for label, value in written_forms(7)[kind] if " " in value
        )
        start = len(label)
        found = spans(f"{label}{value}{after}", kind)
        assert [s for s, _ in found] == [start], kind
        assert found[0][1] >= start + len(value), kind


def test_medicare_reference_number_after_a_space() -> None:
    value = grouped(make_medicare(random.Random(7)), 4, 5, 1)
    assert spans(f"{value} 1", "AU_MEDICARE") == [(0, len(value) + 2)]
    assert spans(f"{value} 12", "AU_MEDICARE") == [(0, len(value))]
    assert spans(f"{value} 1 2", "AU_MEDICARE") == [(0, len(value) + 2)]


@pytest.mark.parametrize("dependant", [False, True], ids=["veteran", "dependant"])
def test_dva_in_lower_case(dependant: bool) -> None:
    rng = random.Random(7)
    for letters in range(4):
        value = make_dva(rng, letters, dependant)
        for written in (value.lower(), value[0] + value[1:].lower()):
            assert spans(f"DVA: {written}.", "AU_DVA") == [(5, 5 + len(written))]
            assert spans(f"{written}.", "AU_DVA") == []  # still needs its label


@pytest.mark.parametrize("kind", ["AU_DVA", "AU_BSB", "AU_NDIS", "DOB"])
def test_required_labels(kind: str) -> None:
    _, value = written_forms(7)[kind][0]
    assert spans(value, kind) == []


@pytest.mark.parametrize("month", ["June", "July"], ids=["midyear", "next-month"])
def test_four_letter_month_first(month: str) -> None:
    year = random.Random(42).randrange(1970, 2000)
    text = f"DOB: {month} 3, {year}"
    assert spans(text, "DOB") == [(5, len(text))]


@pytest.mark.parametrize("sep", ["\t", ";", "|"], ids=["tab", "semicolon", "pipe"])
def test_table_keeps_header_delimiter(sep: str) -> None:
    rng = random.Random(43)
    rows = [
        f"notes{sep}TFN",
        f"one, two{sep}{make_tfn(rng)}",
        f"three{sep}{make_tfn(rng)}",
    ]
    text = "\n".join(rows)
    end = len(rows[0]) + 1 + len(rows[1])
    assert spans(text, "AU_TFN") == [(end - 9, end), (len(text) - 9, len(text))]


def test_the_checksum_table_is_read_only_for_its_importers() -> None:
    assert not hasattr(CHECKSUMS, "__setitem__")
    assert not hasattr(CHECKSUMS, "clear")
