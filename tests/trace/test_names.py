"""SYNTHETIC: every name is drawn from tests/trace/synthetic_names.py by seed.

Test IDs name the label, shape or refusal, never a name.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from random import Random

import pytest

from caesura_trace.core.models import Finding
from caesura_trace.core.redact import redact, rehydrate
from caesura_trace.core.scan import resolve_overlaps, scan
from caesura_trace.packs import DEFAULT_PACKS
from tests.trace import synthetic_names as names

TAG = "K7QW2M"


def name_spans(text: str) -> list[tuple[int, int]]:
    return [
        (f.start, f.end)
        for f in scan(text, packs=DEFAULT_PACKS).findings
        if f.kind == "NAME"
    ]


def kinds(text: str) -> list[str]:
    return [f.kind for f in scan(text, packs=DEFAULT_PACKS).findings]


def found_alone(text: str, value: str) -> None:
    """The one NAME finding in text is value, at its first place."""
    start = text.index(value)
    assert name_spans(text) == [(start, start + len(value))]


LABELS = [
    ("Name: ", "name"),
    ("Full name: ", "full-name"),
    ("Patient name: ", "patient-name"),
    ("Client name: ", "client-name"),
    ("Customer name: ", "customer-name"),
    ("Member name: ", "member-name"),
    ("Employee name: ", "employee-name"),
    ("Applicant name: ", "applicant-name"),
    ("Given name: ", "given-name"),
    ("Given names: ", "given-names"),
    ("First name: ", "first-name"),
    ("Middle name: ", "middle-name"),
    ("Middle names: ", "middle-names"),
    ("Surname: ", "surname"),
    ("Last name: ", "last-name"),
    ("Family name: ", "family-name"),
    ("Preferred name: ", "preferred-name"),
    ("Name of patient: ", "name-of-patient"),
    ("Next of kin: ", "next-of-kin"),
    ("NAME: ", "upper-case"),
    ('"firstName": "', "json-camel-key"),
    ('{"fullName":"', "json-tight"),
    ("last_name: ", "yaml-snake-key"),
    ("GIVEN-NAMES = ", "kebab-key-equals"),
    ("FULL_NAME\t", "tab"),
    ("Surname - ", "hyphen"),
    ("Name   ", "spaces"),
    ("'surname': '", "single-quoted-key"),
]


@pytest.mark.parametrize(
    "label", [label for label, _ in LABELS], ids=[i for _, i in LABELS]
)
def test_a_name_straight_after_its_label_is_found(label: str) -> None:
    value = names.full(Random(len(label)))
    found_alone(f"Intake\n{label}{value}\nNext line", value)


def test_an_article_before_a_name_label_with_a_colon_keeps_the_label() -> None:
    value = names.full(Random(25))
    found_alone(f"Please enter the name: {value}\n", value)


def test_a_name_after_a_title_inside_a_field_leaves_the_title() -> None:
    value = names.full(Random(3))
    found_alone(f"Name: Dr {value}\n", value)


@pytest.mark.parametrize("shape", list(names.SHAPES), ids=list(names.SHAPES))
@pytest.mark.parametrize("end", ["\n", ".", ", aged", " 42 years", ""])
def test_each_name_shape_is_found_whole(shape: str, end: str) -> None:
    value = names.SHAPES[shape](Random(len(shape)))
    found_alone(f"Name: {value}{end}", value)


@pytest.mark.parametrize("particle", ["ibn", "bint"])
@pytest.mark.parametrize("lead", ["Name: ", "Dear "], ids=["label", "greeting"])
def test_ibn_and_bint_stand_between_name_words(lead: str, particle: str) -> None:
    rng = Random(len(particle) + len(lead) + 40)
    value = f"{names.given(rng)} {particle} {names.family(rng)}"
    found_alone(f"{lead}{value},\n", value)


@pytest.mark.parametrize("particle", ["al", "el", "ibn", "bint"])
@pytest.mark.parametrize("lead", ["Name: ", "Dear "], ids=["label", "greeting"])
def test_a_particle_joined_by_a_hyphen_is_part_of_the_family_name(
    lead: str, particle: str
) -> None:
    rng = Random(len(particle) + len(lead))
    value = f"{names.given(rng)} {particle}-{names.family(rng)}"
    found_alone(f"{lead}{value},\n", value)


def test_a_lower_case_word_joined_by_a_hyphen_is_not_a_name_word() -> None:
    value = names.given(Random(28))
    found_alone(f"Name: {value} out-of-office\n", value)


@pytest.mark.parametrize(
    "label",
    ["Surname: ", "Full name: ", "Name: ", "Patient name: "],
    ids=["surname", "full-name", "name", "patient-name"],
)
def test_surname_first_under_a_surname_or_full_name_label(label: str) -> None:
    value = names.surname_first(Random(5))
    found_alone(f"{label}{value}\n", value)


def test_surname_first_under_a_given_name_label_stops_at_the_comma() -> None:
    value = names.surname_first(Random(5))
    found_alone(f"First name: {value}\n", value.split(",")[0])


def test_a_title_cased_word_after_a_comma_is_not_part_of_the_name() -> None:
    value = names.full(Random(6))
    found_alone(f"Name: {value}, Manager\n", value)


@pytest.mark.parametrize(
    "after",
    [" DOB: 1 May", " Medicare 4", " Email: x", " Phone: 0", "\tTFN"],
    ids=["dob-label", "medicare-label", "email-word", "phone-word", "tfn-cell"],
)
def test_a_name_stops_before_another_label(after: str) -> None:
    value = names.full(Random(7))
    found_alone(f"Name: {value}{after}", value)


def test_a_name_does_not_cross_a_line() -> None:
    value = names.full(Random(8))
    other = names.full(Random(9))
    found_alone(f"Name: {value}\n{other} wrote this.", value)


REFUSED = [
    ("Name: N/A", "n-a"),
    ("Name: None", "none"),
    ("Name: NIL", "nil"),
    ("Name: Unknown", "unknown"),
    ("Name: TBC", "tbc"),
    ("Name: TBA", "tba"),
    ("Name: Not Applicable", "not-applicable"),
    ("Next of kin: Not Provided", "not-provided"),
    ("Name: Not Stated", "not-stated"),
    ("Name: Not Known", "not-known"),
    ("Name: Withheld", "withheld"),
    ("Name: Anonymous", "anonymous"),
    ("Name: As Above", "as-above"),
    ("Name: See Above", "see-above"),
    ("Name: See Attached", "see-attached"),
    ("Full name: Required", "required"),
]


@pytest.mark.parametrize("text", [t for t, _ in REFUSED], ids=[i for _, i in REFUSED])
def test_a_placeholder_or_generic_word_is_not_a_name(text: str) -> None:
    assert name_spans(f"{text},\nThanks") == []


@pytest.mark.parametrize(
    "template",
    [
        "I met {} at the clinic on Monday.",
        "{} called about the invoice.",
        "Name: the applicant must sign below",
        "Name:\n{}",
        "File name: {}",
        "Company name: {}",
        "Name of company: {}",
        "Name: {}2",
        "Name: Annual General Meeting Of The Board",
        "The name {} comes from the coast.",
        "Name\tEmail\tPhone\nx\ty\tz",
    ],
    ids=[
        "prose",
        "prose-start",
        "lower-case-after-label",
        "next-line",
        "file-name",
        "company-name",
        "name-of-something",
        "glued-to-digit",
        "more-than-five-words",
        "article-before-name",
        "header-row",
    ],
)
def test_text_that_is_not_a_labelled_name_is_left(template: str) -> None:
    assert name_spans(template.format(names.full(Random(10)))) == []


@pytest.mark.parametrize("stop", ["", "."], ids=["letter", "initial"])
def test_a_lone_letter_or_initial_is_not_a_name(stop: str) -> None:
    letter = names.given(Random(22))[0]
    assert name_spans(f"Name: {letter}{stop}\n") == []


def test_an_email_address_after_a_name_label_is_not_a_name() -> None:
    given, family = names.given(Random(11)), names.family(Random(12))
    local = f"{given}.{family}".encode("ascii", "ignore").decode()
    assert kinds(f"Name: {local}@example.com") == ["EMAIL"]


def test_a_name_loses_an_overlap_to_another_kind() -> None:
    def candidate(kind: str, basis: str) -> Finding:
        return Finding.model_validate(
            {"kind": kind, "start": 0, "end": 10, "basis": basis, "recognizer": "t"}
        )

    winners = resolve_overlaps(
        [candidate("NAME", "label"), candidate("EMAIL", "format")],
        packs=DEFAULT_PACKS,
    )
    assert [f.kind for f in winners] == ["EMAIL"]


@pytest.mark.parametrize("shape", list(names.SHAPES), ids=list(names.SHAPES))
def test_redact_then_rehydrate_is_byte_identical(shape: str) -> None:
    value = names.SHAPES[shape](Random(20))
    text = f"Name: {value}\nSigned.\n"
    redaction = redact(text, scan(text, packs=DEFAULT_PACKS).findings, TAG)
    assert redaction.text == f"Name: [NAME_1_{TAG}]\nSigned.\n"
    restored = rehydrate(redaction.text, redaction.token_map)
    assert restored.text.encode() == text.encode()


def test_no_name_appears_in_the_scan_result() -> None:
    value = names.full(Random(21))
    result = scan(f"Name: {value}\n", packs=DEFAULT_PACKS)
    assert result.counts == {"NAME": 1}
    dumped = result.model_dump_json() + repr(result)
    assert all(word not in dumped for word in value.split())


ADVERSARIAL = {
    "long-run-of-words": lambda: "Name: " + "Aa van Bb de " * 80_000,
    "labels-and-words": lambda: "Name: Aa Bb Cc " * 70_000,
    "one-long-word": lambda: "Name: A" + "a" * 1_000_000,
    "greetings-and-words": lambda: "Dear Aa Bb Cc Dd Ee Ff " * 45_000,
}


def timed_scan(text: str) -> float:
    started = time.perf_counter()
    scan(text, packs=DEFAULT_PACKS)
    return time.perf_counter() - started


def scans_in_linear_time(text: str) -> None:
    """A megabyte scans in about twice the time of half of it, not four times.

    A ratio holds on a slow machine where a fixed limit would not; the fixed
    limit is only a backstop far above any linear run.
    """
    assert len(text) >= 1_000_000
    half = timed_scan(text[: len(text) // 2])
    whole = timed_scan(text)
    assert whole < 3 * half + 0.5
    assert whole < 120


@pytest.mark.parametrize("make", list(ADVERSARIAL.values()), ids=list(ADVERSARIAL))
def test_names_are_found_in_linear_time(make: Callable[[], str]) -> None:
    scans_in_linear_time(make())
