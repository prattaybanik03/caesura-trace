"""Validated benchmark inputs and saved results."""

from typing import Annotated, Literal

from pydantic import ConfigDict, Field, model_validator

from caesura_trace.core.models import (
    Frozen,
    KindKey,
    PolicyVersion,
    Sha256Hex,
    UtcTimestamp,
)

Nonnegative = Annotated[int, Field(ge=0)]
Ratio = Annotated[float, Field(ge=0, le=1)]
Percentile = Literal["p50", "p95"]


class Span(Frozen):
    model_config = ConfigDict(strict=True)
    kind: KindKey
    start: Nonnegative
    end: int = Field(gt=0)

    @model_validator(mode="after")
    def _ordered(self) -> "Span":
        if self.start >= self.end:
            raise ValueError("invalid span order")
        return self


class BenchHeader(Frozen):
    model_config = ConfigDict(strict=True)
    schema_id: Literal["caesura-bench-case/2"] = Field(alias="schema")
    synthetic: Literal[True]
    seed: int
    note: str = Field(repr=False)
    generator: Literal["bench/generate.py"]


class BenchCase(Frozen):
    model_config = ConfigDict(strict=True)
    id: str = Field(min_length=1, repr=False)
    category: Literal[
        "clinical",
        "tax",
        "legal",
        "retail",
        "table",
        "form",
        "json",
        "prose",
        "noisy",
        "names",
        "documents",
        "negative",
    ]
    text: str = Field(repr=False)
    entities: tuple[Span, ...]

    @model_validator(mode="after")
    def _check_entities(self) -> "BenchCase":
        if (self.category == "negative") != (not self.entities):
            raise ValueError("inconsistent negative case")
        if any(span.end > len(self.text) for span in self.entities):
            raise ValueError("span outside case")
        if len({(s.kind, s.start, s.end) for s in self.entities}) != len(self.entities):
            raise ValueError("duplicate span")
        return self


class KindScore(Frozen):
    precision: Ratio
    recall: Ratio
    f1: Ratio
    true_positives: Nonnegative
    false_positives: Nonnegative
    false_negatives: Nonnegative


class SystemScore(Frozen):
    supported_kinds: tuple[KindKey, ...]
    precision: Ratio
    recall: Ratio
    f1: Ratio
    false_positive_rate: Ratio
    latency_ms: dict[Percentile, Annotated[float, Field(ge=0, allow_inf_nan=False)]]
    per_kind: dict[KindKey, KindScore]
    ignored_entity_types: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _latency_keys(self) -> "SystemScore":
        if self.latency_ms.keys() != {"p50", "p95"}:
            raise ValueError("both latency percentiles are required")
        return self


class DatasetInfo(Frozen):
    path: str
    sha256: Sha256Hex
    seed: int
    cases: Nonnegative
    negatives: Nonnegative
    spans: Nonnegative


class BenchResult(Frozen):
    command: str
    commit: Sha256Hex | Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
    dirty: bool
    generated_at: UtcTimestamp
    policy_version: PolicyVersion
    repeat: int = Field(gt=0)
    dataset: DatasetInfo
    environment: dict[str, str]
    systems: dict[str, SystemScore | Literal["not run"]]
