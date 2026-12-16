"""SYNTHETIC: numbers generated from a fixed seed."""

from random import Random

from caesura_trace.benchmark.naive_regex import SUPPORTED_KINDS, find
from caesura_trace.core.checksums import valid_tfn
from caesura_trace.core.packs import kind_order
from caesura_trace.core.scan import scan
from caesura_trace.packs import DEFAULT_PACKS


def test_baseline_flags_checksum_invalid_labelled_value() -> None:
    rng = Random(1)
    while valid_tfn(value := str(rng.randrange(10**8, 10**9))):
        pass
    prefix = "TFN: "
    text = prefix + value
    assert any(s.kind == "AU_TFN" and s.start == len(prefix) for s in find(text))
    assert "AU_TFN" not in scan(text, packs=DEFAULT_PACKS).counts
    # The baseline has no name rule: names are scored for Caesura Trace only.
    assert set(SUPPORTED_KINDS) == set(kind_order(DEFAULT_PACKS)) - {"NAME"}
