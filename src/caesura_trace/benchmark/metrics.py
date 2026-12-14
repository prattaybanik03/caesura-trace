"""Score exact kind and offsets. Every metric with a zero denominator is zero."""

from collections import Counter
from collections.abc import Iterable, Sequence

from caesura_trace.benchmark.models import (
    BenchCase,
    KindScore,
    Percentile,
    Span,
    SystemScore,
)


def _ratio(numerator: int, denominator: int) -> float:
    return numerator / denominator if denominator else 0.0


def _scores(tp: int, fp: int, fn: int) -> KindScore:
    return KindScore(
        precision=_ratio(tp, tp + fp),
        recall=_ratio(tp, tp + fn),
        f1=_ratio(2 * tp, 2 * tp + fp + fn),
        true_positives=tp,
        false_positives=fp,
        false_negatives=fn,
    )


def _within(spans: Iterable[Span], kinds: set[str]) -> Counter[tuple[str, int, int]]:
    return Counter((s.kind, s.start, s.end) for s in spans if s.kind in kinds)


def score(
    cases: Sequence[BenchCase],
    predictions: Iterable[Sequence[Span]],
    supported_kinds: tuple[str, ...],
    latency_ms: dict[Percentile, float],
) -> SystemScore:
    """Micro-average spans over supported kinds and count flagged negative cases."""
    kinds = set(supported_kinds)
    hits: Counter[str] = Counter()
    found_counts: Counter[str] = Counter()
    true_counts: Counter[str] = Counter()
    negatives = flagged = 0
    for case, predicted in zip(cases, predictions, strict=True):
        expected = _within(case.entities, kinds)
        found = _within(predicted, kinds)
        for (kind, _, _), count in (expected & found).items():
            hits[kind] += count
        for (kind, _, _), count in found.items():
            found_counts[kind] += count
        for (kind, _, _), count in expected.items():
            true_counts[kind] += count
        if case.category == "negative":
            negatives += 1
            flagged += bool(found)
    per_kind = {
        k: _scores(hits[k], found_counts[k] - hits[k], true_counts[k] - hits[k])
        for k in supported_kinds
    }
    tp = hits.total()
    overall = _scores(tp, found_counts.total() - tp, true_counts.total() - tp)
    return SystemScore(
        supported_kinds=supported_kinds,
        precision=overall.precision,
        recall=overall.recall,
        f1=overall.f1,
        false_positive_rate=_ratio(flagged, negatives),
        latency_ms=latency_ms,
        per_kind=per_kind,
    )
