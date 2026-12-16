"""Scan text and resolve competing spans without retaining input values."""

from bisect import bisect_left
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Sequence
from math import inf

from caesura_trace.core.fold import FoldedText, zero_width_at
from caesura_trace.core.models import Basis, Finding, KindKey, ScanResult
from caesura_trace.core.names import NAME_KIND
from caesura_trace.core.packs import Pack, kind_order
from caesura_trace.core.policy import LabelIndex
from caesura_trace.core.ports import NerPort
from caesura_trace.core.recognizers import RANKED_LAST, recognize, value_key

_BASIS_ORDER: dict[Basis, int] = {"checksum": 0, "label": 1, "format": 2}
# A view of the text, its labels, the spans to read (None for all of it) and
# the way back to the text's own offsets (None when they are the same).
_View = tuple[
    str,
    LabelIndex,
    Sequence[tuple[int, int] | None],
    Callable[[int, int], tuple[int, int]] | None,
]


def resolve_overlaps(
    findings: Iterable[Finding],
    *,
    packs: Sequence[Pack],
    text: str | None = None,
    labels: LabelIndex | None = None,
    named: Callable[[Finding], KindKey | None] | None = None,
) -> tuple[Finding, ...]:
    """Keep the highest-ranked non-overlapping spans from enabled kinds.

    When text is omitted, label distances tie. With text, spans must fit
    within it. Offsets are half-open, so adjacent spans can both survive.
    named gives the kind whose own label first named a finding's value, if
    one did: a finding without a label of its own then defers to that kind.
    """
    order = {kind: i for i, kind in enumerate(kind_order(packs))}
    if text is not None and labels is None:
        labels = LabelIndex(text)
    marks = [] if text is None else zero_width_at(text)

    # A kind that ranks last (RANKED_LAST) loses to every other kind. Then a
    # kind whose own label is in reach comes first. Then a span read across
    # a zero-width character outranks a part of it: the character sits inside
    # a value. Then the nearer own label: an NDIS number after its label stays
    # NDIS though it passes a checksum and a TFN label sits earlier on its
    # line. Without a label, the kind that named the value elsewhere comes
    # first. Then the stronger basis. A name loses to every other kind but
    # those that rank last: it never swallows a number or an address.
    def rank(
        finding: Finding,
    ) -> tuple[bool, bool, bool, bool, bool, float, int, int, int, int]:
        distance = (
            None
            if labels is None
            else labels.distance(finding.kind, finding.start, finding.end)
        )
        index = bisect_left(marks, finding.start)
        namer = None if distance is not None or named is None else named(finding)
        return (
            finding.kind in RANKED_LAST,
            distance is None,
            finding.kind == NAME_KIND,
            index == len(marks) or marks[index] >= finding.end,
            namer not in (None, finding.kind),
            inf if distance is None else distance,
            _BASIS_ORDER[finding.basis],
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


def cover_overlaps(
    findings: Sequence[Finding], candidates: Iterable[Finding]
) -> tuple[Finding, ...]:
    """Stretch the winners so no character of a candidate they beat is left.

    findings are the sorted, disjoint winners among candidates. A candidate
    that lost to an overlapping winner can reach past it: an email address
    around a TFN, a phone number's prefix before one. Each run of its
    characters no winner covers goes to the winner that ends where the run
    starts, or else to the one that starts where it ends. The spans stay
    sorted and disjoint.
    """
    runs: list[list[int]] = []  # the candidates' spans, merged where they touch
    for start, end in sorted((f.start, f.end) for f in candidates):
        if runs and start <= runs[-1][1]:
            runs[-1][1] = max(runs[-1][1], end)
        else:
            runs.append([start, end])
    covered = list(findings)
    index = 0
    for run_start, run_end in runs:
        first = index
        cursor = run_start
        while index < len(covered) and covered[index].start < run_end:
            winner = covered[index]
            if winner.start > cursor:
                if index > first:
                    covered[index - 1] = covered[index - 1].model_copy(
                        update={"end": winner.start}
                    )
                else:
                    covered[index] = winner.model_copy(update={"start": cursor})
            cursor = winner.end
            index += 1
        if index > first and cursor < run_end:
            covered[index - 1] = covered[index - 1].model_copy(update={"end": run_end})
    return tuple(covered)


def scan(text: str, *, packs: Sequence[Pack], ner: NerPort | None = None) -> ScanResult:
    """Find enabled identifiers and return winner offsets and counts by kind.

    The recognizers read the folded views of the text (see core/fold.py): a
    value written with other digits, dashes or spaces is found as if written
    in ASCII. When the text holds zero-width characters, both views are
    read: the aligned one, where such a character beside a value parts it
    from its neighbour, and the joined one, where one inside a value is
    read as nothing. Offsets are into text as given.
    """
    folded = FoldedText(text)
    date_orders = frozenset(order for pack in packs for order in pack.date_orders)
    labels = LabelIndex(folded.aligned)
    # The joined view is read only on the lines that hold a zero-width
    # character: elsewhere it is the aligned view.
    views: list[_View] = [(folded.aligned, labels, [None], None)]
    if folded.text is not folded.aligned:
        lines = folded.break_lines()
        views.append((folded.text, LabelIndex(folded.text), lines, folded.to_original))

    def found(kinds: Iterable[str], known: dict[str, set[str]]) -> Iterator[Finding]:
        for view, view_labels, spans, move in views:
            hits = (
                finding
                for kind in kinds
                for span in spans
                for finding in recognize(
                    view,
                    kind,
                    date_orders,
                    view_labels,
                    known.get(kind, frozenset()),
                    span,
                )
            )
            yield from hits if move is None else _moved(hits, move)

    candidates = list(found(kind_order(packs), {}))
    if ner is not None:
        candidates.extend(ner.find(text))
    findings = resolve_overlaps(
        candidates, packs=packs, text=folded.aligned, labels=labels
    )

    def key(finding: Finding) -> str:
        return value_key(
            finding.kind, FoldedText(text[finding.start : finding.end]).text
        )

    # A value found once is found wherever it repeats, label or not, and a
    # copy without its own label takes the kind of the first copy found
    # beside one. The keys are of the folded value, and live only for this
    # call, as the text does.
    known: dict[str, set[str]] = {}
    namers: dict[str, KindKey] = {}
    for finding in findings:
        known.setdefault(finding.kind, set()).add(key(finding))
        if labels.distance(finding.kind, finding.start, finding.end) is not None:
            namers.setdefault(key(finding), finding.kind)
    seen = {(f.kind, f.start, f.end) for f in candidates}
    repeats = [
        finding
        for finding in found(known, known)
        if (finding.kind, finding.start, finding.end) not in seen
    ]
    if repeats or namers:
        findings = resolve_overlaps(
            [*candidates, *repeats],
            packs=packs,
            text=folded.aligned,
            labels=labels,
            named=lambda finding: namers.get(key(finding)),
        )
    enabled = frozenset(kind_order(packs))
    findings = cover_overlaps(
        findings,
        (
            f
            for f in (*candidates, *repeats)
            if f.kind in enabled and f.end <= len(text)
        ),
    )
    return ScanResult(findings=findings, counts=dict(Counter(f.kind for f in findings)))


def _moved(
    findings: Iterable[Finding], move: Callable[[int, int], tuple[int, int]]
) -> Iterator[Finding]:
    """The findings at their spans in the original text."""
    for finding in findings:
        start, end = move(finding.start, finding.end)
        yield finding.model_copy(update={"start": start, "end": end})
