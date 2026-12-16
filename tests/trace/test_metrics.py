"""SYNTHETIC cases use repeated letters and planted offsets."""

import pytest

from caesura_trace.benchmark.metrics import score
from caesura_trace.benchmark.models import BenchCase, Percentile, Span

_TIMING: dict[Percentile, float] = {"p50": 0, "p95": 0}


def test_exact_micro_average_and_negative_case_rate() -> None:
    first = Span(kind="EMAIL", start=0, end=1)
    second = Span(kind="DOB", start=2, end=3)
    unsupported = Span(kind="AU_TFN", start=4, end=5)
    positive = BenchCase(
        id="positive",
        category="tax",
        text="x" * 5,
        entities=(first, second, unsupported),
    )
    negative = BenchCase(id="negative", category="negative", text="x" * 5, entities=())
    shifted = Span(kind="DOB", start=1, end=3)
    wrong_kind = Span(kind="DOB", start=0, end=1)
    result = score(
        [positive, negative, negative],
        [(first, shifted, wrong_kind, unsupported), (first, second), (unsupported,)],
        ("EMAIL", "DOB", "AU_ABN"),
        _TIMING,
    )
    assert result.precision == pytest.approx(1 / 5)
    assert result.recall == pytest.approx(1 / 2)
    assert result.f1 == pytest.approx(2 / 7)
    assert result.false_positive_rate == 0.5
    assert set(result.per_kind) == {"EMAIL", "DOB", "AU_ABN"}
    assert result.per_kind["EMAIL"].precision == 0.5
    assert result.per_kind["DOB"].false_positives == 3
    assert result.per_kind["DOB"].false_negatives == 1


def test_zero_denominators() -> None:
    result = score([], [], ("EMAIL",), _TIMING)
    assert result.precision == result.recall == result.f1 == 0
    assert result.false_positive_rate == result.per_kind["EMAIL"].f1 == 0


def test_duplicate_prediction_is_one_hit_and_one_false_positive() -> None:
    span = Span(kind="EMAIL", start=0, end=1)
    case = BenchCase(id="positive", category="tax", text="x", entities=(span,))
    result = score([case], [(span, span)], ("EMAIL",), _TIMING)
    assert result.per_kind["EMAIL"].true_positives == 1
    assert result.per_kind["EMAIL"].false_positives == 1
