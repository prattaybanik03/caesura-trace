"""Checksum validators: properties over generated values.

SYNTHETIC: every identifier here is built by hypothesis from a random body
and a computed check digit, never typed.
"""

from __future__ import annotations

import random

from hypothesis import given
from hypothesis import strategies as st

from caesura_trace.core import checksums as cs
from tests.trace.test_checksums import KINDS, MAKERS, _allowed_change, _changed

VALIDATORS = (
    cs.valid_tfn,
    cs.valid_abn,
    cs.valid_acn,
    cs.valid_medicare,
    cs.valid_ihi,
    cs.valid_dva,
    cs.valid_bsb,
    cs.valid_ndis,
)


@given(rng=st.randoms(use_true_random=False), kind=st.sampled_from(KINDS))
def test_built_values_pass(rng: random.Random, kind: str) -> None:
    make, valid = MAKERS[kind]
    assert valid(make(rng))


@given(
    rng=st.randoms(use_true_random=False),
    kind=st.sampled_from(["acn", "medicare", "medicare_irn", "ihi"]),
    data=st.data(),
)
def test_single_digit_change_fails_unless_the_rule_allows(
    rng: random.Random, kind: str, data: st.DataObject
) -> None:
    make, valid = MAKERS[kind]
    value = make(rng)
    i = data.draw(st.integers(0, len(value) - 1))
    digit = data.draw(st.integers(0, 9).filter(lambda d: str(d) != value[i]))
    changed = _changed(value, i, digit)
    if kind.startswith("medicare") and i == 0 and not 2 <= digit <= 6:
        assert not valid(changed)
    else:
        assert valid(changed) is _allowed_change(kind, value, i, digit)


@given(text=st.text())
def test_no_validator_raises(text: str) -> None:
    for valid in VALIDATORS:
        assert isinstance(valid(text), bool)
    assert isinstance(cs.digits_only(text), str)


@given(text=st.text(alphabet="0123456789 -./", max_size=20))
def test_no_validator_raises_on_digit_like_text(text: str) -> None:
    for valid in VALIDATORS:
        assert isinstance(valid(cs.digits_only(text)), bool)
