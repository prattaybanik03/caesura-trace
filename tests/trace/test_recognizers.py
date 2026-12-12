"""SYNTHETIC: written forms are generated from seeds, with kind-only test IDs."""

import random

import pytest

from caesura_trace.core.policy import label_distance
from caesura_trace.core.recognizers import recognize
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
    medicare = make_medicare(rng, irn=True)[:9] + str(0) * 2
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


@pytest.mark.parametrize(
    ("label", "found"),
    [
        pytest.param("tAx FiLe" + "." * 40, True, id="gap-40"),
        pytest.param("TFN" + "." * 41, False, id="gap-41"),
        pytest.param("TFN:\n", False, id="new-line"),
        pytest.param("TFN:\r", False, id="carriage-return"),
        pytest.param("TFN:\u2028", False, id="unicode-line-break"),
        pytest.param("notTFN: ", False, id="embedded-label"),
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


@pytest.mark.parametrize("kind", ["AU_DVA", "AU_BSB", "AU_NDIS", "DOB"])
def test_required_labels(kind: str) -> None:
    _, value = written_forms(7)[kind][0]
    assert spans(value, kind) == []
