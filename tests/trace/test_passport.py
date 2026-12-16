"""SYNTHETIC: passport numbers are drawn from a seed; IDs name labels and shapes."""

from collections.abc import Callable
from random import Random

import pytest

from caesura_trace.core.redact import redact, rehydrate
from caesura_trace.core.scan import scan
from caesura_trace.packs import DEFAULT_PACKS
from tests.trace import synthetic_documents as docs
from tests.trace.test_names import scans_in_linear_time

KIND = "AU_PASSPORT"
TAG = "XM3SZT"


def found(text: str) -> list[tuple[str, int, int]]:
    return [(f.kind, f.start, f.end) for f in scan(text, packs=DEFAULT_PACKS).findings]


def number(seed: int, letters: int = 1) -> str:
    return docs.passport(Random(seed), letters)


LABELLED = {
    "word": "Passport: {v}",
    "number": "Passport number {v}",
    "no": "Passport No. {v}",
    "hash": "Passport #{v}",
    "capitals": "PASSPORT NO: {v}",
    "travel-document-number": "Travel document number: {v}",
    "camel-key": '{{"passportNumber": "{v}"}}',
    "snake-key": "passport_no={v}",
    "capital-snake-key": "PASSPORT_NUMBER\t{v}",
    "document-number-then-passport": "Document number: {v} (Australian passport)",
    "passport-then-document-no": "Type: Passport | Document No: {v}",
    "after-the-value": "{v} (passport)",
    "line-above": "Passport number:\n{v}",
    "column": "row,passport no\none,{v}",
}


@pytest.mark.parametrize("layout", LABELLED.values(), ids=LABELLED)
@pytest.mark.parametrize("letters", [1, 2], ids=["one-letter", "two-letters"])
def test_found_beside_its_label(layout: str, letters: int) -> None:
    value = number(1, letters)
    text = layout.format(v=value)
    start = text.index(value)
    assert found(text) == [(KIND, start, start + len(value))]


def test_letters_in_any_case_and_a_repeat_in_another() -> None:
    value = number(2, 2)
    text = f"Passport: {value.lower()}\nSeen again: {value}."
    assert found(text) == [
        (KIND, 10, 10 + len(value)),
        (KIND, text.index(value), text.index(value) + len(value)),
    ]


UNLABELLED = {
    "no-label": "Item {v} ships today.",
    "product-code": "SKU: {v}",
    "order-number": "Order {v} was sent.",
    "document-number-alone": "Document number: {v}",
    "passport-on-another-line": "Passport details\nDocument number: {v}",
    "travel-document-without-number": "Travel document: {v}",
    "passport-word-in-a-key": "passports: {v}",
    "label-out-of-reach": "Passport" + "." * 41 + "{v}",
}


@pytest.mark.parametrize("layout", UNLABELLED.values(), ids=UNLABELLED)
@pytest.mark.parametrize("letters", [1, 2], ids=["one-letter", "two-letters"])
def test_never_found_without_a_label(layout: str, letters: int) -> None:
    assert found(layout.format(v=number(3, letters))) == []


SHAPES = {
    "three-letters": lambda v: v[0] + v,
    "six-digits": lambda v: v[:-1],
    "eight-digits": lambda v: v + v[-1],
    "letters-last": lambda v: v[2:] + v[:2],
    "in-a-word": lambda v: v + "x",
    "spaced": lambda v: f"{v[:2]} {v[2:]}",
}


@pytest.mark.parametrize("shape", SHAPES.values(), ids=SHAPES)
def test_other_shapes_are_not_passports(shape: Callable[[str], str]) -> None:
    assert found(f"Passport: {shape(number(4, 2))}") == []


@pytest.mark.parametrize("letters", [1, 2], ids=["one-letter", "two-letters"])
@pytest.mark.parametrize("layout", ["Passport: {v}", "Passport MRZ:\n{v}"])
def test_not_looked_for_in_a_machine_readable_zone(layout: str, letters: int) -> None:
    rng = Random(5)
    line = docs.mrz_line(rng, docs.passport(rng, letters))
    assert found(layout.format(v=line)) == []


@pytest.mark.parametrize(
    "layout",
    ["Passport number {v}", "Passport no. (MRZ) {v}", "passport_mrz={v}"],
    ids=["label-before", "label-and-words", "key"],
)
def test_a_one_letter_number_in_a_zone_within_a_labels_reach_is_not_found(
    layout: str,
) -> None:
    rng = Random(10)
    value = docs.passport(rng, 1)
    line = docs.mrz_line(rng, value)
    text = layout.format(v=line)
    assert line.startswith(f"{value}<")  # the one-letter shape, padded by "<"
    assert text.index(line) <= 40  # the number field is within the label's reach
    assert found(layout.format(v=value)) != []  # the label counts for the number
    assert found(text) == []


def test_redact_then_rehydrate_is_byte_identical() -> None:
    first, second = number(6, 1), number(7, 2)
    text = f"Passport: {first}\r\npassport_no={second.lower()}\nagain {second}\n"
    redaction = redact(text, scan(text, packs=DEFAULT_PACKS).findings, TAG)
    assert redaction.text == (
        f"Passport: [AU_PASSPORT_1_{TAG}]\r\npassport_no=[AU_PASSPORT_2_{TAG}]\n"
        f"again [AU_PASSPORT_3_{TAG}]\n"
    )
    restored = rehydrate(redaction.text, redaction.token_map)
    assert restored.text.encode() == text.encode()


def test_no_value_in_the_scan_result() -> None:
    value = number(8, 2)
    result = scan(f"Passport: {value}", packs=DEFAULT_PACKS)
    assert result.counts == {KIND: 1}
    dumped = result.model_dump_json() + repr(result)
    assert value not in dumped
    assert value.lower() not in dumped


ADVERSARIAL = {
    "labelled-values": lambda v: f"Passport: {v} " * 55_000,
    "document-numbers-on-one-line": lambda v: (
        "passport " + f"Document number: {v}, " * 40_000
    ),
    "letters-and-digits": lambda v: (v[:2] + "1" * 7 + " ") * 110_000,
}


@pytest.mark.parametrize("make", ADVERSARIAL.values(), ids=ADVERSARIAL)
def test_found_in_linear_time(make: Callable[[str], str]) -> None:
    scans_in_linear_time(make(number(9, 2)))
