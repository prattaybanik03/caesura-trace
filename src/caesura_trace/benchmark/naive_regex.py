"""Simple Australian regex baseline by design: no checksum or label handling."""

import re

from caesura_trace.benchmark.models import Span

_PATTERNS = {
    "AU_TFN": r"[0-9]{3}(?:[ -]?[0-9]{3}){2}",
    "AU_ACN": r"[0-9]{3}(?: ?[0-9]{3}){2}",
    "AU_ABN": r"[0-9]{2}(?: ?[0-9]{3}){3}",
    "AU_MEDICARE": r"[0-9]{4} ?[0-9]{5} ?[0-9](?:[/-]?[0-9])?",
    "AU_IHI": r"[0-9]{4}(?: ?[0-9]{4}){3}",
    "AU_NDIS": r"[0-9]{3}(?: ?[0-9]{3}){2}",
    "AU_BSB": r"[0-9]{3}[ -]?[0-9]{3}",
    "AU_DVA": r"[A-Z] ?[A-Z]{0,3}[0-9]{4,7}[A-Z]?",
    "AU_PASSPORT": r"[A-Z]{1,2}[0-9]{7}",
    "AU_DRIVER_LICENCE": r"[A-Z]{0,2}[0-9]{6,10}",
    "AU_PHONE": (
        r"(?:\+61 ?[23478]|\(0[2378]\)|0[23478])"
        r" ?(?:[0-9]{2} ?[0-9]{3} ?[0-9]{3}|[0-9]{4} ?[0-9]{4})"
    ),
    "EMAIL": r"[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}",
    "DOB": (
        r"(?:[0-9]{4}-[0-9]{2}-[0-9]{2}|"
        r"[0-9]{1,2}[/-][0-9]{1,2}[/-][0-9]{4}|"
        r"[0-9]{1,2} [a-zA-Z]{3,9} [0-9]{4})"
    ),
}
_RULES = {
    kind: re.compile(rf"(?<!\w)(?:{pattern})(?!\w)")
    for kind, pattern in _PATTERNS.items()
}
SUPPORTED_KINDS = tuple(sorted(_RULES))


def find(text: str) -> tuple[Span, ...]:
    return tuple(
        Span(kind=kind, start=match.start(), end=match.end())
        for kind, pattern in _RULES.items()
        for match in pattern.finditer(text)
    )
