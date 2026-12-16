"""SYNTHETIC names for tests, drawn from a seed out of the short lists below.

The lists hold common given names and family names from many backgrounds.
A drawn combination is not a person. Never type a name into a test: draw
one here. Test IDs name the shape, never the name.
"""

from __future__ import annotations

import unicodedata
from random import Random

GIVEN = (
    # Aboriginal and Torres Strait Islander
    "Jarrah",
    "Kirra",
    "Allira",
    "Tarni",
    # Vietnamese
    "Minh",
    "Thao",
    "Linh",
    # Chinese
    "Wei",
    "Xiaoling",
    "Jian",
    # Indian
    "Priya",
    "Arjun",
    "Anjali",
    # Arabic
    "Fatima",
    "Omar",
    "Yusuf",
    # Greek
    "Eleni",
    "Nikos",
    # Italian
    "Giulia",
    "Marco",
    # Anglo
    "Olivia",
    "Thomas",
    "Charlotte",
    # Others
    "Siosaia",
    "Ji-woo",
    "Zoë",
    "José",
)
FAMILY = (
    # Aboriginal and Torres Strait Islander
    "Mosby",
    "Nona",
    "Ahmat",
    "Marika",
    # Vietnamese
    "Nguyen",
    "Tran",
    "Pham",
    "Nguyễn",
    # Chinese
    "Wang",
    "Zhang",
    "Chen",
    # Indian
    "Sharma",
    "Patel",
    "Reddy",
    # Arabic
    "Haddad",
    "Khoury",
    "Nasser",
    # Greek
    "Papadopoulos",
    "Georgiou",
    # Italian
    "Rossi",
    "Romano",
    # Anglo
    "Smith",
    "Taylor",
    "Williams",
    # Others
    "Fifita",
    "Santos",
    "García",
)
APOSTROPHE = ("O'Brien", "O'Connor", "D'Souza", "D’Angelo")
PARTICLES = ("van", "von", "de", "da", "del", "di", "le", "la", "bin", "binti", "al")


def given(rng: Random) -> str:
    return rng.choice(GIVEN)


def family(rng: Random) -> str:
    return rng.choice(FAMILY)


def full(rng: Random) -> str:
    """A given name and a family name."""
    return f"{given(rng)} {family(rng)}"


SHAPES = {
    "given-family": full,
    "three-words": lambda rng: f"{given(rng)} {given(rng)} {family(rng)}",
    "five-words": lambda rng: " ".join(
        [given(rng), given(rng), given(rng), family(rng), family(rng)]
    ),
    "particle": lambda rng: f"{given(rng)} {rng.choice(PARTICLES)} {family(rng)}",
    "two-particles": lambda rng: f"{given(rng)} de la {family(rng)}",
    "hyphenated-particle": lambda rng: (
        f"{given(rng)} {rng.choice(('al', 'el'))}-{family(rng)}"
    ),
    "hyphenated": lambda rng: f"{given(rng)} {family(rng)}-{family(rng)}",
    "apostrophe": lambda rng: f"{given(rng)} {rng.choice(APOSTROPHE)}",
    "all-caps": lambda rng: full(rng).upper(),
    "initial": lambda rng: f"{given(rng)[0]}. {family(rng)}",
    "middle-initial": lambda rng: f"{given(rng)} {given(rng)[0]}. {family(rng)}",
    "decomposed-accents": lambda rng: unicodedata.normalize(
        "NFD", f"{rng.choice(('Zoë', 'José'))} {rng.choice(('Nguyễn', 'García'))}"
    ),
    "one-word": family,
}


def surname_first(rng: Random) -> str:
    """SURNAME, Given."""
    return f"{family(rng).upper()}, {given(rng)}"


def written(seed: int) -> list[tuple[str, str]]:
    """A label and a name written after it, in three ways."""
    rng = Random(seed)
    return [
        ("Name: ", full(rng)),
        ("First name: ", given(rng)),
        ("Surname: ", surname_first(rng)),
    ]
