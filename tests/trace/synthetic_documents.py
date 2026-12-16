"""SYNTHETIC passport and driver licence numbers for tests, drawn from a seed.

Neither number has a check digit, so any value of the right shape will do:
each one here is drawn at random and is no one's. Never type one into a
test: draw it here. Test IDs name the shape, never the value.
"""

from __future__ import annotations

from collections.abc import Callable
from random import Random
from string import ascii_uppercase

KINDS = ("AU_PASSPORT",)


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


def written(seed: int, kind: str) -> list[tuple[str, str]]:
    """A label and a value of kind written after it, in two ways."""
    rng = Random(seed)
    forms: dict[str, Callable[[], list[tuple[str, str]]]] = {
        "AU_PASSPORT": lambda: [
            ("Passport: ", passport(rng, 1)),
            ("Passport number ", passport(rng, 2).lower()),
        ],
    }
    return forms[kind]()
