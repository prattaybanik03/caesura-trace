"""Find candidates by written form, then apply each kind's validation rules."""

import re
from collections.abc import Callable, Iterator, Mapping, Set
from datetime import date
from types import MappingProxyType

from caesura_trace.core import checksums
from caesura_trace.core.models import Basis, Finding, KindKey
from caesura_trace.core.names import NAME_KIND, find_names, name_key
from caesura_trace.core.policy import FORMS, MONTH_SPELLINGS, LabelIndex

# Kinds with a check digit, each with its check of the value's digits. The
# folder scan reads it too, so it is read-only.
CHECKSUMS: Mapping[KindKey, Callable[[str], bool]] = MappingProxyType(
    {
        "AU_TFN": checksums.valid_tfn,
        "AU_ABN": checksums.valid_abn,
        "AU_ACN": checksums.valid_acn,
        "AU_MEDICARE": checksums.valid_medicare,
        "AU_IHI": checksums.valid_ihi,
    }
)
_NEEDS_LABEL_IF_COMPACT = frozenset(CHECKSUMS) - {"AU_IHI"}
_LABELLED: dict[KindKey, Callable[[str], bool]] = {
    "AU_DVA": checksums.valid_dva,
    "AU_BSB": lambda value: checksums.valid_bsb(checksums.digits_only(value)),
    "AU_NDIS": lambda value: checksums.valid_ndis(checksums.digits_only(value)),
    "AU_PASSPORT": checksums.valid_passport,
    "AU_DRIVER_LICENCE": lambda value: (
        checksums.valid_driver_licence(value)
        and not _reads_as_date(value)
        and not _reads_as_range_or_service_number(value)
    ),
}
# Kinds with no check digit whose shape other values share: they rank below
# every other kind, so they never take a value that passes another kind's
# check, nor a phone number.
RANKED_LAST: frozenset[KindKey] = frozenset({"AU_PASSPORT", "AU_DRIVER_LICENCE"})
_ORDINALS = frozenset({"st", "nd", "rd", "th"})
_GROUPED = re.compile(r"[ \u00a0\u2007\u202f]")
_DIGIT_GROUPS = re.compile(r"[0-9]+")
_GROUP_SEPARATORS = re.compile(r"[ \u00a0\u2007\u202f-]")
_ISO_DATE_TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?=T)")
# The eight-digit spellings, each a slice of the digits for year, month and day.
_COMPACT = {
    "DMY": (slice(4, 8), slice(2, 4), slice(0, 2)),
    "MDY": (slice(4, 8), slice(0, 2), slice(2, 4)),
    "YMD": (slice(0, 4), slice(4, 6), slice(6, 8)),
}


def _calendar_date(year: str, month: int, day: int) -> bool:
    """Whether the date exists. A two-digit year may be of either century."""
    number = int(year)
    for candidate in (1900 + number, 2000 + number) if len(year) == 2 else (number,):
        try:
            date(candidate, month, day)
        except ValueError:
            continue
        return True
    return False


def _valid_dob(value: str, date_orders: frozenset[str]) -> bool:
    iso = _ISO_DATE_TIME.match(value)
    if iso is not None:  # the time was checked by its written form
        value = iso[0]
    if len(value) == 8 and value.isdigit():
        return any(
            _calendar_date(value[year], int(value[month]), int(value[day]))
            for order, (year, month, day) in _COMPACT.items()
            if order in date_orders
        )
    first, second, third = (
        part
        for part in re.findall(r"[0-9]+|[^\W\d_]+", value)
        if part.lower() not in _ORDINALS
    )
    if len(first) == 4 and first.isdigit():
        return "YMD" in date_orders and _calendar_date(first, int(second), int(third))
    if first.isalpha():  # February 3, 1990: the month name makes it unambiguous
        month = MONTH_SPELLINGS.get(first.lower())
        return (
            bool(date_orders & {"DMY", "MDY"})
            and month is not None
            and _calendar_date(third, month, int(second))
        )
    if second.isalpha():
        month = MONTH_SPELLINGS.get(second.lower())
        return (
            "DMY" in date_orders
            and month is not None
            and _calendar_date(third, month, int(first))
        )
    a, b = int(first), int(second)
    return ("DMY" in date_orders and _calendar_date(third, b, a)) or (
        "MDY" in date_orders and _calendar_date(third, a, b)
    )


def _reads_as_date(value: str) -> bool:
    """Digits grouped 2-2-4, 4-2-2 or 2-2-2 that make a date, as an expiry does.

    A four-digit year counts from 1900 to 2099.
    """
    groups = _GROUP_SEPARATORS.split(value)
    sizes = [len(group) for group in groups]
    if not all(group.isdigit() for group in groups):
        return False
    if sizes == [4, 2, 2]:
        year, days_and_months = groups[0], [(groups[2], groups[1])]
    elif sizes in ([2, 2, 4], [2, 2, 2]):
        year = groups[2]
        days_and_months = [(groups[0], groups[1]), (groups[1], groups[0])]
    else:
        return False
    if len(year) == 4 and not 1900 <= int(year) <= 2099:
        return False
    return any(
        _calendar_date(year, int(month), int(day)) for day, month in days_and_months
    )


def _year(group: str) -> bool:
    return len(group) == 4 and 1900 <= int(group) <= 2099


def _clock_time(group: str) -> bool:
    return len(group) == 4 and int(group[:2]) <= 23 and int(group[2:]) <= 59


def _reads_as_range_or_service_number(value: str) -> bool:
    """A year range, a time range or a 13, 1300, 1800 or 1900 number.

    A year range is a year from 1900 to 2099, then two digits or another
    such year: 2019-20, 2019-2024, 2019 2024. A time range is hhmm-hhmm.
    A service number is 13 grouped 2-2-2, or ten digits starting 1300, 1800
    or 1900, in any grouping.
    """
    groups = _GROUP_SEPARATORS.split(value)
    if not all(group.isdigit() for group in groups):
        return False
    sizes = [len(group) for group in groups]
    digits = "".join(groups)
    years = sizes in ([4, 2], [4, 4]) and _year(groups[0])
    if years and (sizes[1] == 2 or _year(groups[1])):
        return True
    if sizes == [4, 4] and "-" in value and all(map(_clock_time, groups)):
        return True
    if sizes == [2, 2, 2] and groups[0] == "13":
        return True
    return len(digits) == 10 and digits[:4] in ("1300", "1800", "1900")


def _older_tfn(kind: KindKey, value: str) -> bool:
    """An 8-digit TFN, in any written form."""
    return kind == "AU_TFN" and len(checksums.digits_only(value)) == 8


def _tfn_grouped_unusually(kind: KindKey, value: str) -> bool:
    """A 9-digit TFN not run together or grouped 3-3-3: 3-3-2-1 or 8-1."""
    groups = [len(group) for group in _DIGIT_GROUPS.findall(value)]
    return kind == "AU_TFN" and groups not in ([9], [3, 3, 3])


def _needs_label(kind: KindKey, value: str) -> bool:
    if (
        kind in _LABELLED
        or kind == "DOB"
        or _older_tfn(kind, value)
        or _tfn_grouped_unusually(kind, value)
    ):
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
    if kind == NAME_KIND:
        return name_key(value)
    if kind == "DOB":
        return value
    if kind == "AU_DVA":
        return value.replace(" ", "").upper()
    if kind == "AU_PASSPORT":
        return value.upper()
    if kind == "AU_DRIVER_LICENCE":
        return checksums.digits_only(value).upper()
    if kind == "AU_PHONE":  # its national form: +61, +61 (0) and (0X) read as 0X
        digits = re.sub(r"[^0-9+]", "", value)
        if digits.startswith("+61"):
            return "0" + digits[3:].removeprefix("0")
        return digits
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
    if labels is None:
        labels = LabelIndex(text)
    if kind == NAME_KIND:
        yield from find_names(text, labels, known, span)
        return
    pattern = FORMS.get(kind)
    if pattern is None:
        return
    validator = CHECKSUMS.get(kind)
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
            # An 8-digit TFN's check is weak and from secondary sources: its
            # label found it, so a nearer label of another kind outranks it.
            basis = "label" if _older_tfn(kind, value) else "checksum"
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
