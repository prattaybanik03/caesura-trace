"""SYNTHETIC: repeated values come from seeded generators; IDs name kinds only."""

import random
from collections.abc import Callable

import pytest

from caesura_trace.core.checksums import valid_acn, valid_tfn
from caesura_trace.core.recognizers import value_key
from caesura_trace.core.scan import scan
from caesura_trace.packs import DEFAULT_PACKS
from tests.trace.test_checksums import make_tfn
from tests.trace.test_overlaps import dual_ndis
from tests.trace.test_recognizers import grouped, written_forms


def recognize_one(form: str) -> str:
    """The kind of the one finding that spans the whole of form."""
    (finding,) = scan(form, packs=DEFAULT_PACKS).findings
    assert (finding.start, finding.end) == (0, len(form))
    return finding.kind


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


@pytest.mark.parametrize(
    "passes", [valid_tfn, valid_acn], ids=["tfn-checksum", "acn-checksum"]
)
@pytest.mark.parametrize("spaced", [False, True], ids=["compact", "spaced"])
def test_a_repeat_takes_the_kind_of_its_first_labelled_copy(
    passes: Callable[[str], bool], spaced: bool
) -> None:
    value = dual_ndis(random.Random(5), passes)
    if spaced:
        value = grouped(value, 3, 3, 3)
    text = f"NDIS: {value}\nsee {value}\nand {value}"
    repeats = [text.index(value, 7), text.rindex(value)]
    assert kinds_at(text) == [("AU_NDIS", 6), *(("AU_NDIS", at) for at in repeats)]


def test_an_earlier_unlabelled_copy_takes_the_labelled_kind() -> None:
    value = grouped(dual_ndis(random.Random(6)), 3, 3, 3)
    text = f"see {value}\nNDIS: {value}"
    assert kinds_at(text) == [("AU_NDIS", 4), ("AU_NDIS", text.rindex(value))]


@pytest.mark.parametrize("area", ["4", "2", "3", "7", "8"])
def test_phone_repeats_share_one_key_in_every_prefix(area: str) -> None:
    # Nine digits after the leading zero, which no TFN or ACN check claims.
    rng = random.Random(int(area))
    rest = next(
        rest
        for _ in range(100)
        if not (
            valid_tfn(rest := f"{area}{rng.randrange(10**8):08d}") or valid_acn(rest)
        )
    )
    spaced = grouped(rest, 3, 3, 3) if area == "4" else grouped(rest, 1, 4, 4)
    forms = [
        f"0{rest}",
        f"0{spaced}",
        f"+61{rest}",
        f"+61 {spaced}",
        f"+61 (0) {spaced}",
        f"+61(0){rest}",
    ]
    if area != "4":
        forms.append(f"(0{area}) {spaced[2:]}")
    for form in forms:
        assert recognize_one(form) == "AU_PHONE"
    assert len({value_key("AU_PHONE", form) for form in forms}) == 1
