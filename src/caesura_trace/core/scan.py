"""Scan text and resolve competing spans without retaining input values."""

from bisect import bisect_left
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Sequence
from math import inf

from caesura_trace.core.fold import FoldedText
from caesura_trace.core.models import Basis, Finding, ScanResult
from caesura_trace.core.packs import Pack, kind_order
from caesura_trace.core.policy import LabelIndex
from caesura_trace.core.ports import NerPort
from caesura_trace.core.recognizers import recognize, value_key

_BASIS_ORDER: dict[Basis, int] = {"checksum": 0, "label": 1, "format": 2}


def resolve_overlaps(
    findings: Iterable[Finding],
    *,
    packs: Sequence[Pack],
    text: str | None = None,
    labels: LabelIndex | None = None,
) -> tuple[Finding, ...]:
    """Keep the highest-ranked non-overlapping spans from enabled kinds.

    When text is omitted, label distances tie. With text, spans must fit
    within it. Offsets are half-open, so adjacent spans can both survive.
    """
    order = {kind: i for i, kind in enumerate(kind_order(packs))}
    if text is not None and labels is None:
        labels = LabelIndex(text)

    # A kind whose own label is in reach comes first, then the stronger basis:
    # an NDIS number beside its label stays NDIS though it passes a checksum.
    def rank(finding: Finding) -> tuple[bool, int, float, int, int, int]:
        distance = (
            None if labels is None else labels.distance(finding.kind, finding.start)
        )
        return (
            distance is None,
            _BASIS_ORDER[finding.basis],
            inf if distance is None else distance,
            finding.start - finding.end,
            finding.start,
            order[finding.kind],
        )

    ranked = sorted(
        (
            f
            for f in findings
            if f.kind in order and (text is None or f.end <= len(text))
        ),
        key=rank,
    )
    starts = sorted({f.start for f in ranked})
    # A Fenwick tree of maximum winner ends indexed by start. Its prefix
    # query finds any winner crossing the candidate's start among winners
    # starting before its end. Each query and insertion is logarithmic.
    ends = [0] * (len(starts) + 1)
    winners = []
    for finding in ranked:
        index = bisect_left(starts, finding.end)
        while index and ends[index] <= finding.start:
            index -= index & -index
        if index:
            continue
        winners.append(finding)
        index = bisect_left(starts, finding.start) + 1
        while index < len(ends):
            ends[index] = max(ends[index], finding.end)
            index += index & -index
    return tuple(sorted(winners, key=lambda f: f.start))


def scan(text: str, *, packs: Sequence[Pack], ner: NerPort | None = None) -> ScanResult:
    """Find enabled identifiers and return winner offsets and counts by kind.

    The recognizers read the folded text (see core/fold.py): a value written
    with other digits, dashes or spaces, or with zero-width characters inside
    it, is found as if written in ASCII. Offsets are into text as given.
    """
    folded = FoldedText(text)
    date_orders = frozenset(order for pack in packs for order in pack.date_orders)
    labels = LabelIndex(folded.text)
    candidates = [
        finding
        for kind in kind_order(packs)
        for finding in recognize(folded.text, kind, date_orders, labels)
    ]
    if ner is not None:
        candidates.extend(_moved(ner.find(text), folded.to_folded))
    findings = resolve_overlaps(
        candidates, packs=packs, text=folded.text, labels=labels
    )
    # A value found once is found wherever it repeats, label or not. The keys
    # live only for this call, as the text does.
    known: dict[str, set[str]] = {}
    for finding in findings:
        key = value_key(finding.kind, folded.text[finding.start : finding.end])
        known.setdefault(finding.kind, set()).add(key)
    seen = {(f.kind, f.start, f.end) for f in candidates}
    repeats = [
        finding
        for kind, keys in known.items()
        for finding in recognize(folded.text, kind, date_orders, labels, keys)
        if (finding.kind, finding.start, finding.end) not in seen
    ]
    if repeats:
        findings = resolve_overlaps(
            [*candidates, *repeats], packs=packs, text=folded.text, labels=labels
        )
    if folded.text is not text:
        findings = tuple(_moved(findings, folded.to_original))
    return ScanResult(findings=findings, counts=dict(Counter(f.kind for f in findings)))


def _moved(
    findings: Iterable[Finding], move: Callable[[int, int], tuple[int, int]]
) -> Iterator[Finding]:
    """The findings at their spans in the other text; any left empty is dropped."""
    for finding in findings:
        start, end = move(finding.start, finding.end)
        if start < end:
            yield finding.model_copy(update={"start": start, "end": end})
