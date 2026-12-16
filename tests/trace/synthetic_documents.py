"""SYNTHETIC passport and driver licence numbers for tests, drawn from a seed.

Neither number has a check digit, so any value of the right shape will do:
each one here is drawn at random and is no one's. Never type one into a
test: draw it here. Test IDs name the shape, never the value.
"""

from __future__ import annotations

from collections.abc import Callable
from random import Random
from string import ascii_uppercase

from caesura_trace.core import checksums

KINDS = ("AU_PASSPORT", "AU_DRIVER_LICENCE")


def _digits(rng: Random, count: int) -> str:
    """Digits that never start with 0, so no run reads as a phone number."""
    return str(rng.randrange(1, 10)) + "".join(
        str(rng.randrange(10)) for _ in range(count - 1)
    )


def _letters(rng: Random, count: int) -> str:
    return "".join(rng.choice(ascii_uppercase) for _ in range(count))


def passport(rng: Random, letters: int = 1) -> str:
    """One or two letters, then seven digits."""
    return _letters(rng, letters) + _digits(rng, 7)


def mrz_line(rng: Random, number: str) -> str:
    """The second line of a passport's machine-readable zone, holding number.

    The document number field is nine characters, padded with "<", and its
    check digit follows. The digits after it are drawn, not computed.
    """
    field = number.ljust(9, "<")
    return (
        f"{field}{rng.randrange(10)}AUS{_digits(rng, 7)}F{_digits(rng, 7)}"
        + "<" * 14
        + _digits(rng, 2)
    )


def _grouped(rng: Random, sizes: tuple[int, ...], separator: str) -> str:
    # A first group of two digits starts at 32, so no value reads as a date.
    first = str(rng.randrange(32, 100)) if sizes[0] == 2 else _digits(rng, sizes[0])
    rest = (_digits(rng, size) for size in sizes[1:])
    return separator.join((first, *rest))


# Licence and licence card numbers: 6 to 10 letters and digits, at least 4 of
# them digits, run together or grouped by single spaces or hyphens.
LICENCE_SHAPES: dict[str, Callable[[Random], str]] = {
    "six-digits": lambda rng: _digits(rng, 6),
    "eight-digits": lambda rng: _digits(rng, 8),
    "nine-digits": lambda rng: _digits(rng, 9),
    "ten-digits": lambda rng: _digits(rng, 10),
    "letter-then-digits": lambda rng: _letters(rng, 1) + _digits(rng, 7),
    "two-letters-four-digits": lambda rng: _letters(rng, 2) + _digits(rng, 4),
    "letter-last": lambda rng: _digits(rng, 7) + _letters(rng, 1),
    "spaced-two-two-four": lambda rng: _grouped(rng, (2, 2, 4), " "),
    "spaced-three-three-three": lambda rng: _grouped(rng, (3, 3, 3), " "),
    "spaced-three-three-four": lambda rng: _grouped(rng, (3, 3, 4), " "),
    "hyphens-two-two-four": lambda rng: _grouped(rng, (2, 2, 4), "-"),
    "hyphens-three-three-three": lambda rng: _grouped(rng, (3, 3, 3), "-"),
    "hyphens-three-three-four": lambda rng: _grouped(rng, (3, 3, 4), "-"),
}


def passes_a_check(value: str) -> bool:
    """Whether the value's digits pass the check of a kind that has one."""
    digits = checksums.digits_only(value)
    return any(
        check(digits)
        for check in (
            checksums.valid_tfn,
            checksums.valid_abn,
            checksums.valid_acn,
            checksums.valid_medicare,
            checksums.valid_ihi,
        )
    )


def licence(rng: Random, shape: str) -> str:
    """A licence number of the shape that passes no other kind's check."""
    while passes_a_check(value := LICENCE_SHAPES[shape](rng)):
        pass
    return value


def credit_card(rng: Random) -> str:
    """Sixteen digits, as on a payment card. No Luhn check is applied."""
    return _digits(rng, 16)


def written(seed: int, kind: str) -> list[tuple[str, str]]:
    """A label and a value of kind written after it, in two ways."""
    rng = Random(seed)
    forms: dict[str, Callable[[], list[tuple[str, str]]]] = {
        "AU_PASSPORT": lambda: [
            ("Passport: ", passport(rng, 1)),
            ("Passport number ", passport(rng, 2).lower()),
        ],
        "AU_DRIVER_LICENCE": lambda: [
            ("Licence number: ", licence(rng, "nine-digits")),
            ("Driver's licence ", licence(rng, "spaced-three-three-four")),
            ("licenceCardNumber=", licence(rng, "letter-then-digits").lower()),
        ],
    }
    return forms[kind]()
