"""SYNTHETIC: repeated values come from seeded generators; IDs name kinds only."""

import random

import pytest

from caesura_trace.core.scan import scan
from caesura_trace.packs import DEFAULT_PACKS
from tests.trace.test_checksums import make_tfn
from tests.trace.test_recognizers import grouped, written_forms


def kinds_at(text: str) -> list[tuple[str, int]]:
    return [(f.kind, f.start) for f in scan(text, packs=DEFAULT_PACKS).findings]


@pytest.mark.parametrize(
    "kind", ["AU_TFN", "AU_ACN", "AU_MEDICARE", "AU_DVA", "AU_BSB", "AU_NDIS", "DOB"]
)
def test_a_found_value_is_found_where_it_repeats(kind: str) -> None:
    label, value = written_forms(7)[kind][0]
    assert label  # the first written form of each kind carries its label
    first = f"{label}{value}"
    text = f"{first}\nnoted again: {value}."
    repeat = text.rindex(value)
    assert kinds_at(text) == [(kind, len(label)), (kind, repeat)]


def test_a_repeat_may_be_written_another_way() -> None:
    value = make_tfn(random.Random(13))
    spaced = grouped(value, 3, 3, 3)
    text = f"TFN: {spaced}\nsee {value}"
    assert kinds_at(text) == [("AU_TFN", 5), ("AU_TFN", text.rindex(value))]


def test_only_found_values_repeat() -> None:
    rng = random.Random(14)
    value, other = make_tfn(rng), make_tfn(rng)
    text = f"TFN: {value}\nsee {other}"
    assert kinds_at(text) == [("AU_TFN", 5)]


def test_a_repeat_keeps_its_own_kind() -> None:
    _, value = written_forms(7)["AU_BSB"][0]
    text = f"BSB: {value}\nref {value}0"
    assert kinds_at(text) == [("AU_BSB", 5)]
