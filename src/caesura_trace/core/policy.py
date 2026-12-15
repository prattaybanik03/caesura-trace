"""Written forms and nearby labels used by the built-in recognizers."""

import re

from caesura_trace.core.models import KindKey

LABEL_WINDOW = 40
_LABELS = {
    "AU_TFN": r"TFN|tax file",
    "AU_ABN": r"ABN",
    "AU_ACN": r"ACN",
    "AU_MEDICARE": r"Medicare",
    "AU_IHI": r"IHI|healthcare identifier",
    "AU_DVA": r"DVA|veteran|gold card|white card",
    "AU_BSB": r"BSB",
    "AU_NDIS": r"NDIS",
    "DOB": r"DOB|D\.O\.B|date of birth|born",
}
_LABEL_PATTERNS = {
    kind: re.compile(rf"\b(?:{aliases})\b", re.IGNORECASE)
    for kind, aliases in _LABELS.items()
}
# One extra character preserves the left word boundary at the edge of the slice.
_LABEL_LOOKBACK = LABEL_WINDOW + max(map(len, _LABELS.values())) + 1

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
_MONTH_NAMES = "|".join(
    name if len(name) == 3 else f"{name}|{name[:3]}" for name in MONTHS
)
_MOBILE = r"4[0-9]{2} ?[0-9]{3} ?[0-9]{3}"
_LANDLINE = r"[0-9]{4} ?[0-9]{4}"
_LOCAL_CHARS = r"A-Za-z0-9!#$%&'*+/=?^_{}|~\x60\-"
_DOMAIN_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
_G3 = r"[0-9]{3}"


def _numeric(compact: str, *grouped: tuple[str, str, int | None]) -> str:
    """Compact digits, or a grouped form that does not continue a longer number.

    Each grouped form comes with its separator and the size of its last group.
    It is not taken after a digit and that separator, nor before that separator
    and another standalone group of that size. A separate number of any other
    size, such as a count or a date, does not hide the value before it.
    """
    alternatives = []
    for form, sep, size in grouped:
        after = "" if size is None else rf"(?!{sep}[0-9]{{{size}}}(?![^\W_]))"
        alternatives.append(rf"(?!(?<=[0-9]{sep})[0-9])(?:{form}){after}")
    return "|".join((compact, *alternatives))


_FORMS = {
    "AU_TFN": _numeric(
        r"[0-9]{9}", (f"{_G3} {_G3} {_G3}", " ", 3), (f"{_G3}-{_G3}-{_G3}", "-", 3)
    ),
    "AU_ABN": _numeric(r"[0-9]{11}", (r"[0-9]{2}(?: [0-9]{3}){3}", " ", 3)),
    "AU_ACN": _numeric(r"[0-9]{9}", (f"{_G3} {_G3} {_G3}", " ", 3)),
    # A lone digit after a grouped card is its reference number.
    "AU_MEDICARE": _numeric(
        r"[0-9]{10}(?:[/-]?[0-9])?",
        (r"[0-9]{4} [0-9]{5} [0-9](?:[ /-][0-9](?![^\W_]))?", " ", None),
    ),
    "AU_IHI": _numeric(r"[0-9]{16}", (r"[0-9]{4}(?: [0-9]{4}){3}", " ", 4)),
    "AU_DVA": (
        r"[NVQSWT](?:[A-Z][0-9]{6}|[A-Z]{2}[0-9]{5}|[A-Z]{3}[0-9]{4}| [0-9]{6})[A-Z]?"
    ),
    "AU_BSB": _numeric(r"[0-9]{6}", (f"{_G3} {_G3}", " ", 3), (f"{_G3}-{_G3}", "-", 3)),
    "AU_NDIS": _numeric(r"[0-9]{9}", (f"{_G3} {_G3} {_G3}", " ", 3)),
    "AU_PHONE": _numeric(
        r"(?:0|\+61)4[0-9]{8}|(?:\(0[2378]\)|0[2378]|\+61[2378])[0-9]{8}",
        (rf"0{_MOBILE}|\+61 ?{_MOBILE}", " ", 3),
        (rf"(?:\(0[2378]\)|0[2378]|\+61 ?[2378]) ?{_LANDLINE}", " ", 4),
    ),
    "EMAIL": (
        rf"(?<![{_LOCAL_CHARS}.])"
        rf"[{_LOCAL_CHARS}]+(?:\.[{_LOCAL_CHARS}]+)*"
        rf"@(?:{_DOMAIN_LABEL}\.)+[A-Za-z]{{2,63}}(?!-|\.[^\W_])"
    ),
    "DOB": (
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}|"
        r"[0-9]{2}-[0-9]{2}-[0-9]{4}|"
        r"[0-9]{1,2}/[0-9]{1,2}/[0-9]{4}|"
        rf"[0-9]{{1,2}} (?i:{_MONTH_NAMES}) [0-9]{{4}}"
    ),
}
# No Unicode letter or digit touches a value. A digit after "+" belongs to an
# international number. Any change to these rules bumps RULES_VERSION
# (core/packs.py) or the AU pack's version.
FORMS = {
    kind: re.compile(rf"(?<![^\W_])(?!(?<=\+)[0-9])(?:{form})(?![^\W_])")
    for kind, form in _FORMS.items()
}


def label_distance(kind: KindKey, text: str, start: int) -> int | None:
    """Distance to the last matching label on this line, if in range."""
    pattern = _LABEL_PATTERNS.get(kind)
    if pattern is None:
        return None
    window = text[max(0, start - _LABEL_LOOKBACK) : start]
    lines = (window + " ").splitlines()
    context = lines[-1][:-1]
    distance = None
    for match in pattern.finditer(context):
        gap = len(context) - match.end()
        if gap <= LABEL_WINDOW:
            distance = gap
    return distance
