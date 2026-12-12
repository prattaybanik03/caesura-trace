"""SYNTHETIC: seeded identifiers planted among generated Unicode text."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from caesura_trace.core.models import Finding
from caesura_trace.core.scan import resolve_overlaps, scan
from caesura_trace.packs import DEFAULT_PACKS
from tests.trace.test_overlaps import candidate
from tests.trace.test_recognizers import KINDS, written_forms


@pytest.mark.parametrize("kind", KINDS)
@given(seed=st.integers(), before=st.text(max_size=40), after=st.text(max_size=40))
def test_planted_span(kind: str, seed: int, before: str, after: str) -> None:
    label, value = written_forms(seed)[kind][0]
    prefix = f"{before}\U0001f642\u0301\n{label}"
    start = len(prefix)
    end = start + len(value)
    text = f"{prefix}{value};\n{after}"
    found = scan(text, packs=DEFAULT_PACKS).findings
    assert any((f.kind, f.start, f.end) == (kind, start, end) for f in found)


@given(
    seed=st.integers(), side=st.booleans(), adjacent=st.sampled_from("a\u00e9\u0663")
)
def test_invalid_word_boundary(seed: int, side: bool, adjacent: str) -> None:
    label, value = written_forms(seed)["AU_TFN"][0]
    joined = adjacent + value if side else value + adjacent
    assert "AU_TFN" not in scan(label + joined, packs=DEFAULT_PACKS).counts


@given(st.lists(st.tuples(st.integers(0, 100), st.integers(1, 50)), max_size=80))
def test_overlap_index_matches_direct_comparison(spans: list[tuple[int, int]]) -> None:
    findings = [candidate(start, start + length) for start, length in spans]
    expected: list[Finding] = []
    for finding in sorted(findings, key=lambda f: (f.start - f.end, f.start)):
        if not any(finding.start < f.end and f.start < finding.end for f in expected):
            expected.append(finding)
    assert resolve_overlaps(findings, packs=DEFAULT_PACKS) == tuple(
        sorted(expected, key=lambda f: f.start)
    )
