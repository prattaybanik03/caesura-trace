"""SYNTHETIC: every name is drawn from tests/trace/synthetic_names.py by seed.

Test IDs name the case, never a name.
"""

from __future__ import annotations

from collections.abc import Callable
from random import Random

import pytest

from caesura_trace.core.redact import redact, rehydrate
from caesura_trace.core.scan import scan
from caesura_trace.packs import DEFAULT_PACKS
from tests.trace import synthetic_names as names
from tests.trace.test_names import TAG, name_spans, scans_in_linear_time


def test_a_labelled_full_name_is_found_where_it_repeats() -> None:
    value = names.full(Random(13))
    text = f"Name: {value}\nNotes: {value} rang. Later {value.upper()} wrote."
    starts = [text.index(value), text.index(value, 10), text.index(value.upper())]
    assert name_spans(text) == [(s, s + len(value)) for s in starts]


@pytest.mark.parametrize(
    "change", [str.lower, str.swapcase], ids=["lower-case", "swapped-case"]
)
def test_a_labelled_full_name_repeats_in_any_case(change: Callable[[str], str]) -> None:
    value = names.full(Random(17))
    copy = change(value)
    text = f"Name: {value}\nNotes: {copy} rang."
    repeat = text.index(copy, 10)
    assert name_spans(text) == [(6, 6 + len(value)), (repeat, repeat + len(copy))]


def test_a_surname_first_name_repeats_in_given_first_order() -> None:
    rng = Random(14)
    first, last = names.given(rng), names.family(rng)
    text = f"Surname: {last.upper()}, {first}\nSeen: {first} {last} today."
    repeat = text.index(f"{first} {last}")
    assert name_spans(text)[1] == (repeat, repeat + len(first) + len(last) + 1)


def test_a_one_word_labelled_name_is_not_repeated() -> None:
    value = names.family(Random(15))
    text = f"Surname: {value}\nThe {value} account is closed."
    assert len(name_spans(text)) == 1


def test_a_repeat_inside_a_longer_name_is_not_found() -> None:
    value = names.full(Random(16))
    text = f"Name: {value}\nAlso {value}-Jones and {value}son."
    assert len(name_spans(text)) == 1


@pytest.mark.parametrize("shape", list(names.SHAPES), ids=list(names.SHAPES))
def test_a_letter_with_repeats_round_trips_byte_identical(shape: str) -> None:
    rng = Random(20)
    value = names.SHAPES[shape](rng)
    other = names.full(rng)
    text = f"Dear {value},\nName: {other}\nRegards, {other}\n"
    result = scan(text, packs=DEFAULT_PACKS)
    redaction = redact(text, result.findings, TAG)
    assert value not in redaction.text
    assert other not in redaction.text
    assert f"[NAME_1_{TAG}]" in redaction.text
    restored = rehydrate(redaction.text, redaction.token_map)
    assert restored.text.encode() == text.encode()


def test_repeats_are_found_in_linear_time() -> None:
    scans_in_linear_time("Name: Aa Bb\n" * 90_000)
