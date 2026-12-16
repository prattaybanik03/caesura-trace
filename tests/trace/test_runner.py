"""SYNTHETIC dataset and benchmark boundary checks."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import get_args

import pytest
from bench.generate import Category
from pydantic import ValidationError

from caesura_trace.benchmark import cli, runner
from caesura_trace.benchmark.models import BenchCase, BenchResult, SystemScore
from tests.trace.fakes import FixedClock

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "bench" / "data" / "cases.jsonl"
COMMIT = "a" * 40


def test_real_dataset_and_deterministic_rerun(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "result.json"
    monkeypatch.setattr(cli, "_provenance", lambda: (ROOT, COMMIT, False))
    start = datetime(2025, 1, 1, tzinfo=UTC)
    args = ["--data", str(DATA), "--out", str(out), "--repeat", "2"]

    def bench(time: datetime) -> BenchResult:
        monkeypatch.setattr(
            cli, "SystemClock", lambda: FixedClock(time, timedelta(milliseconds=1))
        )
        assert cli.main(args) == 0
        return BenchResult.model_validate_json(out.read_bytes())

    first = bench(start)
    second = bench(start + timedelta(days=1))
    assert first.generated_at != second.generated_at
    assert first.model_dump(exclude={"generated_at"}) == second.model_dump(
        exclude={"generated_at"}
    )
    assert (first.dataset.cases, first.dataset.negatives, first.dataset.spans) == (
        382,
        70,
        858,
    )
    assert first.commit == COMMIT
    assert first.command.startswith("caesura-trace bench")
    assert set(first.systems) == {"caesura_trace", "naive_regex"}
    trace = first.systems["caesura_trace"]
    assert isinstance(trace, SystemScore)
    assert trace.latency_ms == {"p50": 1.0, "p95": 1.0}
    assert set(trace.per_kind) == set(trace.supported_kinds)
    broken = trace.model_dump()
    del broken["latency_ms"]["p95"]
    with pytest.raises(ValidationError):
        SystemScore.model_validate(broken)


@pytest.mark.parametrize("category", get_args(Category))
def test_reads_every_category_the_generator_writes(category: str) -> None:
    span = [] if category == "negative" else [{"kind": "EMAIL", "start": 0, "end": 1}]
    row = {"id": "case-0001", "category": category, "text": "x", "entities": span}
    assert BenchCase.model_validate_json(json.dumps(row)).category == category


def test_dirty_refused_before_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "result.json"
    out.write_bytes(b"preserve")
    monkeypatch.setattr(cli, "_provenance", lambda: (ROOT, COMMIT, True))
    args = ["--data", str(DATA), "--out", str(out), "--repeat", "1"]
    assert cli.main(args) == 2
    assert out.read_bytes() == b"preserve"
    assert cli.main([*args, "--allow-dirty"]) == 0
    assert BenchResult.model_validate_json(out.read_bytes()).dirty


def test_bad_rows_have_safe_line_diagnostic(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tmp_path / "data.jsonl"
    out = tmp_path / "result.json"
    rows = DATA.read_bytes().splitlines()
    data.write_bytes(rows[0] + b"\n" + b'{"private-canary": "bad-schema"}\n')
    monkeypatch.setattr(cli, "_provenance", lambda: (ROOT, COMMIT, False))
    assert cli.main(["--data", str(data), "--out", str(out)]) == 2
    assert not out.exists()
    captured = capsys.readouterr()
    assert captured.err == "invalid benchmark case at line 2\n"
    assert not captured.out


def test_nearest_rank() -> None:
    samples = iter([0, 1_000_000, 0, 2_000_000, 0, 4_000_000])

    class Clock(FixedClock):
        def monotonic_ns(self) -> int:
            return next(samples)

    cases, _ = runner.read_cases(DATA, "synthetic")
    clock = Clock(datetime(2025, 1, 1, tzinfo=UTC), timedelta(milliseconds=1))
    result = runner._measure(cases[:3], runner.NAIVE, 1, clock)
    assert result.latency_ms == {"p50": 2.0, "p95": 4.0}


def test_canonical_result_rejects_alternate_dataset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "_provenance", lambda: (tmp_path, COMMIT, False))
    out = tmp_path / "bench/results/latest.json"
    assert cli.main(["--data", str(DATA), "--out", str(out)]) == 2
    assert not out.exists()
