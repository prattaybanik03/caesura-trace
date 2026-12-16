"""Checksum and format rules for Australian identifiers.

Each validator takes one candidate value and returns True only if it has the
right length, only the right characters, and (where the identifier has one)
a correct check digit. None of them raises: anything else gives False.

The numeric validators take the value with separators already removed (see
``digits_only``) and accept ASCII digits 0-9 only. ``valid_dva`` takes the
value as written, because a DVA file number holds letters.

Where a rule comes only from secondary sources, its docstring says so.
"""

from __future__ import annotations

import re

# A space, a no-break, figure or narrow no-break space, a hyphen, a dot, a slash.
SEPARATORS = frozenset(" \u00a0\u2007\u202f-./")

_TFN_WEIGHTS = (1, 4, 3, 7, 5, 8, 6, 9, 10)
_ABN_WEIGHTS = (10, 1, 3, 5, 7, 9, 11, 13, 15, 17, 19)
_ACN_WEIGHTS = (8, 7, 6, 5, 4, 3, 2, 1)
_MEDICARE_WEIGHTS = (1, 3, 7, 9, 1, 3, 7, 9)
_IHI_PREFIX = "800360"
_NDIS_PREFIX = "43"
_PASSPORT_PATTERN = re.compile(r"[A-Z]{1,2}\d{7}", re.ASCII | re.IGNORECASE)
_LICENCE_SEPARATORS = re.compile(r"[ \u00a0\u2007\u202f-]")
_DVA_PATTERN = re.compile(
    r"[NVQSWT](?:[A-Z]\d{6}|[A-Z]{2}\d{5}|[A-Z]{3}\d{4}| \d{6})[A-Z]?",
    re.ASCII | re.IGNORECASE,  # ASCII: no other letter folds to A-Z
)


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
    """A Tax File Number of 9 digits, or an older one of 8.

    Weights 1, 4, 3, 7, 5, 8, 6, 9, 10, and the weighted sum is divisible
    by 11. An 8-digit TFN takes the first eight weights. No public ATO page
    we could read states either check: both follow the widely used weights
    given by secondary sources (among them python-stdnum), not a published
    ATO specification. Other secondary sources give other rules for 8
    digits, so the scanner takes an 8-digit TFN only beside a TFN label.
    """
    d = _digits(digits, 8, 9)
    return d is not None and _weighted_sum(d, _TFN_WEIGHTS[: len(d)]) % 11 == 0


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
    (10 - sum mod 10) mod 10 and equals the ninth digit. The algorithm is
    from secondary sources (among them python-stdnum).
    """
    d = _digits(digits, 9)
    if d is None:
        return False
    check = (10 - _weighted_sum(d[:8], _ACN_WEIGHTS) % 10) % 10
    return check == d[8]


def valid_medicare(digits: str) -> bool:
    """A Medicare card number: 10 digits, or 11 with the IRN.

    Layout (AIHW METeOR 270101): eight digits, a check digit, the issue
    number, and an optional individual reference number. The first digit
    is 2 to 6, and the sum of the first eight weighted 1, 3, 7, 9, 1, 3, 7,
    9, mod 10, equals the ninth digit; the weights and the first-digit
    range are from secondary sources. The issue number is 1 to 9, as
    Services Australia states. The IRN may be any digit, 0 included: data
    sets write 0 when no IRN is known.
    """
    d = _digits(digits, 10, 11)
    if d is None or not 2 <= d[0] <= 6 or d[9] == 0:
        return False
    return _weighted_sum(d[:8], _MEDICARE_WEIGHTS) % 10 == d[8]


def valid_ihi(digits: str) -> bool:
    """A 16-digit Individual Healthcare Identifier.

    It starts 800360 and passes the Luhn check over all 16 digits, as the
    HL7 Australia IHI profile states.
    """
    d = _digits(digits, 16)
    if d is None or not digits.startswith(_IHI_PREFIX):
        return False
    total = 0
    for position, digit in enumerate(reversed(d)):
        if position % 2 == 1:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


def valid_dva(text: str) -> bool:
    """A DVA file number, by format only: it has no check digit.

    AIHW METeOR 339127: a state letter (N, V, Q, S, W or T); then 7
    characters, either a war code of 1, 2 or 3 capital letters followed by
    6, 5 or 4 digits, or a space followed by 6 digits (no war code); then an
    optional capital letter for a dependant. 8 or 9 characters in all.
    The letters may be written in either case, ASCII only.
    """
    return _DVA_PATTERN.fullmatch(text) is not None


def valid_bsb(digits: str) -> bool:
    """A Bank-State-Branch number, by format only: 6 digits.

    No check digit is published for a BSB; the length is from secondary
    sources.
    """
    return _digits(digits, 6) is not None


def valid_ndis(digits: str) -> bool:
    """An NDIS participant number, by format only: 9 digits starting 43.

    The length and prefix are from secondary sources; no check digit is
    applied.
    """
    return _digits(digits, 9) is not None and digits.startswith(_NDIS_PREFIX)


def valid_passport(text: str) -> bool:
    """An Australian passport number, by format only: it has no check digit.

    One letter or two, then seven digits, as secondary sources (identity
    verification providers) give it. There is no list of first letters, so
    a series issued later is still read. The letters may be in either case,
    ASCII only.
    """
    return _PASSPORT_PATTERN.fullmatch(text) is not None


def valid_driver_licence(text: str) -> bool:
    """A driver licence or licence card number, by format only.

    Neither has a check digit. 6 to 10 letters and digits, at least 4 of
    them digits, optionally grouped by spaces or hyphens: a shape drawn from
    state agency pages and identity verification providers, which vary by
    state. The letters may be in either case, ASCII only.
    """
    plain = _LICENCE_SEPARATORS.sub("", text)
    return (
        6 <= len(plain) <= 10
        and plain.isascii()
        and plain.isalnum()
        and sum(ch.isdigit() for ch in plain) >= 4
    )
