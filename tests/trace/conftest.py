"""The test-name guard: a test ID must never hold an identifier.

A test ID is printed in every report and log, so a value in it is a leak.
The run stops at collection when an ID holds a run of six or more digits, a
digit group written like an identifier ("ddd ddd", "ddd-ddd"), or an "@".
Name parametrised cases with ids=, by kind, never by value.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

import pytest

RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("a run of six or more digits", re.compile(r"\d{6,}")),
    ("a digit group written like an identifier", re.compile(r"\d{3}[ -]\d{3}")),
    ("an @", re.compile("@")),
)


def refusals(node_ids: Iterable[str]) -> list[str]:
    """One line per refused ID: its file and the rule it breaks, never the ID."""
    found: list[str] = []
    for node_id in node_ids:
        where = node_id.split("::", 1)[0]
        found.extend(
            f"{where}: a test ID holds {name}"
            for name, rule in RULES
            if rule.search(node_id)
        )
    return found


def pytest_collection_modifyitems(
    session: pytest.Session, config: pytest.Config, items: list[pytest.Item]
) -> None:
    found = refusals(item.nodeid for item in items)
    if found:
        raise pytest.UsageError(
            "test IDs that could hold an identifier:\n"
            + "\n".join(found)
            + "\nName parametrised cases with ids=, by kind, never by value."
        )
