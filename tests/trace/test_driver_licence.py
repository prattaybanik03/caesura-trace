"""SYNTHETIC: licence numbers are drawn from a seed; IDs name labels and shapes."""

import textwrap
from collections.abc import Callable
from random import Random

import pytest

from caesura_trace.core.checksums import valid_acn, valid_medicare, valid_tfn
from caesura_trace.core.policy import MONTHS
from caesura_trace.core.redact import redact, rehydrate
from caesura_trace.core.scan import scan
from caesura_trace.packs import DEFAULT_PACKS
from tests.trace import synthetic_documents as docs
from tests.trace.test_checksums import make_acn, make_medicare, make_tfn
from tests.trace.test_names import scans_in_linear_time

KIND = "AU_DRIVER_LICENCE"
TAG = "XM3SZT"


def found(text: str) -> list[tuple[str, int, int]]:
    return [(f.kind, f.start, f.end) for f in scan(text, packs=DEFAULT_PACKS).findings]


def number(seed: int, shape: str = "eight-digits") -> str:
    return docs.licence(Random(seed), shape)


def only(text: str, value: str) -> None:
    start = text.index(value)
    assert found(text) == [(KIND, start, start + len(value))]


LABELLED = {
    "driver-licence-number": "Driver licence number: {v}",
    "driver-license-no": "Driver License No. {v}",
    "driver-licence-hash": "Driver licence #{v}",
    "drivers-licence": "Driver's licence: {v}",
    "drivers-license": "Drivers license {v}",
    "driver-licence-bare": "Driver licence {v}",
    "dl-number": "DL number: {v}",
    "licence-number": "Licence number: {v}",
    "licence-no": "LICENCE NO {v}",
    "licence-hash": "Licence #{v}",
    "licence-or-permit-number": "Licence or permit number: {v}",
    "licence-card-number": "Licence card number: {v}",
    "card-number-licence-after": "Card number: {v} (on the back of the licence)",
    "card-number-licence-before": "Licence class C, expires soon. Card number: {v}",
    "camel-key": '{{"driverLicenceNumber": "{v}"}}',
    "snake-key": "licence_no={v}",
    "card-key": '"licenceCardNumber": "{v}"',
    "capital-snake-key": "DRIVER_LICENSE_NO\t{v}",
    "after-the-value": "{v} (licence no)",
    "line-above": "Licence number\n{v}",
    "column": "row;licence number\none;{v}",
    "card-column-beside-licence": "licence,card number\nyes,{v}",
}


@pytest.mark.parametrize("layout", LABELLED.values(), ids=LABELLED)
@pytest.mark.parametrize(
    "shape", ["eight-digits", "spaced-three-three-four", "letter-then-digits"]
)
def test_found_beside_its_label(layout: str, shape: str) -> None:
    value = number(1, shape)
    only(layout.format(v=value), value)


@pytest.mark.parametrize("shape", docs.LICENCE_SHAPES)
def test_every_shape(shape: str) -> None:
    value = number(2, shape)
    only(f"Licence number: {value}, expires next year", value)
    only(f"driver licence: {value.lower()}", value.lower())


def test_letters_in_any_case_and_a_repeat_written_another_way() -> None:
    value = number(3, "hyphens-three-three-four")
    compact = value.replace("-", "").lower()
    text = f"Licence no: {value}\nSeen again: {compact}."
    assert found(text) == [
        (KIND, 12, 12 + len(value)),
        (KIND, text.index(compact), text.index(compact) + len(compact)),
    ]


def test_a_date_after_the_label_is_not_a_licence() -> None:
    rng = Random(4)
    value = number(4)
    day, month, year = (
        rng.randrange(1, 29),
        rng.randrange(1, 13),
        rng.randrange(2026, 2036),
    )
    for expiry in (f"{day:02d}-{month:02d}-{year}", f"{year}-{month:02d}-{day:02d}"):
        only(f"Licence no: {value} expiry {expiry}", value)


def ranges_and_service_numbers() -> dict[str, str]:
    """Year and time ranges and service numbers, drawn from a seed."""
    rng = Random(18)
    start = rng.randrange(1950, 2090)
    opens, closes = rng.randrange(0, 12), rng.randrange(12, 24)
    minutes = rng.randrange(0, 60)
    six = f"{rng.randrange(10, 100)} {rng.randrange(10, 100)}"
    rest = f"{rng.randrange(1000):03d} {rng.randrange(1000):03d}"
    return {
        "year-range-yyyy-yy": f"{start}-{(start + 1) % 100:02d}",
        "year-range-yyyy-yyyy": f"{start}-{start + rng.randrange(1, 10)}",
        "year-range-spaced": f"{start} {start + rng.randrange(1, 10)}",
        "time-range": f"{opens:02d}{minutes:02d}-{closes:02d}{minutes:02d}",
        "thirteen-spaced": f"13 {six}",
        "thirteen-hyphens": f"13-{six.replace(' ', '-')}",
        "1300-spaced": f"1300 {rest}",
        "1800-spaced": f"1800 {rest}",
        "1900-spaced": f"1900 {rest}",
        "1300-compact": f"1300{rest.replace(' ', '')}",
        "1800-hyphens": f"1800-{rest.replace(' ', '-')}",
    }


@pytest.mark.parametrize("shape", sorted(ranges_and_service_numbers()))
@pytest.mark.parametrize(
    "label",
    ["Driver licence ", "Drivers license ", "Licence number: "],
    ids=["driver-licence", "drivers-license", "licence-number"],
)
def test_a_range_or_service_number_is_not_a_licence(label: str, shape: str) -> None:
    assert found(f"{label}{ranges_and_service_numbers()[shape]}") == []


def dates_after() -> dict[str, str]:
    """A date in each form the date-of-birth rules read, drawn from a seed."""
    rng = Random(19)
    day, month = rng.randrange(13, 29), rng.randrange(1, 10)
    year = rng.randrange(2026, 2036)
    name = MONTHS[month - 1]
    return {
        "dd/mm/yyyy": f"{day}/{month:02d}/{year}",
        "d/m/yy": f"{day}/{month}/{year % 100:02d}",
        "yyyy-mm-dd": f"{year}-{month:02d}-{day}",
        "iso-date-time": f"{year}-{month:02d}-{day}T{month + 10}:{day + 20}",
        "yyyy/mm/dd": f"{year}/{month:02d}/{day}",
        "dd-mm-yyyy": f"{day}-{month:02d}-{year}",
        "d.m.yyyy": f"{day}.{month}.{year}",
        "d-mon-yyyy": f"{day}-{name[:3].title()}-{year}",
        "d-month-yyyy": f"{day} {name.title()} {year}",
        "ordinal-month-yyyy": f"{day}th {name[:3]} {year}",
    }


@pytest.mark.parametrize("after", sorted(dates_after()))
@pytest.mark.parametrize(
    "shape", ["eight-digits", "spaced-three-three-four", "hyphens-two-two-four"]
)
def test_found_before_a_space_and_a_date(shape: str, after: str) -> None:
    value = number(20, shape)
    only(f"Licence number: {value} {dates_after()[after]}", value)


@pytest.mark.parametrize("after", ["year", "compact-date", "four-digits"])
def test_not_found_before_a_space_and_a_plain_number(after: str) -> None:
    rng = Random(21)
    plain = {
        "year": f"{rng.randrange(2026, 2036)}",
        "compact-date": f"{rng.randrange(13, 29)}0{rng.randrange(1, 10)}2030",
        "four-digits": f"{rng.randrange(10_000):04d}",
    }
    assert found(f"Licence number: {number(22)} {plain[after]}") == []


@pytest.mark.parametrize("joiner", ["/", ".", ":"], ids=["slash", "dot", "colon"])
@pytest.mark.parametrize("shape", ["eight-digits", "spaced-three-three-four"])
def test_not_masked_in_part_where_a_date_or_time_goes_on(
    shape: str, joiner: str
) -> None:
    # The digits after the joiner would be left in clear beside the mask.
    value = number(23, shape)
    assert found(f"Licence number: {value} {value[:2]}{joiner}{value[-2:]}") == []
    assert found(f"Licence number: {value}{joiner}{value[-2:]}") == []


UNLABELLED = {
    "no-label": "Ref {v} today.",
    "order-number": "Order {v} shipped.",
    "card-number-alone": "Card number: {v}",
    "card-number-licence-on-another-line": "Driver licence details\nCard number: {v}",
    "crn": "CRN: {v}",
    "customer-reference-number": "Customer reference number: {v}",
    "licence-key": "Licence key: {v}",
    "label-out-of-reach": "Licence number" + "." * 41 + "{v}",
}


@pytest.mark.parametrize("layout", UNLABELLED.values(), ids=UNLABELLED)
@pytest.mark.parametrize("shape", ["nine-digits", "spaced-two-two-four"])
def test_never_found_without_a_label(layout: str, shape: str) -> None:
    assert found(layout.format(v=number(5, shape))) == []


def letters_for(digits: str) -> str:
    return "".join(chr(ord("A") + int(digit)) for digit in digits)


SHAPES: dict[str, Callable[[str], str]] = {
    "five-characters": lambda v: v[:5],
    "eleven-digits": lambda v: v + v[0],
    "three-digits": lambda v: letters_for(v[:4]) + v[4:7],
    "four-groups": lambda v: f"{v[:3]} {v[3:6]} {v[6:9]} {v[:3]}",
    "mixed-separators": lambda v: f"{v[:3]} {v[3:6]}-{v[6:]}",
    "after-a-number": lambda v: f"{v[:2]} {v}",
    "before-a-number": lambda v: f"{v} {v[:2]}",
    "in-a-word": lambda v: v + "x",
}


@pytest.mark.parametrize("shape", SHAPES.values(), ids=SHAPES)
def test_other_shapes_are_not_licences(shape: Callable[[str], str]) -> None:
    assert found(f"Licence number: {shape(number(6, 'ten-digits'))}") == []


@pytest.mark.parametrize(
    "layout",
    [
        "Card number: {v}",
        "Licence card number: {v}",
        "Driver licence: none. Card number: {v}",
    ],
    ids=["card-number", "licence-card-number", "licence-on-the-line"],
)
@pytest.mark.parametrize("grouped", [False, True], ids=["compact", "grouped"])
def test_a_payment_card_number_is_never_masked(layout: str, grouped: bool) -> None:
    card = docs.credit_card(Random(7))
    if grouped:
        card = " ".join(card[i : i + 4] for i in range(0, 16, 4))
    assert found(layout.format(v=card)) == []


@pytest.mark.parametrize("letters", [1, 2], ids=["one-letter", "two-letters"])
@pytest.mark.parametrize(
    "layout",
    ["Licence number:\n{v}", "Licence number: {v}"],
    ids=["above", "same-line"],
)
def test_not_looked_for_in_a_machine_readable_zone(letters: int, layout: str) -> None:
    rng = Random(8)
    line = docs.mrz_line(rng, docs.passport(rng, letters))
    assert found(layout.format(v=line)) == []


def test_redact_then_rehydrate_is_byte_identical() -> None:
    first, second = number(9), number(10, "spaced-three-three-three")
    text = f"Licence number: {first}\r\nlicence_card_no={second}\nagain {first}\n"
    redaction = redact(text, scan(text, packs=DEFAULT_PACKS).findings, TAG)
    assert redaction.text == (
        f"Licence number: [{KIND}_1_{TAG}]\r\nlicence_card_no=[{KIND}_2_{TAG}]\n"
        f"again [{KIND}_1_{TAG}]\n"
    )
    restored = rehydrate(redaction.text, redaction.token_map)
    assert restored.text.encode() == text.encode()


def test_no_value_in_the_scan_result() -> None:
    value = number(11, "letter-then-digits")
    result = scan(f"Licence number: {value}", packs=DEFAULT_PACKS)
    assert result.counts == {KIND: 1}
    dumped = result.model_dump_json() + repr(result)
    assert value not in dumped
    assert value.lower() not in dumped


ADVERSARIAL: dict[str, Callable[[str], str]] = {
    "labelled-values": lambda v: f"Licence no: {v} " * 50_000,
    "card-numbers-on-one-line": lambda v: "licence " + f"Card number: {v}, " * 40_000,
    "grouped-digits": lambda v: (v[:3] + " ") * 260_000,
    "letters-and-digits": lambda v: (v[:2] + "x" * 6 + " ") * 120_000,
}


@pytest.mark.parametrize("make", ADVERSARIAL.values(), ids=ADVERSARIAL)
def test_found_in_linear_time(make: Callable[[str], str]) -> None:
    scans_in_linear_time(make(number(12, "spaced-three-three-four")))


def checked(seed: int, make: Callable[[Random], str], kind: str) -> str:
    """A value that passes the check of kind and of no other kind."""
    rng = Random(seed)
    checks = {
        "AU_TFN": valid_tfn,
        "AU_ACN": valid_acn,
        "AU_MEDICARE": valid_medicare,
    }
    while True:
        value = make(rng)
        if [name for name, check in checks.items() if check(value)] == [kind]:
            return value


def mobile(rng: Random) -> str:
    """A mobile number grouped 4-3-3, as a licence's groups can be."""
    digits = f"04{rng.randrange(10**8):08d}"
    return f"{digits[:4]} {digits[4:7]} {digits[7:]}"


RANKED = {
    "spaced-tfn": (
        "Licence number: {v}",
        lambda: " ".join(textwrap.wrap(checked(13, make_tfn, "AU_TFN"), 3)),
        "AU_TFN",
    ),
    "hyphenated-acn": (
        "DL number: {v}",
        lambda: "-".join(textwrap.wrap(checked(14, make_acn, "AU_ACN"), 3)),
        "AU_ACN",
    ),
    "tfn-with-a-farther-label": (
        "TFN, or else the licence no: {v}",
        lambda: checked(15, make_tfn, "AU_TFN"),
        "AU_TFN",
    ),
    "medicare-with-a-farther-label": (
        "Medicare, not the licence card number: {v}",
        lambda: checked(16, make_medicare, "AU_MEDICARE"),
        "AU_MEDICARE",
    ),
    "mobile-phone": (
        "Licence number: {v}",
        lambda: mobile(Random(17)),
        "AU_PHONE",
    ),
}


@pytest.mark.parametrize(("layout", "make", "kind"), RANKED.values(), ids=RANKED)
def test_ranked_below_every_other_kind(
    layout: str, make: Callable[[], str], kind: str
) -> None:
    value = make()
    text = layout.format(v=value)
    start = text.index(value)
    assert found(text) == [(kind, start, start + len(value))]
