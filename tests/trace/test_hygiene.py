"""The test-name guard refuses an ID that could hold an identifier.

SYNTHETIC: every digit string here is drawn from a seeded generator.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import cast

import pytest

from tests.conftest import pytest_collection_modifyitems, refusals

RNG = random.Random(2)


def digits(count: int) -> str:
    return "".join(RNG.choice("0123456789") for _ in range(count))


@dataclass
class FakeItem:
    nodeid: str


def node_id(param: str) -> str:
    return f"tests/trace/test_x.py::test_x[{param}]"


@pytest.mark.parametrize(
    "param",
    [
        digits(9),
        f"{digits(3)} {digits(3)}",
        f"{digits(3)}-{digits(3)}",
        f"sample{digits(3)}@example.org",
        f"{digits(3)}.{digits(3)}.{digits(3)}",
        f"{digits(3)}_{digits(3)}_{digits(3)}",
        f"{digits(3)}/{digits(3)}",
        f"{digits(2)}/{digits(2)}/{digits(4)}",
        f"{digits(2)}-{digits(2)}-{digits(4)}",
        f"{digits(4)}-{digits(2)}-{digits(2)}",
        f"{digits(3)},{digits(3)},{digits(3)}",
    ],
    ids=[
        "nine-digit-run",
        "spaced-group",
        "hyphened-group",
        "at-sign",
        "dotted-groups",
        "underscored-groups",
        "slashed-group",
        "date-slashes",
        "date-hyphens",
        "date-iso",
        "comma-groups",
    ],
)
def test_the_guard_refuses_an_id(param: str) -> None:
    found = refusals([node_id(param)])
    assert found != []
    assert all(param not in line for line in found)


@pytest.mark.parametrize(
    "param",
    ["AU_TFN", "EMAIL-dob-12345", "trace-0.1", "len-33"],
    ids=["kind", "short-digits", "version", "length"],
)
def test_the_guard_allows_an_id(param: str) -> None:
    assert refusals([node_id(param)]) == []


def test_the_hook_stops_the_run() -> None:
    items = cast(list[pytest.Item], [FakeItem(node_id(digits(9)))])
    session = cast(pytest.Session, None)
    config = cast(pytest.Config, None)
    with pytest.raises(pytest.UsageError, match="test IDs that could hold"):
        pytest_collection_modifyitems(session, config, items)


def test_the_hook_passes_clean_ids() -> None:
    items = cast(list[pytest.Item], [FakeItem(node_id("AU_TFN"))])
    session = cast(pytest.Session, None)
    config = cast(pytest.Config, None)
    pytest_collection_modifyitems(session, config, items)


def test_the_refusal_never_echoes_digits_from_the_file_name() -> None:
    value = digits(9)
    found = refusals([f"tests/trace/test_{value}.py::test_x"])
    assert found != []
    assert all(value not in line for line in found)


def test_pytest_loaded_the_guard(request: pytest.FixtureRequest) -> None:
    # Calling the hook directly (above) would still pass if pytest never
    # loaded this conftest. This proves the running session registered it.
    loaded = [
        plugin
        for plugin in request.config.pluginmanager.get_plugins()
        if getattr(plugin, "pytest_collection_modifyitems", None)
        is pytest_collection_modifyitems
    ]
    assert loaded != []
