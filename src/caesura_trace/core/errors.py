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
    """One line per error: "Model: place: type". Any unknown place is <key>."""
    known = _field_names() | MARKERS
    lines: list[str] = []
    for item in error.errors(
        include_input=False, include_url=False, include_context=False
    ):
        parts = [
            str(part) if isinstance(part, int) or part in known else HIDDEN
            for part in item["loc"]
        ]
        lines.append(f"{error.title}: {'.'.join(parts) or HIDDEN}: {item['type']}")
    return lines
