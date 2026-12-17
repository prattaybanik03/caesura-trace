"""Read text as it looks: folded views, with offsets back to the original.

The recognizers match ASCII forms. Folding rewrites what looks the same:

- a decimal digit of any script (fullwidth, Arabic-Indic, ...) becomes 0-9;
- a Unicode dash or minus sign becomes "-";
- a Unicode space between words becomes " ";
- a fullwidth plus sign, solidus or commercial at becomes "+", "/" or "@".

Each of these rewrites is one character for one, so the aligned view has
the original's offsets. Invisible characters stay in it, where they part
a value from the word or number beside it. They are the characters Unicode
says to leave unshown when not supported (zero-width spaces and joiners,
soft hyphens, direction marks, variation selectors, tags and the like),
and NUL.

The joined view also drops every invisible character, so the characters
either side meet: a value with one inside it reads whole. Only a dropped
character moves the offsets after it. Both views take linear time, and a
text with nothing to fold is used as it is.
"""

from __future__ import annotations

import re
import unicodedata
from bisect import bisect_right

DASHES = "\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe58\ufe63\uff0d"
SPACES = "\u00a0\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
SPACES += "\u202f\u205f\u3000"
SIGNS = {"\uff0b": "+", "\uff0f": "/", "\uff20": "@"}
# Default_Ignorable_Code_Point in Unicode's DerivedCoreProperties, and NUL.
INVISIBLE_RANGES = (
    (0x0000, 0x0000),
    (0x00AD, 0x00AD),
    (0x034F, 0x034F),
    (0x061C, 0x061C),
    (0x115F, 0x1160),
    (0x17B4, 0x17B5),
    (0x180B, 0x180F),
    (0x200B, 0x200F),
    (0x202A, 0x202E),
    (0x2060, 0x206F),
    (0x3164, 0x3164),
    (0xFE00, 0xFE0F),
    (0xFEFF, 0xFEFF),
    (0xFFA0, 0xFFA0),
    (0xFFF0, 0xFFF8),
    (0x1BCA0, 0x1BCA3),
    (0x1D173, 0x1D17A),
    (0xE0000, 0xE0FFF),
)
ZERO_WIDTH = "".join(
    chr(code) for low, high in INVISIBLE_RANGES for code in range(low, high + 1)
)
_INVISIBLE = "".join(f"\\U{low:08x}-\\U{high:08x}" for low, high in INVISIBLE_RANGES)

_TABLE = {ord(char): "-" for char in DASHES}
_TABLE |= {ord(char): " " for char in SPACES}
_TABLE |= {ord(char): sign for char, sign in SIGNS.items()}
# \d is every decimal digit (category Nd); [^\D0-9] is those outside ASCII.
_OTHER_DIGIT = re.compile(r"[^\D0-9]")
_ZERO_WIDTH = re.compile(f"[{_INVISIBLE}]")
_ZERO_WIDTH_RUN = re.compile(f"[{_INVISIBLE}]+")


def aligned(text: str) -> str:
    """The text with each character folded one for one; text itself if none is."""
    if text.isascii():
        return text
    table = _TABLE | {
        ord(digit): str(unicodedata.decimal(digit))
        for digit in set(_OTHER_DIGIT.findall(text))
    }
    folded = text.translate(table)
    return text if folded == text else folded


def zero_width_at(text: str) -> list[int]:
    """The offset of each invisible character in text, in order."""
    if text.isascii() and "\0" not in text:
        return []
    return [match.start() for match in _ZERO_WIDTH.finditer(text)]


class FoldedText:
    """A text's aligned and joined views, and the joined view's way back.

    A run of zero-width characters dropped before joined offset p is a
    break: p, the run's start in the original, and the characters dropped
    up to and including it.
    """

    def __init__(self, text: str) -> None:
        self.original = text
        self.aligned = aligned(text)
        self._at: list[int] = []  # joined offset of each break
        self._from: list[int] = []  # original offset of each break's run
        self._dropped: list[int] = []  # characters dropped through each break
        parts: list[str] = []
        cursor = dropped = 0
        for match in _ZERO_WIDTH_RUN.finditer(self.aligned):
            parts.append(self.aligned[cursor : match.start()])
            cursor = match.end()
            self._at.append(match.start() - dropped)
            self._from.append(match.start())
            dropped += len(match[0])
            self._dropped.append(dropped)
        self.text = self.aligned
        if parts:
            self.text = "".join((*parts, self.aligned[cursor:]))

    def break_lines(self) -> list[tuple[int, int]]:
        """The joined text's lines that hold a dropped run, as merged spans.

        A value read across a dropped run lies on its line, as no value
        crosses a line. Each line is searched once, so this is linear.
        """
        lines: list[tuple[int, int]] = []
        for at in self._at:
            if lines and at <= lines[-1][1]:
                continue
            start = self.text.rfind("\n", 0, at) + 1
            end = self.text.find("\n", at)
            end = len(self.text) if end < 0 else end
            if lines and start == lines[-1][1] + 1:
                start = lines.pop()[0]
            lines.append((start, end))
        return lines

    def _original(self, offset: int) -> int:
        """The original offset of the joined character at offset."""
        index = bisect_right(self._at, offset) - 1
        return offset + (self._dropped[index] if index >= 0 else 0)

    def to_original(self, start: int, end: int) -> tuple[int, int]:
        """A joined span's original span, with the characters dropped inside it."""
        return self._original(start), self._original(end - 1) + 1

    def to_folded(self, start: int, end: int) -> tuple[int, int]:
        """An original span's joined span. Dropped characters at its edges fall out."""
        return self._folded(start), self._folded(end)

    def _folded(self, offset: int) -> int:
        index = bisect_right(self._from, offset) - 1
        if index < 0:
            return offset
        before = self._dropped[index - 1] if index else 0
        run = self._dropped[index] - before
        return offset - before - min(run, offset - self._from[index])
