"""One contract suite per port, run against every implementation of it."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest

from caesura_trace.adapters import NullNer, SystemClock
from caesura_trace.core.models import ReceiptEntry
from caesura_trace.core.ports import AuditSinkPort, ClockPort, NerPort
from tests.trace.fakes import FixedClock, MemoryAuditSink

START = datetime(2026, 1, 1, tzinfo=UTC)


def system_clock() -> ClockPort:
    return SystemClock()


def fixed_clock() -> ClockPort:
    return FixedClock(START, timedelta(milliseconds=250))


def memory_sink() -> AuditSinkPort:
    return MemoryAuditSink()


def null_ner() -> NerPort:
    return NullNer()


CLOCKS = pytest.mark.parametrize(
    "make", [system_clock, fixed_clock], ids=["system", "fixed"]
)
SINKS = pytest.mark.parametrize("make", [memory_sink], ids=["memory"])


def entry(seq: int) -> ReceiptEntry:
    return ReceiptEntry(
        format_version=1,
        seq=seq,
        run_id="c" * 32,
        timestamp="2026-01-01T00:00:00Z",
        policy_version="trace-0.1+AU-1+COMMON-1",
        command="scan",
        counts={},
        prev_hash="0" * 64,
        entry_hash=f"{seq:x}" * 64,
    )


@CLOCKS
def test_clock_now_is_aware_utc(make: Callable[[], ClockPort]) -> None:
    clock = make()
    for _ in range(3):
        now = clock.now()
        assert now.tzinfo is not None
        assert now.utcoffset() == timedelta(0)


@CLOCKS
def test_clock_monotonic_never_goes_back(make: Callable[[], ClockPort]) -> None:
    clock = make()
    readings = [clock.monotonic_ns() for _ in range(100)]
    assert all(isinstance(reading, int) for reading in readings)
    assert readings == sorted(readings)


def test_system_clock_times_below_a_coarse_tick(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Some platforms tick time.monotonic every 15.6 ms (Windows before Python
    # 3.13), which timed every benchmark case as zero. Freeze it to that case.
    monkeypatch.setattr("time.monotonic_ns", lambda: 15_625_000)
    clock = SystemClock()
    start = clock.monotonic_ns()
    end = start
    for _ in range(1_000_000):
        end = clock.monotonic_ns()
        if end != start:
            break
    assert end > start


def test_fixed_clock_moves_by_its_step() -> None:
    clock = FixedClock(START, timedelta(seconds=2))
    assert [clock.now(), clock.now()] == [START, START + timedelta(seconds=2)]
    assert [clock.monotonic_ns(), clock.monotonic_ns()] == [0, 2_000_000_000]


@pytest.mark.parametrize(
    ("start", "step"),
    [(datetime(2026, 1, 1), timedelta(0)), (START, timedelta(seconds=-1))],
    ids=["naive-start", "negative-step"],
)
def test_fixed_clock_refuses_a_bad_setup(start: datetime, step: timedelta) -> None:
    with pytest.raises(ValueError, match="must"):
        FixedClock(start, step)


@SINKS
def test_sink_is_empty_at_first(make: Callable[[], AuditSinkPort]) -> None:
    assert make().last() is None


@SINKS
def test_sink_last_is_the_last_appended(make: Callable[[], AuditSinkPort]) -> None:
    sink = make()
    first, second = entry(0), entry(1)
    sink.append(first)
    assert sink.last() == first
    sink.append(second)
    assert sink.last() == second


def test_null_ner_finds_nothing() -> None:
    assert list(null_ner().find("any text at all")) == []
