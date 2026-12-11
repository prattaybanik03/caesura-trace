"""Validation errors, shown without the input that caused them.

``hide_input_in_errors`` keeps a refused value out of a ValidationError's
text, but not out of its location: a bad dict key or an unknown field name
is the location itself, so ``str(error)`` can still show a value. Show a
validation error only through ``safe_errors``, never ``str(error)``,
``error.errors()`` or ``error.json()``, and raise from it with ``from None``.
"""

from __future__ import annotations

from pydantic import BaseModel, ValidationError

from caesura_trace.core.models import Frozen

HIDDEN = "<key>"
MARKERS = frozenset({"[key]"})  # Pydantic's own marker for a dict key
# An int place is a list index or an int dict key. A key can be a value, so
# only a small int (a plausible index) is shown.
LARGEST_SHOWN_INT = 9999


def _field_names() -> frozenset[str]:
    """Every field name of every model built on Frozen: names, never values."""
    names: set[str] = set()
    todo: list[type[BaseModel]] = [Frozen]
    while todo:
        model = todo.pop()
        names.update(model.model_fields)
        todo.extend(model.__subclasses__())
    return frozenset(names)


def safe_errors(error: ValidationError) -> list[str]:
    """One line per error: "Model: place: type".

    A place part is shown only if it is a known field name or an int up to
    LARGEST_SHOWN_INT; anything else is <key>.
    """
    known = _field_names() | MARKERS
    lines: list[str] = []
    for item in error.errors(
        include_input=False, include_url=False, include_context=False
    ):
        parts = [
            str(part)
            if (isinstance(part, int) and 0 <= part <= LARGEST_SHOWN_INT)
            or (isinstance(part, str) and part in known)
            else HIDDEN
            for part in item["loc"]
        ]
        lines.append(f"{error.title}: {'.'.join(parts) or HIDDEN}: {item['type']}")
    return lines
