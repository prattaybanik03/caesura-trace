"""Find candidates by written form, then apply each kind's validation rules."""

import re
from collections.abc import Callable, Iterator, Set
from datetime import date

from caesura_trace.core import checksums
from caesura_trace.core.models import Basis, Finding, KindKey
from caesura_trace.core.policy import FORMS, MONTHS, LabelIndex

_CHECKSUMS: dict[KindKey, Callable[[str], bool]] = {
    "AU_TFN": checksums.valid_tfn,
    "AU_ABN": checksums.valid_abn,
    "AU_ACN": checksums.valid_acn,
    "AU_MEDICARE": checksums.valid_medicare,
    "AU_IHI": checksums.valid_ihi,
}
_NEEDS_LABEL_IF_COMPACT = frozenset(_CHECKSUMS) - {"AU_IHI"}
_LABELLED: dict[KindKey, Callable[[str], bool]] = {
    "AU_DVA": checksums.valid_dva,
    "AU_BSB": lambda value: checksums.valid_bsb(checksums.digits_only(value)),
    "AU_NDIS": lambda value: checksums.valid_ndis(checksums.digits_only(value)),
}
_ORDINALS = frozenset({"st", "nd", "rd", "th"})
_GROUPED = re.compile(r"[ \u00a0\u2007\u202f]")
_MONTH_NUMBERS = {
    spelling: number
    for number, name in enumerate(MONTHS, 1)
    for spelling in (name, name[:3])
}


def _calendar_date(year: int, month: int, day: int) -> bool:
    try:
        date(year, month, day)
    except ValueError:
        return False
    return True


def _valid_dob(value: str, date_orders: frozenset[str]) -> bool:
    first, second, third = (
        part
        for part in re.findall(r"[0-9]+|[^\W\d_]+", value)
        if part.lower() not in _ORDINALS
    )
    if len(first) == 4 and first.isdigit():
        return "YMD" in date_orders and _calendar_date(
            int(first), int(second), int(third)
        )
    if first.isalpha():  # February 3, 1990: the month name makes it unambiguous
        month = _MONTH_NUMBERS.get(first.lower())
        return (
            bool(date_orders & {"DMY", "MDY"})
            and month is not None
            and _calendar_date(int(third), month, int(second))
        )
    if second.isalpha():
        month = _MONTH_NUMBERS.get(second.lower())
        return (
            "DMY" in date_orders
            and month is not None
            and _calendar_date(int(third), month, int(first))
        )
    a, b, year = int(first), int(second), int(third)
    return ("DMY" in date_orders and _calendar_date(year, b, a)) or (
        "MDY" in date_orders and _calendar_date(year, a, b)
    )


def _needs_label(kind: KindKey, value: str) -> bool:
    if kind in _LABELLED or kind == "DOB":
        return True
    # Grouped by spaces, or by hyphens outside a Medicare number, a value
    # needs no label. A compact Medicare card with a separated IRN still does.
    grouped = _GROUPED.search(value) is not None or (
        kind != "AU_MEDICARE" and "-" in value
    )
    return kind in _NEEDS_LABEL_IF_COMPACT and not grouped


def value_key(kind: KindKey, value: str) -> str:
    """What makes two written values the same identifier of one kind."""
    if kind == "EMAIL":
        return value.lower()
    if kind == "DOB":
        return value
    if kind == "AU_DVA":
        return value.replace(" ", "").upper()
    digits = checksums.digits_only(value)
    return digits[:10] if kind == "AU_MEDICARE" else digits  # a card, with any IRN


def recognize(
    text: str,
    kind: KindKey,
    date_orders: frozenset[str],
    labels: LabelIndex | None = None,
    known: Set[str] = frozenset(),
    span: tuple[int, int] | None = None,
) -> Iterator[Finding]:
    """Yield validated candidates of one enabled kind, with offsets only.

    Pass one LabelIndex of the text when recognizing several kinds. A value
    whose value_key is in known needs no label: it was found elsewhere. With
    span, only text[start:end] is read for values: give whole lines, as no
    value crosses a line. Labels may lie outside it.
    """
    pattern = FORMS.get(kind)
    if pattern is None:
        return
    if labels is None:
        labels = LabelIndex(text)
    validator = _CHECKSUMS.get(kind)
    labelled_validator = _LABELLED.get(kind)
    for match in pattern.finditer(text, *(span or (0, len(text)))):
        value = match[0]
        if (
            _needs_label(kind, value)
            and (not known or value_key(kind, value) not in known)
            and labels.distance(kind, match.start(), match.end()) is None
        ):
            continue
        basis: Basis = "format"
        if validator is not None:
            if not validator(checksums.digits_only(value)):
                continue
            basis = "checksum"
        elif labelled_validator is not None or kind == "DOB":
            valid = (
                _valid_dob(value, date_orders)
                if labelled_validator is None
                else labelled_validator(value)
            )
            if not valid:
                continue
            basis = "label"
        yield Finding(
            kind=kind,
            start=match.start(),
            end=match.end(),
            basis=basis,
            recognizer=kind.removeprefix("AU_").lower(),
        )
