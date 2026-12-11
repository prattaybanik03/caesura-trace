"""Checksum and format rules for Australian identifiers.

Each validator takes one candidate value and returns True only if it has the
right length, only the right characters, and (where the identifier has one)
a correct check digit. None of them raises: anything else gives False.

The numeric validators take the value with separators already removed (see
``digits_only``) and accept ASCII digits 0-9 only.

Where a rule comes only from secondary sources, its docstring says so.
"""

from __future__ import annotations

SEPARATORS = frozenset(" -./")

_TFN_WEIGHTS = (1, 4, 3, 7, 5, 8, 6, 9, 10)
_ABN_WEIGHTS = (10, 1, 3, 5, 7, 9, 11, 13, 15, 17, 19)
_ACN_WEIGHTS = (8, 7, 6, 5, 4, 3, 2, 1)
_MEDICARE_WEIGHTS = (1, 3, 7, 9, 1, 3, 7, 9)


def digits_only(text: str) -> str:
    """Drop spaces, hyphens, dots and slashes; keep every other character.

    Any other character is kept, so a validator given the result rejects it:
    a letter is never silently removed to make a number valid.
    """
    return "".join(ch for ch in text if ch not in SEPARATORS)


def _digits(value: str, *lengths: int) -> list[int] | None:
    """The value's digits, or None unless it is ASCII digits of a given length."""
    if len(value) not in lengths or not (value.isascii() and value.isdigit()):
        return None
    return [ord(ch) - ord("0") for ch in value]


def _weighted_sum(digits: list[int], weights: tuple[int, ...]) -> int:
    return sum(d * w for d, w in zip(digits, weights, strict=True))


def valid_tfn(digits: str) -> bool:
    """A 9-digit Tax File Number whose weighted sum is divisible by 11.

    Weights 1, 4, 3, 7, 5, 8, 6, 9, 10. The ATO gives the algorithm to
    software developers but does not publish it; this rule is from secondary
    sources that agree (python-stdnum, Clearwater). Older 8-digit TFNs are
    not accepted: sources give conflicting rules for them and none is
    official.
    """
    d = _digits(digits, 9)
    return d is not None and _weighted_sum(d, _TFN_WEIGHTS) % 11 == 0


def valid_abn(digits: str) -> bool:
    """An 11-digit Australian Business Number.

    Subtract 1 from the first digit, weight the digits 10, 1, 3, 5, 7, 9, 11,
    13, 15, 17, 19, and the sum is divisible by 89 (Australian Business
    Register, "Format of the ABN").
    """
    d = _digits(digits, 11)
    if d is None:
        return False
    d[0] -= 1
    return _weighted_sum(d, _ABN_WEIGHTS) % 89 == 0


def valid_acn(digits: str) -> bool:
    """A 9-digit Australian Company Number.

    Weight the first eight digits 8 down to 1; the check digit is
    (10 - sum mod 10) mod 10 and equals the ninth digit (ASIC).
    """
    d = _digits(digits, 9)
    if d is None:
        return False
    check = (10 - _weighted_sum(d[:8], _ACN_WEIGHTS) % 10) % 10
    return check == d[8]


def valid_medicare(digits: str) -> bool:
    """A Medicare card number: 10 digits, or 11 with the IRN.

    Layout (Queensland Health QH 040164, AIHW METeOR 270101): eight digits,
    a check digit, the issue number, and an optional individual reference
    number. The first digit is 2 to 6, and the sum of the first eight
    weighted 1, 3, 7, 9, 1, 3, 7, 9, mod 10, equals the ninth digit; the
    weights and the first-digit range are from secondary sources only.
    The issue number and IRN may be any digit, 0 included: data sets write 0
    when no IRN is known.
    """
    d = _digits(digits, 10, 11)
    if d is None or not 2 <= d[0] <= 6:
        return False
    return _weighted_sum(d[:8], _MEDICARE_WEIGHTS) % 10 == d[8]
