"""Read a synthetic dataset and score systems against its planted spans."""

from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from pydantic import ValidationError

from caesura_trace.benchmark import naive_regex
from caesura_trace.benchmark.metrics import score
from caesura_trace.benchmark.models import (
    BenchCase,
    BenchHeader,
    BenchResult,
    DatasetInfo,
    Percentile,
    Span,
    SystemScore,
)
from caesura_trace.core.packs import kind_order
from caesura_trace.core.ports import ClockPort
from caesura_trace.core.scan import scan
from caesura_trace.packs import DEFAULT_PACKS


class DatasetError(ValueError):
    """A dataset diagnostic with fixed text and a line number when available."""


@dataclass(frozen=True)
class System:
    kinds: tuple[str, ...]
    detect: Callable[[str], tuple[Span, ...]]
    ignored: tuple[str, ...] = ()


def read_cases(path: Path, label: str) -> tuple[tuple[BenchCase, ...], DatasetInfo]:
    raw = path.read_bytes()
    lines = raw.splitlines()
    if not lines:
        raise DatasetError("dataset requires a synthetic header")
    try:
        header = BenchHeader.model_validate_json(lines[0])
    except ValidationError:
        raise DatasetError("invalid synthetic dataset header at line 1") from None
    cases: list[BenchCase] = []
    seen: set[str] = set()
    for line_number, line in enumerate(lines[1:], 2):
        try:
            case = BenchCase.model_validate_json(line)
        except ValidationError:
            raise DatasetError(
                f"invalid benchmark case at line {line_number}"
            ) from None
        if case.id in seen:
            raise DatasetError(f"duplicate benchmark case at line {line_number}")
        cases.append(case)
        seen.add(case.id)
    if not cases:
        raise DatasetError("dataset has no benchmark cases")
    return tuple(cases), DatasetInfo(
        path=label,
        sha256=sha256(raw).hexdigest(),
        seed=header.seed,
        cases=len(cases),
        negatives=sum(case.category == "negative" for case in cases),
        spans=sum(len(case.entities) for case in cases),
    )


def _detect_trace(text: str) -> tuple[Span, ...]:
    return tuple(
        Span(kind=item.kind, start=item.start, end=item.end)
        for item in scan(text, packs=DEFAULT_PACKS).findings
    )


TRACE = System(tuple(kind_order(DEFAULT_PACKS)), _detect_trace)
NAIVE = System(naive_regex.SUPPORTED_KINDS, naive_regex.find)


def _measure(
    cases: tuple[BenchCase, ...], system: System, repeat: int, clock: ClockPort
) -> SystemScore:
    samples: list[int] = []
    predictions: list[tuple[Span, ...]] = []
    for iteration in range(repeat):
        for case in cases:
            start = clock.monotonic_ns()
            found = system.detect(case.text)
            samples.append(clock.monotonic_ns() - start)
            if iteration == 0:
                predictions.append(found)
    samples.sort()
    count = len(samples)
    latency: dict[Percentile, float] = {
        "p50": samples[(count * 50 + 99) // 100 - 1] / 1_000_000,
        "p95": samples[(count * 95 + 99) // 100 - 1] / 1_000_000,
    }
    result = score(cases, predictions, system.kinds, latency)
    return result.model_copy(update={"ignored_entity_types": system.ignored})


def run(
    result: BenchResult,
    cases: tuple[BenchCase, ...],
    systems: dict[str, System],
    clock: ClockPort,
) -> BenchResult:
    """Time and score detectors with the supplied provenance and clock."""
    scores = result.systems.copy()
    for name, system in systems.items():
        scores[name] = _measure(cases, system, result.repeat, clock)
    return result.model_copy(update={"systems": scores})
