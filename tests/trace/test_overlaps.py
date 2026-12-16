"""SYNTHETIC: any identifier used in an overlap is generated from a seed."""

import random
from collections.abc import Callable

import pytest

from caesura_trace.core.checksums import valid_tfn
from caesura_trace.core.models import Basis, Finding, KindKey
from caesura_trace.core.scan import cover_overlaps, resolve_overlaps, scan
from caesura_trace.packs import DEFAULT_PACKS
from tests.trace.test_checksums import make_acn, make_ihi, make_tfn
from tests.trace.test_recognizers import grouped, written_forms


def candidate(
    start: int, end: int, kind: KindKey = "AU_ACN", basis: Basis = "checksum"
) -> Finding:
    return Finding(kind=kind, start=start, end=end, basis=basis, recognizer="test")


@pytest.mark.parametrize(
    ("labels", "winner"),
    [
        ("ACN", "AU_ACN"),
        ("TFN: ACN:", "AU_ACN"),
        ("ACN: TFN:", "AU_TFN"),
        ("", "AU_TFN"),
    ],
    ids=["acn-only", "acn-nearest", "tfn-nearest", "pack-order"],
)
def test_same_dual_valid_value_with_different_labels(labels: str, winner: str) -> None:
    rng = random.Random(7)
    value = next(value for _ in range(1000) if valid_tfn(value := make_acn(rng)))
    text = f"{labels} {grouped(value, 3, 3, 3)}"
    result = scan(text, packs=DEFAULT_PACKS)
    assert tuple(f.kind for f in result.findings) == (winner,)
    assert result == scan(text, packs=DEFAULT_PACKS)


def dual_ndis(rng: random.Random, passes: Callable[[str], bool] = valid_tfn) -> str:
    """An NDIS number whose digits also pass another kind's check."""
    return next(
        value for _ in range(10_000) if passes(value := f"43{rng.randrange(10**7):07d}")
    )


@pytest.mark.parametrize(
    ("first", "second"),
    [("AU_TFN", "AU_NDIS"), ("AU_NDIS", "AU_TFN")],
    ids=["ndis-label-nearest", "tfn-label-nearest"],
)
@pytest.mark.parametrize("spaced", [False, True], ids=["compact", "spaced"])
def test_the_nearest_own_label_decides_the_kind(
    first: KindKey, second: KindKey, spaced: bool
) -> None:
    # The last value passes both kinds' rules; both labels sit before it on
    # its line. The nearer one names it.
    rng = random.Random(11)
    values = {"AU_TFN": make_tfn(rng), "AU_NDIS": dual_ndis(rng)}
    claimed = dual_ndis(rng)
    if spaced:
        values = {kind: grouped(value, 3, 3, 3) for kind, value in values.items()}
        claimed = grouped(claimed, 3, 3, 3)
    labels = {"AU_TFN": "TFN: ", "AU_NDIS": "NDIS: "}
    text = f"{labels[first]}{values[first]} {labels[second]}{claimed}"
    result = scan(text, packs=DEFAULT_PACKS)
    assert tuple(f.kind for f in result.findings) == (first, second)


def test_ihi_not_reported_as_shorter_number() -> None:
    value = grouped(make_ihi(random.Random(7)), 4, 4, 4, 4)
    text = f"TFN: Medicare: {value}"
    assert scan(text, packs=DEFAULT_PACKS).counts == {"AU_IHI": 1}


def test_ihi_span_beats_shorter_checksum_spans_inside_it() -> None:
    ihi = candidate(0, 19, "AU_IHI")
    inside = (candidate(0, 11, "AU_TFN"), candidate(5, 17, "AU_MEDICARE"))
    assert resolve_overlaps((*inside, ihi), packs=DEFAULT_PACKS) == (ihi,)


def test_distance_breaks_tie_at_different_starts() -> None:
    text = "ACN: TFN:             "
    earlier = candidate(10, 20)
    nearer = candidate(11, 14, "AU_TFN")
    assert resolve_overlaps((earlier, nearer), packs=DEFAULT_PACKS, text=text) == (
        nearer,
    )


def test_no_text_ties_label_distance_and_prefers_length() -> None:
    longer = candidate(3, 10)
    shorter = candidate(2, 8, "AU_TFN")
    assert resolve_overlaps((shorter, longer), packs=DEFAULT_PACKS) == (longer,)


def test_equal_length_prefers_earlier_start_before_pack_order() -> None:
    earlier = candidate(2, 9)
    later = candidate(3, 10, "AU_TFN")
    assert resolve_overlaps((later, earlier), packs=DEFAULT_PACKS) == (earlier,)


@pytest.mark.parametrize(
    ("strong", "weak"),
    [("checksum", "label"), ("label", "format")],
)
def test_basis_precedes_length(strong: Basis, weak: Basis) -> None:
    winner = candidate(2, 5, basis=strong)
    loser = candidate(1, 7, basis=weak)
    assert resolve_overlaps((loser, winner), packs=DEFAULT_PACKS) == (winner,)


def test_chain_only_winners_block_and_adjacency_survives() -> None:
    first, middle, last = (candidate(0, 4), candidate(3, 7), candidate(6, 10))
    adjacent = candidate(10, 12)
    assert resolve_overlaps((middle, last, adjacent, first), packs=DEFAULT_PACKS) == (
        first,
        last,
        adjacent,
    )


def tfn_inside(rng: random.Random, first: str) -> str:
    """Nine digits that start with first and pass the TFN checksum."""
    return next(
        value
        for _ in range(10_000)
        if valid_tfn(value := f"{first}{rng.randrange(10**8):08d}")
    )


@pytest.mark.parametrize("kind", ["EMAIL", "AU_PHONE"], ids=["email", "phone"])
def test_no_part_of_a_value_holding_a_stronger_one_stays_in_clear(kind: str) -> None:
    # A TFN, which outranks it by checksum, sits inside an email address or a
    # phone number. The mask still covers every character of the outer value.
    rng = random.Random(9)
    if kind == "EMAIL":
        outer = f"{grouped(tfn_inside(rng, '1'), 3, 3, 3, sep='-')}@example.com"
    else:
        outer = f"+61 (0) {grouped(tfn_inside(rng, '4'), 3, 3, 3)}"
    text = f"write to {outer} today"
    start, end = text.index(outer), text.index(outer) + len(outer)
    findings = scan(text, packs=DEFAULT_PACKS).findings
    assert [(f.start, f.end) for f in findings] == [(start, end)]


def test_a_gap_between_winners_goes_to_the_one_before_it() -> None:
    first, middle, last = (candidate(0, 4), candidate(3, 7), candidate(6, 10))
    outer = candidate(12, 20, "EMAIL", "format")
    inner = candidate(14, 17, "AU_TFN")
    assert cover_overlaps((first, last, inner), (middle, outer)) == (
        candidate(0, 6),
        last,
        candidate(12, 20, "AU_TFN"),
    )


class FakeNer:
    def __init__(self, *findings: Finding) -> None:
        self.findings = findings

    def find(self, text: str) -> tuple[Finding, ...]:
        return self.findings


def test_ner_competes_and_scan_keeps_declared_in_range_findings() -> None:
    _, email = written_forms(7)["EMAIL"][0]
    text = email + "; marker"
    ner = FakeNer(
        candidate(0, len(email), "AU_DVA", "label"),
        candidate(len(email) + 2, len(text), "AU_BSB", "label"),
        candidate(len(email) + 2, len(text), "ZZ_UNLOADED", "checksum"),
        candidate(0, len(text) + 1, "AU_TFN", "checksum"),
    )
    assert scan(text, packs=DEFAULT_PACKS, ner=ner).counts == {"AU_DVA": 1, "AU_BSB": 1}
