"""Written forms and nearby labels used by the built-in recognizers."""

import re
from bisect import bisect_right
from collections.abc import Callable, Iterator

from caesura_trace.core.models import KindKey

LABEL_WINDOW = 40
_S = r"[ \t\u00a0_-]*"  # between the words of a label: tax file, tax_file, tax-file
_NO = rf"{_S}(?:number|no|num)"
_HASH = rf"(?={_S}\#)"  # "Licence #": the "#" stays out of the label
_LABELS = {
    "AU_TFN": rf"TFN|tax{_S}file",
    "AU_ABN": rf"ABN|A\.B\.N\.?|australian{_S}business{_S}number",
    "AU_ACN": rf"ACN|A\.C\.N\.?|australian{_S}company{_S}number",
    "AU_MEDICARE": r"Medicare",
    "AU_IHI": rf"IHI|healthcare{_S}identifier",
    "AU_DVA": r"DVA",
    "AU_BSB": rf"BSB|bank{_S}state{_S}branch",
    "AU_NDIS": r"NDIS",
    "AU_PASSPORT": rf"passport|travel{_S}document{_NO}",
    "AU_DRIVER_LICENCE": (
        rf"driver['\u2019]?s?{_S}licen[cs]e"
        rf"|(?:DL|licen[cs]e(?:{_S}or{_S}permit|{_S}card)?)(?:{_NO}|{_HASH})"
    ),
    "DOB": rf"DOB|D\.O\.B|date{_S}of{_S}birth|birth{_S}date|birthday",
}
# Broad words that are labels only as a whole word or a snake_case part, never
# after a change of case: newBorn, myGoldCard and isVeteran are not labels.
_WORD_LABELS = {
    "AU_DVA": rf"veteran|(?:gold|white|orange){_S}card",
    "DOB": r"born",
}
# A label is a whole word, but "_" separates words: client_tfn, tax_file_no.
# So does a change of case in a camelCase key: clientTfn, ClientTFN,
# clientTfnValue. A word that only holds a label's letters, such as
# "abnormal", "isAbnormal" or "ABNORMAL", is not a label. A label may end in
# "number", "no" or "num": Tax file number, TFN_no, patientMedicareNo.
_CAMEL = r"(?-i:(?<=[a-z])(?=[A-Z]))"  # clientTfn: lower case, then upper case
_CAMEL_END = rf"(?:{_CAMEL}|(?-i:(?<=[A-Z])(?=[A-Z][a-z])))"  # TFNValue
_NUMBER = rf"(?:{_S}(?:number|no|num))?"


def key_label(aliases: str, suffix: str = _NUMBER, words: str = "") -> re.Pattern[str]:
    """A label pattern that reads labels inside keys, in any case style.

    Join the words of an alias with LABEL_GAP: tax file, tax_file, tax-file.
    A change of case also parts words: taxFile. The aliases in words start a
    label only where a word starts, not after a change of case.
    """
    label = rf"(?:(?<![^\W_])|{_CAMEL})(?:{aliases})"
    if words:
        label = rf"(?:{label}|(?<![^\W_])(?:{words}))"
    return re.compile(
        rf"{label}{suffix}(?:(?![^\W_])|{_CAMEL_END})",
        re.IGNORECASE,
    )


LABEL_GAP = _S  # for labels built elsewhere with key_label
# A label that counts only where a word of its kind is on its line, or on the
# value's: "Document number" beside "passport", "Card number" beside "licence".
_GATED = {
    "AU_PASSPORT": (rf"document{_NO}", "passport"),
    "AU_DRIVER_LICENCE": (rf"card{_NO}", "licen[cs]e"),
}
_GATES = {kind: key_label(word, "") for kind, (_, word) in _GATED.items()}
_Labels = tuple[tuple[re.Pattern[str], bool], ...]  # each with: is it gated?


def _kind_labels(kind: str, aliases: str) -> _Labels:
    labels = [(key_label(aliases, words=_WORD_LABELS.get(kind, "")), False)]
    if kind in _GATED:
        labels.append((key_label(_GATED[kind][0], ""), True))
    return tuple(labels)


_LABEL_PATTERNS = {
    kind: _kind_labels(kind, aliases) for kind, aliases in _LABELS.items()
}
_ANY_LABEL = key_label(
    "|".join(_LABELS.values()), words="|".join(_WORD_LABELS.values())
)


def starts_label(text: str, index: int) -> bool:
    """Whether a label of a kind above starts at index."""
    return _ANY_LABEL.match(text, index) is not None


# A label in parentheses straight after the value, on its line: "... (TFN)".
_AFTER_OPEN = re.compile(r"[ \t\u00a0]*\([ \t\u00a0]*")
_AFTER_CLOSE = re.compile(r"[ \t\u00a0]*\)")
# The characters str.splitlines() breaks on; "\r\n" is one break.
_BREAK_CHARS = "\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029"
_LINE_BREAK = re.compile(r"\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]")
_LABEL_TAIL = re.compile(r"[ \t\u00a0:=#.-]*")  # may follow a label that ends a line
_CELL_BLANK = re.compile(r'[ \t"]*')  # all that may stand before a value in its cell
_DELIMITERS = (",", "\t", ";", "|")
# One extra character preserves the left word boundary at the edge of the slice.
_LABEL_LOOKBACK = (
    LABEL_WINDOW + max(map(len, (*_LABELS.values(), *_WORD_LABELS.values()))) + 1
)

MONTHS = (
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
)
# Each month's name and its three-letter abbreviation, and "sept".
MONTH_SPELLINGS = {
    spelling: number
    for number, name in enumerate(MONTHS, 1)
    for spelling in (name, name[:3])
} | {"sept": 9}
_MONTH_NAMES = "|".join(sorted(MONTH_SPELLINGS, key=len, reverse=True))
# A space between groups may be a no-break, figure or narrow no-break space.
_SP = r"[ \u00a0\u2007\u202f]"
_JOIN = r"[ \u00a0\u2007\u202f-]"  # joins a grouped value to a digit before it
_MOBILE = rf"4[0-9]{{2}}{_SP}?[0-9]{{3}}{_SP}?[0-9]{{3}}"
_LANDLINE = rf"[0-9]{{4}}{_SP}?[0-9]{{4}}"
_PLUS61 = rf"\+61{_SP}?(?:\(0\){_SP}?)?"  # +61, +61 (0)
_MONTH = rf"(?i:{_MONTH_NAMES})\.?"
_ORDINAL = r"(?i:st|nd|rd|th)?"
_YEAR = r"(?:[0-9]{4}|[0-9]{2})"  # a two-digit year may be of either century
# A time after an ISO date: Thh:mm, then :ss and a fraction, then Z or an offset.
_HOURS = r"(?:[01][0-9]|2[0-3])"
_TIME = (
    rf"T{_HOURS}:[0-5][0-9](?::[0-5][0-9](?:\.[0-9]{{1,9}})?)?"
    rf"(?:Z|[+-]{_HOURS}:[0-5][0-9])?"
)
_LOCAL_CHARS = r"A-Za-z0-9!#$%&'*+/=?^_{}|~\x60\-"
_DOMAIN_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
# The date forms the date-of-birth rules read, but for eight digits run
# together, which cannot be told from any other number.
_SEPARATED_DATE = (
    rf"[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}(?:{_TIME})?|"
    r"[0-9]{4}/[0-9]{1,2}/[0-9]{1,2}|"
    rf"[0-9]{{2}}-[0-9]{{2}}-{_YEAR}|"
    rf"[0-9]{{1,2}}/[0-9]{{1,2}}/{_YEAR}|"
    rf"[0-9]{{1,2}}\.[0-9]{{1,2}}\.{_YEAR}|"
    rf"[0-9]{{1,2}}-{_MONTH}-{_YEAR}|"
    rf"[0-9]{{1,2}}{_ORDINAL}{_SP}{_MONTH}(?:,?{_SP}[0-9]{{4}}|{_SP}[0-9]{{2}})|"
    rf"{_MONTH}{_SP}[0-9]{{1,2}}{_ORDINAL},?{_SP}[0-9]{{4}}"
)
_NO_DATE = rf"(?!(?:{_SEPARATED_DATE})(?![^\W_]))"  # no date starts here
_G3 = r"[0-9]{3}"
_FIRST = r"(?=[A-Za-z]{0,3}[0-9])[A-Za-z0-9]{1,4}"  # a group holding a digit


def _numeric(compact: str, *grouped: tuple[str, str, int | None]) -> str:
    """Compact digits, or a grouped form that does not continue a longer number.

    Each grouped form comes with its separator and the size of its last group.
    It is not taken after a digit and a space or hyphen, which join it to the
    number before, nor before its separator and another standalone group of
    that size. A separate number of any other size, such as a count or a date,
    does not hide the value before it.
    """
    alternatives = []
    for form, sep, size in grouped:
        after = "" if size is None else rf"(?!{sep}[0-9]{{{size}}}(?![^\W_]))"
        alternatives.append(rf"(?!(?<=[0-9]{_JOIN})[0-9])(?:{form}){after}")
    return "|".join((compact, *alternatives))


_SPACED9 = f"{_G3}{_SP}{_G3}{_SP}{_G3}"
_HYPHEN9 = f"{_G3}-{_G3}-{_G3}"
# Digits that do not start a longer number, a date (1/02/1980, 5 March 1980,
# 12-Mar-1980) or a time.
_ENDS = rf"(?![^\W_]|[/.:-][0-9]|{_JOIN}{_MONTH}(?![^\W_]))"
_LONE = rf"[0-9]{_ENDS}"  # the last group of 3-3-2-1 or 8-1
_SHORT = rf"[0-9]{{1,3}}{_ENDS}"  # a group of one to three digits after eight
# Four digits after a space that are not a plausible year, 19xx or 20xx.
_NOT_YEAR = r"(?!(?:19|20)[0-9]{2}(?![0-9]))[0-9]{4}(?![0-9])"
# 3-3-2 is not 3-3-2-1, 3-3-2-2 or 3-3-2-4 cut short. After a hyphen, any digit
# joins the eight to a longer number; only after a space can a date, a time or
# a year follow as a separate number.
_NO_MORE = rf"(?!-[0-9]|{_SP}{_SHORT}|{_SP}{_NOT_YEAR})"
_LAST = rf"(?:{_JOIN}{_LONE})?{_NO_MORE}"  # a lone ninth digit, if one follows
_FORMS = {
    # An older TFN has 8 digits, grouped 3-3-2, and never ends where a hyphen
    # and a digit, or a space and a group of one to three digits or of four
    # that is not a year, follow, which would leave the rest of a longer
    # number in clear.
    # A 9-digit TFN written with a lone last digit (3-3-2-1, 8-1, either
    # separator) is read whole. A separate number after the eight digits and a
    # space, such as a year or a date, does not hide them. See
    # recognizers._needs_label.
    "AU_TFN": _numeric(
        rf"[0-9]{{9}}|[0-9]{{8}}{_NO_MORE}",
        (_SPACED9, _SP, 3),
        (_HYPHEN9, "-", 3),
        (rf"[0-9]{{8}}{_JOIN}{_LONE}{_NO_MORE}", _SP, None),
        (f"{_G3}{_SP}{_G3}{_SP}[0-9]{{2}}{_LAST}", _SP, None),
        (f"{_G3}-{_G3}-[0-9]{{2}}{_LAST}", "-", None),
    ),
    "AU_ABN": _numeric(
        r"[0-9]{11}",
        (rf"[0-9]{{2}}(?:{_SP}[0-9]{{3}}){{3}}", _SP, 3),
        (r"[0-9]{2}(?:-[0-9]{3}){3}", "-", 3),
    ),
    "AU_ACN": _numeric(r"[0-9]{9}", (_SPACED9, _SP, 3), (_HYPHEN9, "-", 3)),
    # A lone digit after a grouped card is its reference number.
    "AU_MEDICARE": _numeric(
        r"[0-9]{10}(?:[/-]?[0-9])?",
        (
            rf"[0-9]{{4}}{_SP}[0-9]{{5}}{_SP}[0-9]"
            r"(?:[ \u00a0\u2007\u202f/-][0-9](?![^\W_]))?",
            _SP,
            None,
        ),
    ),
    "AU_IHI": _numeric(r"[0-9]{16}", (rf"[0-9]{{4}}(?:{_SP}[0-9]{{4}}){{3}}", _SP, 4)),
    "AU_DVA": (  # either case
        r"[NVQSWTnvqswt](?:[A-Za-z][0-9]{6}|[A-Za-z]{2}[0-9]{5}|[A-Za-z]{3}[0-9]{4}"
        r"| [0-9]{6})[A-Za-z]?"
    ),
    "AU_BSB": _numeric(
        r"[0-9]{6}", (f"{_G3}{_SP}{_G3}", _SP, 3), (f"{_G3}-{_G3}", "-", 3)
    ),
    "AU_NDIS": _numeric(r"[0-9]{9}", (_SPACED9, _SP, 3)),
    # One or two letters and seven digits, as one word, in either case. Not
    # looked for inside a machine-readable zone, where "<" pads the fields.
    "AU_PASSPORT": r"(?<!<)[A-Za-z]{1,2}[0-9]{7}(?!<)",
    # A licence or licence card number: 6 to 10 letters and digits, at least 4
    # of them digits, run together or grouped by single spaces or hyphens, a
    # digit in the first group. It never touches another number by a hyphen,
    # nor by a space unless that number is a date, so part of a longer number
    # is not taken. A spaced group never starts a date, and the value never
    # ends where a date or time goes on: 12/, 12:.
    "AU_DRIVER_LICENCE": (
        rf"(?<!<)(?<![0-9]{_JOIN})"
        r"(?:(?=(?:[A-Za-z]{0,6}[0-9]){4})[A-Za-z0-9]{6,10}"
        rf"|{_FIRST}(?:{_SP}{_NO_DATE}[0-9]{{2,4}}){{1,3}}"
        rf"|{_FIRST}(?:-[0-9]{{2,4}}){{1,3}})"
        rf"(?!-[0-9]|[/.:][0-9]|<|{_SP}{_NO_DATE}[0-9])"
    ),
    "AU_PHONE": _numeric(
        r"(?:0|\+61)4[0-9]{8}|(?:\(0[2378]\)|0[2378]|\+61[2378])[0-9]{8}",
        (rf"0{_MOBILE}|{_PLUS61}{_MOBILE}", _SP, 3),
        (rf"04[0-9]{{2}}-{_G3}-{_G3}", "-", 3),
        (rf"04{_SP}[0-9]{{4}}{_SP}[0-9]{{4}}", _SP, 4),  # 04 dddd dddd
        (rf"(?:\(0[2378]\)|0[2378]|{_PLUS61}[2378]){_SP}?{_LANDLINE}", _SP, 4),
    ),
    "EMAIL": (
        rf"(?<![{_LOCAL_CHARS}.])"
        rf"[{_LOCAL_CHARS}]+(?:\.[{_LOCAL_CHARS}]+)*"
        rf"@(?:{_DOMAIN_LABEL}\.)+[A-Za-z]{{2,63}}(?!-|\.[^\W_])"
    ),
    # Or eight digits run together: DDMMYYYY or YYYYMMDD, as the date orders allow.
    "DOB": rf"{_SEPARATED_DATE}|[0-9]{{8}}",
}
# No Unicode letter or digit touches a value. A digit after "+" belongs to an
# international number. Any change to these rules bumps RULES_VERSION
# (core/packs.py) or the AU pack's version.
FORMS = {
    kind: re.compile(rf"(?<![^\W_])(?!(?<=\+)[0-9])(?:{form})(?![^\W_])")
    for kind, form in _FORMS.items()
}


def _cells(row: str, delimiter: str) -> list[tuple[int, int]]:
    """The cell spans of one table row. A quoted cell may hold the delimiter."""
    spans = []
    start = 0
    quoted = False
    for index, char in enumerate(row):
        if char == '"':
            quoted = not quoted
        elif char == delimiter and not quoted:
            spans.append((start, index))
            start = index + 1
    spans.append((start, len(row)))
    return spans


def _row_shape(row: str, previous: tuple[str, int] | None) -> tuple[str, int] | None:
    """The row's delimiter and cell count, or None if it is not a table row."""
    fallback = None
    for delimiter in _DELIMITERS:
        if delimiter in row:
            count = (
                len(_cells(row, delimiter)) if '"' in row else row.count(delimiter) + 1
            )
            if count > 1:
                shape = (delimiter, count)
                if previous is None or previous == shape:
                    return shape
                if fallback is None:
                    fallback = shape
    return fallback


class LabelIndex:
    """Finds the label of a value in one text.

    A label counts on the value's own line, within LABEL_WINDOW characters
    before it, or alone in parentheses straight after it, as in "(TFN)",
    when the value's end is given. It also counts when it ends the line
    directly above and the value starts its line, and when it heads the
    value's column in a table: consecutive rows with the same delimiter and
    cell count, whose first row is the header. Tables are indexed once, on
    first use. A gated label counts only where a word of its kind is on the
    label's line or the value's.
    """

    def __init__(self, text: str) -> None:
        self._text = text
        self._starts: list[int] = []
        self._ends: list[int] = []
        self._shapes: list[tuple[str, int] | None] = []
        self._headers: list[int] = []
        self._labelled: dict[tuple[int, KindKey, int], frozenset[int]] = {}
        self._gated: dict[tuple[int, KindKey], bool] = {}
        self._named: dict[tuple[int, str], frozenset[int]] = {}
        self._cached_row = -1
        self._cells: list[tuple[int, int]] = []
        self._indexed = False

    def distance(self, kind: KindKey, start: int, end: int | None = None) -> int | None:
        """Characters between the label and the value, or None without one.

        A label on another line counts as LABEL_WINDOW, the farthest in reach.
        A label after the value is looked for only when end is given.
        """
        labels = _LABEL_PATTERNS.get(kind)
        if labels is None:
            return None
        window = self._text[max(0, start - _LABEL_LOOKBACK) : start]
        context = (window + " ").splitlines()[-1][:-1]
        distance = None
        for pattern, gated in labels:
            nearest = None
            for match in pattern.finditer(context):
                gap = len(context) - match.end()
                if gap <= LABEL_WINDOW:
                    nearest = gap
            if (
                nearest is not None
                and (distance is None or nearest < distance)
                and (not gated or self._gate(kind, start))
            ):
                distance = nearest
        if end is not None:
            after = self._after(kind, labels, end)
            if after is not None and (distance is None or after < distance):
                distance = after
        if distance is None and (
            self._above(kind, labels, start) or self._column(kind, labels, start)
        ):
            distance = LABEL_WINDOW
        return distance

    def _gate(self, kind: KindKey, *offsets: int) -> bool:
        """Whether a word of the kind is on the line of any of the offsets."""
        gate = _GATES[kind]
        for offset in offsets:
            row = self._row(offset)
            met = self._gated.get((row, kind))
            if met is None:
                found = gate.search(self._text, self._starts[row], self._ends[row])
                met = self._gated[(row, kind)] = found is not None
            if met:
                return True
        return False

    def _after(self, kind: KindKey, labels: _Labels, end: int) -> int | None:
        """The gap to a label alone in parentheses straight after the value."""
        text = self._text
        opening = _AFTER_OPEN.match(text, end)
        if opening is None:
            return None
        for pattern, gated in labels:
            label = pattern.match(text, opening.end())
            if (
                label is not None
                and _AFTER_CLOSE.match(text, label.end()) is not None
                and (not gated or self._gate(kind, end))
            ):
                return label.start() - end
        return None

    def _above(self, kind: KindKey, labels: _Labels, start: int) -> bool:
        text = self._text
        index = start
        while index and text[index - 1] in " \t":
            index -= 1
        if not index or text[index - 1] not in _BREAK_CHARS:
            return False
        end = index - 1
        if text[end] == "\n" and end and text[end - 1] == "\r":
            end -= 1
        window = text[max(0, end - _LABEL_LOOKBACK) : end]
        line = _LINE_BREAK.split(window)[-1]
        for pattern, gated in labels:
            found = list(pattern.finditer(line))
            if (
                found
                and _LABEL_TAIL.fullmatch(line, found[-1].end()) is not None
                and (not gated or self._gate(kind, end, start))
            ):
                return True
        return False

    def _index(self) -> None:
        text = self._text
        cursor = 0
        for match in _LINE_BREAK.finditer(text):
            self._starts.append(cursor)
            self._ends.append(match.start())
            cursor = match.end()
        self._starts.append(cursor)
        self._ends.append(len(text))
        previous = None
        for row, (start, end) in enumerate(zip(self._starts, self._ends, strict=True)):
            shape = _row_shape(text[start:end], previous)
            self._shapes.append(shape)
            if shape is not None and shape == previous:
                self._headers.append(self._headers[-1])
            else:
                self._headers.append(row if shape is not None else -1)
            previous = shape
        self._indexed = True

    def _header_columns(
        self,
        kind: KindKey,
        labels: _Labels,
        index: int,
        header: int,
        delimiter: str,
    ) -> frozenset[int]:
        """The columns whose header cell holds a label of the kind, worked out once.

        index picks the label pattern from labels.
        """
        key = (header, kind, index)
        pattern = labels[index][0]
        columns = self._labelled.get(key)
        if columns is None:
            base = self._starts[header]
            cells = _cells(self._text[base : self._ends[header]], delimiter)
            columns = frozenset(
                column
                for column, (first, last) in enumerate(cells)
                if pattern.search(self._text, base + first, base + last)
            )
            self._labelled[key] = columns
        return columns

    def _row(self, offset: int) -> int:
        if not self._indexed:
            self._index()
        return bisect_right(self._starts, offset) - 1

    def heads_table(self, offset: int) -> str | None:
        """The delimiter of the table whose header row holds offset, if any.

        A header row heads a table only when a row of its shape follows it.
        """
        row = self._row(offset)
        shape = self._shapes[row]
        if shape is None or row + 1 == len(self._starts):
            return None
        return shape[0] if self._headers[row + 1] == row else None

    def column_cells(
        self, key: str, heads: Callable[[str], bool], start: int, end: int
    ) -> Iterator[tuple[int, int]]:
        """The cells in rows from start to end under a header cell that heads.

        key names heads, so each header row is read once per key.
        """
        if not self._indexed:
            self._index()
        first, last = self._row(start), self._row(max(start, end - 1))
        for row in range(first, last + 1):
            header, shape = self._headers[row], self._shapes[row]
            if header in (-1, row) or shape is None:
                continue
            columns = self._named_columns(key, heads, header, shape[0])
            if not columns:
                continue
            base = self._starts[row]
            cells = _cells(self._text[base : self._ends[row]], shape[0])
            for column in sorted(columns):
                if column < len(cells):
                    yield base + cells[column][0], base + cells[column][1]

    def _named_columns(
        self, key: str, heads: Callable[[str], bool], header: int, delimiter: str
    ) -> frozenset[int]:
        found = self._named.get((header, key))
        if found is None:
            base = self._starts[header]
            cells = _cells(self._text[base : self._ends[header]], delimiter)
            found = frozenset(
                column
                for column, (first, last) in enumerate(cells)
                if heads(self._text[base + first : base + last])
            )
            self._named[(header, key)] = found
        return found

    def _column(self, kind: KindKey, labels: _Labels, start: int) -> bool:
        if not self._indexed:
            self._index()
        row = bisect_right(self._starts, start) - 1
        header = self._headers[row]
        shape = self._shapes[row]
        if header in (-1, row) or shape is None:
            return False
        columns: frozenset[int] = frozenset()
        for index, (_, gated) in enumerate(labels):
            labelled = self._header_columns(kind, labels, index, header, shape[0])
            if labelled and (
                not gated or self._gate(kind, self._starts[header], start)
            ):
                columns |= labelled
        if not columns:
            return False
        row_start = self._starts[row]
        offset = start - row_start
        if row != self._cached_row:
            self._cells = _cells(self._text[row_start : self._ends[row]], shape[0])
            self._cached_row = row
        column = bisect_right(self._cells, offset, key=lambda cell: cell[0]) - 1
        # Only blanks may come before the value in its cell. Matching in place
        # stops at the first other character, so a long cell is not copied
        # once for every value in it.
        cell_start = row_start + self._cells[column][0]
        return (
            column in columns
            and _CELL_BLANK.fullmatch(self._text, cell_start, start) is not None
        )


def label_distance(
    kind: KindKey, text: str, start: int, end: int | None = None
) -> int | None:
    """Distance to the value's label, if in reach. See LabelIndex."""
    return LabelIndex(text).distance(kind, start, end)
