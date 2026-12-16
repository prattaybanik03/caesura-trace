"""Checksum and format validators: examples and edge cases.

SYNTHETIC: every identifier in this file is computed from a seed by the
makers below, never typed. Test IDs name the kind, never a value.
"""

from __future__ import annotations

import random
from collections.abc import Callable

import pytest

from caesura_trace.core import checksums as cs

SEED = 7


def _digits(rng: random.Random, n: int) -> list[int]:
    return [rng.randrange(10) for _ in range(n)]


def _text(digits: list[int]) -> str:
    return "".join(map(str, digits))


def make_tfn(rng: random.Random) -> str:
    """Draw 8 digits; the 9th (weight 10, which is -1 mod 11) is sum mod 11."""
    while True:
        body = _digits(rng, 8)
        check = (
            sum(d * w for d, w in zip(body, (1, 4, 3, 7, 5, 8, 6, 9), strict=True)) % 11
        )
        if check < 10:
            return _text([*body, check])


TFN8_WEIGHTS = (1, 4, 3, 7, 5, 8, 6, 9)


def make_tfn8(rng: random.Random) -> str:
    """An older 8-digit TFN: draw 7 digits, solve the 8th (weight 9) mod 11."""
    while True:
        body = _digits(rng, 7)
        total = sum(d * w for d, w in zip(body, TFN8_WEIGHTS[:7], strict=True))
        last = (-total * 5) % 11  # 5 is the inverse of 9 mod 11
        if last < 10:
            return _text([*body, last])


def make_abn(rng: random.Random) -> str:
    """Draw the last 9 digits; pick the first two so the sum is 0 mod 89."""
    while True:
        body = _digits(rng, 9)
        rest = sum(
            d * w for d, w in zip(body, (3, 5, 7, 9, 11, 13, 15, 17, 19), strict=True)
        )
        for first in range(1, 10):
            for second in range(10):
                if ((first - 1) * 10 + second + rest) % 89 == 0:
                    return _text([first, second, *body])


def make_acn(rng: random.Random) -> str:
    body = _digits(rng, 8)
    total = sum(d * w for d, w in zip(body, range(8, 0, -1), strict=True))
    return _text([*body, (10 - total % 10) % 10])


def make_medicare(rng: random.Random, irn: bool = False, first: int = -1) -> str:
    body = [rng.randrange(2, 7) if first < 0 else first, *_digits(rng, 7)]
    check = sum(d * w for d, w in zip(body, (1, 3, 7, 9, 1, 3, 7, 9), strict=True)) % 10
    issue = rng.randrange(1, 10)
    return _text([*body, check, issue, *_digits(rng, 1 if irn else 0)])


IHI_PREFIX = [8, 0, 0, 3, 6, 0]


def make_ihi(rng: random.Random, prefix: list[int] = IHI_PREFIX) -> str:
    body = [*prefix, *_digits(rng, 15 - len(prefix))]
    total = 0
    for i, d in enumerate(reversed(body)):  # the check digit will sit right
        total += (d * 2 - 9 if d * 2 > 9 else d * 2) if i % 2 == 0 else d
    return _text([*body, (10 - total % 10) % 10])


def make_dva(rng: random.Random, war_letters: int, dependant: bool) -> str:
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    state = rng.choice("NVQSWT")
    war = "".join(rng.choice(letters) for _ in range(war_letters)) or " "
    number = _text(_digits(rng, 7 - max(war_letters, 1)))
    return state + war + number + (rng.choice(letters) if dependant else "")


MAKERS: dict[str, tuple[Callable[[random.Random], str], Callable[[str], bool]]] = {
    "tfn": (make_tfn, cs.valid_tfn),
    "abn": (make_abn, cs.valid_abn),
    "acn": (make_acn, cs.valid_acn),
    "medicare": (make_medicare, cs.valid_medicare),
    "medicare_irn": (lambda r: make_medicare(r, irn=True), cs.valid_medicare),
    "ihi": (make_ihi, cs.valid_ihi),
}
KINDS = sorted(MAKERS)


def _changed(value: str, i: int, digit: int) -> str:
    return value[:i] + str(digit) + value[i + 1 :]


def _allowed_change(kind: str, value: str, i: int, digit: int) -> bool:
    """Which single-digit changes the rule itself cannot detect."""
    delta = digit - int(value[i])
    if kind == "acn":  # weights 8..1 and the check digit: w * delta can be 0 mod 10
        weight = 8 - i if i < 8 else 1
        return (weight * delta) % 10 == 0
    if kind.startswith("medicare"):  # any issue number but 0, and any IRN
        return i > 9 or (i == 9 and digit != 0)
    return False  # TFN (mod 11), ABN (mod 89) and IHI (Luhn) catch every one


@pytest.mark.parametrize("kind", KINDS)
def test_computed_values_are_valid(kind: str) -> None:
    make, valid = MAKERS[kind]
    rng = random.Random(SEED)
    for _ in range(50):
        assert valid(make(rng))


@pytest.mark.parametrize("kind", KINDS)
def test_each_single_digit_change(kind: str) -> None:
    make, valid = MAKERS[kind]
    value = make(random.Random(SEED))
    for i in range(len(value)):
        for digit in range(10):
            if str(digit) == value[i]:
                continue
            changed = _changed(value, i, digit)
            if kind.startswith("medicare") and i == 0 and not 2 <= digit <= 6:
                assert not valid(changed)  # first digit out of range
                continue
            assert valid(changed) is _allowed_change(kind, value, i, digit)


@pytest.mark.parametrize("kind", KINDS)
def test_wrong_length_non_digits_and_empty(kind: str) -> None:
    make, valid = MAKERS[kind]
    value = make(random.Random(SEED))
    # dropping the IRN leaves a valid 10-digit Medicare number, so drop two
    assert not valid(value[: -2 if kind == "medicare_irn" else -1])
    assert not valid(value + "0" * (2 if kind == "medicare" else 1))
    assert not valid("")
    assert not valid(value[:-1] + "x")
    assert not valid(" " + value)
    assert not valid(value[:-1] + "٣")  # an Arabic-Indic digit is not 0-9


def test_eight_digit_tfn_follows_its_weighted_sum() -> None:
    rng = random.Random(SEED)
    accepted = 0
    for _ in range(2000):
        value = _digits(rng, 8)
        total = sum(d * w for d, w in zip(value, TFN8_WEIGHTS, strict=True))
        assert cs.valid_tfn(_text(value)) is (total % 11 == 0)
        accepted += total % 11 == 0
    assert 0 < accepted < 400  # about one in eleven


def test_eight_digit_tfn_catches_each_single_digit_change() -> None:
    rng = random.Random(SEED)
    for _ in range(20):
        value = make_tfn8(rng)
        assert cs.valid_tfn(value)
        for i in range(8):
            for digit in range(10):
                if str(digit) != value[i]:
                    assert not cs.valid_tfn(_changed(value, i, digit))


def test_medicare_first_digit_range() -> None:
    # Each value carries a correct check digit, so only the range rule rejects it.
    rng = random.Random(SEED)
    for first in (0, 1, 7, 8, 9):
        for irn in (False, True):
            assert not cs.valid_medicare(make_medicare(rng, irn=irn, first=first))


def test_medicare_issue_number_zero_is_refused() -> None:
    # The check digit is right, so only the issue number rule rejects it.
    rng = random.Random(SEED)
    for _ in range(50):
        card = make_medicare(rng, irn=True)
        assert not cs.valid_medicare(card[:9] + "0")
        assert not cs.valid_medicare(card[:9] + "0" + card[10])
        assert cs.valid_medicare(card[:10] + "0")  # an IRN of 0 is still taken


def _luhn_ok(value: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(value)):
        d = int(ch) * (2 if i % 2 else 1)
        total += d - 9 if d > 9 else d
    return total % 10 == 0


def test_ihi_wrong_prefix_and_bad_luhn() -> None:
    rng = random.Random(SEED)
    # Luhn-valid 16-digit values with another prefix: only the prefix rule rejects.
    for prefix in ([8, 0, 0, 3, 6, 1], [9, 0, 0, 3, 6, 0], [4]):
        other = make_ihi(rng, prefix)
        assert _luhn_ok(other)
        assert not cs.valid_ihi(other)
    value = make_ihi(rng)
    assert _luhn_ok(value)
    bad = (int(value[-1]) + 1) % 10
    assert not cs.valid_ihi(value[:-1] + str(bad))


@pytest.mark.parametrize(
    "war_letters", [0, 1, 2, 3], ids=["none", "one", "two", "three"]
)
@pytest.mark.parametrize("dependant", [False, True], ids=["veteran", "dependant"])
def test_dva_valid_forms(war_letters: int, dependant: bool) -> None:
    rng = random.Random(SEED)
    for _ in range(20):
        assert cs.valid_dva(make_dva(rng, war_letters, dependant))


@pytest.mark.parametrize("state", list("NVQSWT"))
def test_dva_each_state_letter(state: str) -> None:
    value = make_dva(random.Random(SEED), 1, False)
    assert cs.valid_dva(state + value[1:])


def test_dva_refusals() -> None:
    value = make_dva(random.Random(SEED), 2, True)
    assert not cs.valid_dva("A" + value[1:])  # not a state letter
    assert not cs.valid_dva(value + "X")  # too long
    assert not cs.valid_dva(value[:3] + value[4:])  # a digit short
    assert not cs.valid_dva(value[0] + value[3:])  # digits where the war code goes
    assert not cs.valid_dva("")


@pytest.mark.parametrize(
    "war_letters", [0, 1, 2, 3], ids=["none", "one", "two", "three"]
)
def test_dva_any_letter_case(war_letters: int) -> None:
    rng = random.Random(SEED)
    for _ in range(20):
        value = make_dva(rng, war_letters, True)
        assert cs.valid_dva(value.lower())
        assert cs.valid_dva(value[0].lower() + value[1:-1] + value[-1].lower())


def test_dva_letters_are_ascii() -> None:
    # A long s and a Kelvin sign match "s" and "k" when case is ignored in
    # Unicode; they are not the letters of a file number.
    value = make_dva(random.Random(SEED), 1, False)
    assert not cs.valid_dva("\u017f" + value[1:])
    assert not cs.valid_dva(value[0] + "\u212a" + value[2:])


def test_bsb_and_ndis() -> None:
    rng = random.Random(SEED)
    bsb = _text(_digits(rng, 6))
    ndis = "43" + _text(_digits(rng, 7))
    assert cs.valid_bsb(bsb)
    assert not cs.valid_bsb(bsb[:-1])
    assert not cs.valid_bsb(bsb + "0")
    assert cs.valid_ndis(ndis)
    assert not cs.valid_ndis(ndis[:-1])
    assert not cs.valid_ndis(ndis + "0")
    assert not cs.valid_ndis("53" + ndis[2:])


def test_digits_only_drops_separators_and_keeps_the_rest() -> None:
    value = make_tfn(random.Random(SEED))
    spaced = f"{value[:3]} {value[3:6]}-{value[6:]}"
    assert cs.digits_only(spaced) == value
    assert cs.digits_only(f"{value[:4]}.{value[4:]}/") == value
    assert cs.digits_only("a" + value) == "a" + value
    assert not cs.valid_tfn(cs.digits_only("a" + value))
