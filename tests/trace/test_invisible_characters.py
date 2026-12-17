"""SYNTHETIC: seeded identifiers with an invisible character inside them.

Soft hyphens, direction marks, variation selectors and other characters that
do not print are read like zero-width characters: a value with one inside is
masked whole, never in part. IDs name kinds and characters only.
"""

from random import Random

import pytest

from caesura_trace.core.scan import scan
from caesura_trace.packs import DEFAULT_PACKS
from tests.trace import synthetic_documents as docs
from tests.trace import synthetic_names as names
from tests.trace.test_recognizers import KINDS
from tests.trace.test_unicode_text import assert_found_as_ascii, forms

INVISIBLE = {
    "null": "\x00",
    "soft-hyphen": "\u00ad",
    "combining-grapheme-joiner": "\u034f",
    "arabic-letter-mark": "\u061c",
    "mongolian-vowel-separator": "\u180e",
    "left-to-right-mark": "\u200e",
    "right-to-left-mark": "\u200f",
    "left-to-right-embedding": "\u202a",
    "right-to-left-override": "\u202e",
    "pop-directional-formatting": "\u202c",
    "invisible-separator": "\u2063",
    "left-to-right-isolate": "\u2066",
    "pop-directional-isolate": "\u2069",
    "variation-selector-1": "\ufe00",
    "variation-selector-16": "\ufe0f",
    "tag-space": "\U000e0020",
}


def labelled(seed: int) -> list[tuple[str, str]]:
    """Labelled values of the kinds the written forms leave out."""
    return [
        ("Passport: ", docs.passport(Random(seed), 1)),
        ("Driver licence number: ", docs.licence(Random(seed), "eight-digits")),
        ("Full name: ", names.full(Random(seed))),
    ]


def partial(text: str, start: int, end: int) -> bool:
    """A finding covers part of the span but not all of it."""
    spans = [(f.start, f.end) for f in scan(text, packs=DEFAULT_PACKS).findings]
    touching = [(s, e) for s, e in spans if s < end and start < e]
    return bool(touching) and not any(s <= start and end <= e for s, e in touching)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("mark", INVISIBLE.values(), ids=INVISIBLE.keys())
def test_an_invisible_character_inside_a_value(kind: str, mark: str) -> None:
    for label, value in forms(kind):
        for cut in range(1, len(value)):
            assert_found_as_ascii(label, value, value[:cut] + mark + value[cut:])


@pytest.mark.parametrize("mark", INVISIBLE.values(), ids=INVISIBLE.keys())
def test_a_labelled_value_with_an_invisible_character_is_never_partly_masked(
    mark: str,
) -> None:
    for seed in range(8):
        for label, value in labelled(seed):
            for cut in range(1, len(value)):
                text = f"{label}{value[:cut]}{mark}{value[cut:]}\n"
                start = len(label)
                assert not partial(text, start, start + len(value) + 1)
