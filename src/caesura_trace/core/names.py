"""Find names where the document labels them.

A name is found straight after a field label and its separator ("Name:",
"first_name =", '"fullName": "'), after "Dear" or a title (Mr, Mrs, Ms, Miss,
Mx, Dr, Prof), and in a table cell under a header that is a name label.
"Miss" is a title only where a name can start, so "Little Miss" is not. A
labelled name of two or more words is also found where it appears again.
Nothing else: a name in prose with no label is not found.

A name is one to five name words on one line. A name word starts with an
upper-case letter; it may hold Unicode letters, combining accents, hyphens and
apostrophes. A lower-case particle (van, de, bin, ...) may stand between name
words, or join one with a hyphen (al-, el-), and a single capital with a full
stop is an initial. Initials or single
letters alone are not a name. The name stops at a comma, a sentence's full
stop, a word that is not a name word, a label, or the end of the line or cell.
"SURNAME, Given" is read whole under a surname or full-name label. A word
joined to a digit, "_", "@" or ".x" marks the value as something else, such as
an email address or a user ID, and is not a name.

No pattern here matches a line break, so a name never crosses a line. Each
start reads a bounded number of words, so the time is linear in the length
of the text.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator, Set

from caesura_trace.core.models import Finding
from caesura_trace.core.policy import LABEL_GAP, LabelIndex, key_label, starts_label

NAME_KIND = "NAME"
MAX_WORDS = 5
_MAX_PARTICLES = 2  # in a row: de la

_G = LABEL_GAP
# Labels whose value may be written SURNAME, Given.
_FULL = (
    rf"full{_G}name|(?:patient|client|customer|member|employee|applicant){_G}name|"
    rf"name{_G}of{_G}patient|next{_G}of{_G}kin|surname|(?:last|family){_G}name"
)
_PART = rf"given{_G}names?|first{_G}name|middle{_G}names?|preferred{_G}name"
_LABEL = key_label(rf"(?P<full>{_FULL})|(?P<part>{_PART})|(?P<bare>name)", "")
# A bare "name" after one of these words names a thing, not a person.
_THING_WORDS = (
    "app brand business city class clinic column company country course database "
    "device directory display domain drug event facility field file folder function "
    "group host hospital key medication medicine method model module organisation "
    "organization package path pet place practice product project role screen server "
    "service site street suburb table tag team test town trading user variable venue"
)
_THINGS = frozenset(_THING_WORDS.split())
# A bare "name" after an article, with only spaces after it, is prose: "the
# name ... comes from". "Enter the name: ..." is still a label.
_ARTICLES = frozenset(("a", "an", "the", "this", "that"))
# Between a label and its value: a key's closing quote, spaces or a tab, then
# ":", "=" or "-", then the value's opening quote.
_SEPARATOR = re.compile(r"[\"']?[ \t\u00a0]*(?:[:=-][ \t\u00a0]*)?[\"']?")
_TITLE = r"(?:Mrs|Mr|Ms|Miss|Mx|Dr|Prof)"
_TITLE_WORDS = frozenset(("Mrs", "Mr", "Ms", "Miss", "Mx", "Dr", "Prof"))
_TITLE_LABEL = re.compile(rf"(?<![^\W_]){_TITLE}(?:\.[ \u00a0]*|[ \u00a0]+)")
_LEADING_TITLE = re.compile(rf"{_TITLE}\.?[ \u00a0]+")
_DEAR = re.compile(r"(?<![^\W_])(?:Dear|DEAR)[ \u00a0]+")
# "Dr" after a capitalised word is a street (Kingfisher Dr) unless the word is
# one of these greetings or sentence openers. Other titles are never streets.
_OPENER_WORDS = (
    "after also and ask attention attn bcc before but by call cc cheers contact "
    "dear for from fw fwd hello hey hi if meet met phone please re ring saw see "
    "then thank thanks to today tomorrow tonight when with yesterday"
)
_OPENERS = frozenset(_OPENER_WORDS.split())
# Placeholders and generic words that follow a label but are not a name.
_SP = r"[ \u00a0]"
_REFUSED = re.compile(
    rf"(?:n/a|none|nil|unknown|tbc|tba|sir{_SP}*/{_SP}*madam|sir|madam|"
    r"customers?|clients?|team|all|colleagues?|friends?|members?|patients?|"
    rf"applicants?|valued|(?:to{_SP}+)?whom{_SP}+it{_SP}+may{_SP}+concern|"
    rf"not{_SP}+(?:applicable|provided|stated|known|given)|withheld|anonymous|"
    rf"(?:as|see){_SP}+above|see{_SP}+(?:below|attached)|required|"
    rf"hiring{_SP}+managers?|parents|carers|board|everyone|staff)"
    r"(?![^\W_])",
    re.IGNORECASE,
)
# Words that head another field, so a name before them has ended.
_HEADINGS = (
    "address age city country date e-mail email fax gender id mobile phone postcode "
    "ref reference sex signature state status suburb tel title"
)
_FIELD_WORDS = frozenset(_HEADINGS.split())
_PARTICLE_WORDS = "van von de da del di le la bin binti ibn bint al el ap"
_PARTICLES = frozenset(_PARTICLE_WORDS.split())
_MARKS = r"[\u0300-\u036f\u1ab0-\u1aff\u1dc0-\u1dff\u20d0-\u20ff\ufe20-\ufe2f]"
_LETTERS = rf"(?:[^\W\d_]{_MARKS}*)+"
_WORD = re.compile(rf"{_LETTERS}(?:['\u2019-]{_LETTERS})*")
_WORD_START = re.compile(rf"(?<![\w@.'\u2019-]|{_MARKS})[^\W\d_]")
_TWO_LETTERS = re.compile(rf"[^\W\d_]{_MARKS}*[^\W\d_]")
_GAP = re.compile(rf"{_SP}+")
_CELL_EDGE = re.compile(r"[ \t\u00a0\"']*")


def _is_name_word(word: str, any_case: bool) -> bool:
    """A capitalised word, or a particle joined by a hyphen to one: al-Name."""
    particle, hyphen, rest = word.partition("-")
    return (
        any_case
        or word[0].isupper()
        or (bool(hyphen) and particle in _PARTICLES and rest[:1].isupper())
    )


# Quotes that, straight after a letter, belong to the word: Hit 'n' Miss.
_WORD_QUOTES = "'\"\u2018\u2019\u201c\u201d"


def _in_word(char: str) -> bool:
    """A letter, or a combining mark that belongs to the letter before it."""
    return char.isalpha() or unicodedata.category(char).startswith("M")


def _word_before(text: str, index: int) -> str:
    """The word that ends at index, past spaces, "_" and "-": one camelCase hump."""
    while index and text[index - 1] in " \t\u00a0_-":
        index -= 1
    end = index
    while index and _in_word(text[index - 1]):
        index -= 1
        if text[index].isupper() and index and text[index - 1].islower():
            break
    return text[index:end]


def _name_ends(
    text: str, start: int, limit: int, comma: bool, any_case: bool = False
) -> tuple[list[int], bool]:
    """The end of the name after each of its words, from start.

    Reads at most MAX_WORDS + 1 name words. The flag is False when the text
    at start is not a name at all: a word joined to a digit, "_", "@" or ".x".
    A word must start with a capital unless any_case is set.
    """
    ends: list[int] = []
    index = start
    particles = 0
    upper = True  # every word so far is all upper case: SURNAME, Given
    while len(ends) <= MAX_WORDS:
        match = _WORD.match(text, index, limit)
        if match is None:
            break
        word, after = match[0], match.end()
        if word in _PARTICLES:
            gap = _GAP.match(text, after, limit)
            particles += 1
            if not ends or gap is None or particles > _MAX_PARTICLES:
                break
            index = gap.end()
            continue
        if not _is_name_word(word, any_case) or word.casefold() in _FIELD_WORDS:
            break
        if word in _TITLE_WORDS:
            break  # a title starts the next name
        if starts_label(text, index) or _LABEL.match(text, index):
            break
        following = text[after : min(after + 2, limit)]
        initial = len(word) == 1 and following[:1] == "."
        if initial:
            after += 1
        elif following[:1] == "." and following[1:2].isalnum():
            return ends, False  # a file name, an address or a dotted ID
        elif following[:1].isdigit() or following[:1] in ("_", "@"):
            return ends, False
        ends.append(after)
        particles = 0
        upper = upper and word.isupper()
        if following[:1] == "." and not initial:
            break  # a full stop that ends the sentence
        gap = _GAP.match(text, after, limit)
        if gap is not None:
            index = gap.end()
        elif initial and after < limit and text[after].isalpha():
            index = after  # J.R.
        elif comma and upper and text.startswith(",", after):
            gap = _GAP.match(text, after + 1, limit)
            if gap is None:
                break
            comma = False
            index = gap.end()
        else:
            break
    return ends, True


def _value_end(text: str, start: int, limit: int, comma: bool) -> int | None:
    """The end of the name that starts at start, or None if it is not one."""
    if _REFUSED.match(text, start, limit):
        return None
    ends, name = _name_ends(text, start, limit, comma)
    if not name or not ends or len(ends) > MAX_WORDS:
        return None
    if _TWO_LETTERS.search(text, start, ends[-1]) is None:
        return None  # only initials or single letters: A, J.
    return ends[-1]


def _skip_title(text: str, start: int, limit: int) -> int:
    title = _LEADING_TITLE.match(text, start, limit)
    return start if title is None else title.end()


def _labelled(
    text: str, labels: LabelIndex, start: int, end: int
) -> Iterator[tuple[int, int]]:
    """The names after field labels in text[start:end]."""
    for match in _LABEL.finditer(text, start, end):
        before = _word_before(text, match.start()).lower() if match["bare"] else ""
        if before in _THINGS:
            continue
        separator = _SEPARATOR.match(text, match.end(), end)
        if separator is None or separator.end() == match.end():
            continue
        if before in _ARTICLES and not separator[0].strip(" \u00a0"):
            continue
        if "\t" in separator[0] and labels.heads_table(match.start()) == "\t":
            continue  # a header cell: the next cell is another header
        value = _skip_title(text, separator.end(), end)
        stop = _value_end(text, value, end, match["part"] is None)
        if stop is not None:
            yield value, stop


def _is_street(text: str, title: re.Match[str]) -> bool:
    """Kingfisher Dr: "Dr" after a capitalised word that does not open a sentence."""
    if not title[0].startswith("Dr"):
        return False
    before = _word_before(text, title.start())
    return before[:1].isupper() and before.casefold() not in _OPENERS


def _name_can_start(text: str, index: int, stops: Set[int]) -> bool:
    """Whether a name can start at index, by what comes before it.

    A name can start after a line, cell, quote, bracket, tag or list item, a
    sentence's closing mark, a field's colon ("To: Miss"), or "&", with only
    spaces between. So can it after a greeting or sentence opener, and after
    a word that ends another name ("Ms A Miss B"). It cannot after an
    ordinary word or a digit ("Top 10 Miss"), nor after a word and a hyphen
    ("Near-Miss"). A combining mark belongs to the word before it, and so
    does a quote straight after a letter ("Hit 'n' Miss"). "And" counts only
    where a name could start before it: "Mr A and Miss B", but not
    "Hit And Miss".
    """
    while True:
        while index and text[index - 1] in " \u00a0":
            index -= 1
        if not index or index in stops:
            return True
        char = text[index - 1]
        joined = index > 1 and _in_word(text[index - 2])
        if char.isdigit() or (char == "-" and joined):
            return False
        if char in _WORD_QUOTES and joined:
            index -= 1  # a quote straight after a letter ends that word
        elif not _in_word(char):
            return True
        word = _word_before(text, index)
        if word.casefold() != "and":
            return word.casefold() in _OPENERS
        index -= len(word)


def _is_ordinary_miss(text: str, title: re.Match[str], stops: Set[int]) -> bool:
    """Little Miss: "Miss" where a name cannot start, so not a title.

    After a name label, the label's own reading skips the title.
    """
    if not title[0].startswith("Miss"):
        return False
    return not _name_can_start(text, title.start(), stops)


def _greeted(text: str, start: int, end: int) -> Iterator[tuple[int, int]]:
    """The names after "Dear" and after titles in text[start:end]."""
    stops: set[int] = set()
    for pattern in (_DEAR, _TITLE_LABEL):
        for match in pattern.finditer(text, start, end):
            if pattern is _TITLE_LABEL and (
                _is_street(text, match) or _is_ordinary_miss(text, match, stops)
            ):
                continue
            value = _skip_title(text, match.end(), end)
            stop = _value_end(text, value, end, False)
            if stop is not None:
                stops.add(stop)
                yield value, stop


def _heads_names(cell: str) -> bool:
    return _LABEL.fullmatch(cell.strip(" \t\u00a0\"':")) is not None


def _in_columns(
    text: str, labels: LabelIndex, start: int, end: int
) -> Iterator[tuple[int, int]]:
    """The names in table cells under a name header."""
    for first, last in labels.column_cells(NAME_KIND, _heads_names, start, end):
        edge = _CELL_EDGE.match(text, first, last)
        value = _skip_title(text, first if edge is None else edge.end(), last)
        stop = _value_end(text, value, last, True)
        if stop is not None:
            yield value, stop


def name_key(value: str) -> str:
    """What makes two written names the same: case, spacing and order aside."""
    value = unicodedata.normalize("NFC", value).replace("\u2019", "'")
    if "," in value:
        surname, given = value.split(",", 1)
        value = f"{given} {surname}"
    return " ".join(value.split()).casefold()


def _repeats(
    text: str, known: Set[str], start: int, end: int
) -> Iterator[tuple[int, int]]:
    """Names of two or more words whose key is known, in any case."""
    words = frozenset(word for key in known for word in key.split())
    cursor = start
    for match in _WORD_START.finditer(text, start, end):
        if match.start() < cursor:
            continue
        first = _WORD.match(text, match.start(), end)
        if first is None or name_key(first[0]) not in words:
            continue  # cheap: most words are in no known name
        ends, name = _name_ends(text, match.start(), end, True, any_case=True)
        if not name:
            continue
        for stop in reversed(ends[1:MAX_WORDS]):
            if name_key(text[match.start() : stop]) in known:
                yield match.start(), stop
                cursor = stop
                break


def find_names(
    text: str,
    labels: LabelIndex,
    known: Set[str] = frozenset(),
    span: tuple[int, int] | None = None,
) -> Iterator[Finding]:
    """Yield the names in text[start:end], labelled or known, once each."""
    start, end = span or (0, len(text))
    seen: set[tuple[int, int]] = set()
    found = [
        *_labelled(text, labels, start, end),
        *_greeted(text, start, end),
        *_in_columns(text, labels, start, end),
        *(_repeats(text, known, start, end) if known else ()),
    ]
    for first, last in found:
        if (first, last) not in seen:
            seen.add((first, last))
            yield Finding(
                kind=NAME_KIND, start=first, end=last, basis="label", recognizer="name"
            )
