"""Read text as it looks: a folded copy, with offsets back to the original.

The recognizers match ASCII forms. Folding rewrites what looks the same:

- a decimal digit of any script (fullwidth, Arabic-Indic, ...) becomes 0-9;
- a Unicode dash or minus sign becomes "-";
- a Unicode space between words becomes " ";
- a zero-width character is dropped, so the characters either side meet.

Every rewrite is one character for one, so only a dropped character moves
the offsets after it. The folded copy is made in one pass, and a text with
nothing to fold is used as it is.
"""

from __future__ import annotations

import re
import unicodedata
from bisect import bisect_right

DASHES = "\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe58\ufe63\uff0d"
SPACES = "\u00a0\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
SPACES += "\u202f\u205f\u3000"
ZERO_WIDTH = "\u200b\u200c\u200d\u2060\ufeff"
# \d is every decimal digit (category Nd); [^\D0-9] is those outside ASCII.
_FOLD = re.compile(rf"[^\D0-9]|[{DASHES}]|[{SPACES}]|[{ZERO_WIDTH}]+")


def _folded(char: str) -> str:
    if char[0] in ZERO_WIDTH:
        return ""
    if char in DASHES:
        return "-"
    if char in SPACES:
        return " "
    return str(unicodedata.decimal(char))


class FoldedText:
    """A text's folded copy and the way back to the original's offsets.

    A run of zero-width characters dropped before folded offset p is a
    break: p, the run's start in the original, and the characters dropped
    up to and including it.
    """

    def __init__(self, text: str) -> None:
        self.original = text
        self._at: list[int] = []  # folded offset of each break
        self._from: list[int] = []  # original offset of each break's run
        self._dropped: list[int] = []  # characters dropped through each break
        parts: list[str] = []
        cursor = dropped = 0
        for match in _FOLD.finditer(text):
            folded = _folded(match[0])
            parts.extend((text[cursor : match.start()], folded))
            cursor = match.end()
            if not folded:
                self._at.append(match.start() - dropped)
                self._from.append(match.start())
                dropped += len(match[0])
                self._dropped.append(dropped)
        self.text = "".join((*parts, text[cursor:])) if parts else text

    def _original(self, offset: int) -> int:
        """The original offset of the folded character at offset."""
        index = bisect_right(self._at, offset) - 1
        return offset + (self._dropped[index] if index >= 0 else 0)

    def to_original(self, start: int, end: int) -> tuple[int, int]:
        """A folded span's original span, with the characters dropped inside it."""
        return self._original(start), self._original(end - 1) + 1

    def to_folded(self, start: int, end: int) -> tuple[int, int]:
        """An original span's folded span. Dropped characters at its edges fall out."""
        return self._folded(start), self._folded(end)

    def _folded(self, offset: int) -> int:
        index = bisect_right(self._from, offset) - 1
        if index < 0:
            return offset
        before = self._dropped[index - 1] if index else 0
        run = self._dropped[index] - before
        return offset - before - min(run, offset - self._from[index])
