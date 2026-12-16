"""SYNTHETIC: every name is drawn from tests/trace/synthetic_names.py by seed.

Test IDs name the delimiter or header, never a name.
"""

from __future__ import annotations

from random import Random

import pytest

from tests.trace import synthetic_names as names
from tests.trace.test_names import found_alone, name_spans, scans_in_linear_time


@pytest.mark.parametrize("delimiter", [",", "\t", " | ", ";"])
def test_a_name_in_a_column_under_a_name_header_is_found(delimiter: str) -> None:
    rng = Random(17)
    rows = [names.full(rng), names.SHAPES["particle"](rng), names.family(rng)]
    lines = [delimiter.join(("Full name", "Ref"))]
    lines += [delimiter.join((row, f"r{i}")) for i, row in enumerate(rows)]
    text = "\n".join(lines)
    starts = [text.index(row) for row in rows]
    assert name_spans(text) == [
        (s, s + len(r)) for s, r in zip(starts, rows, strict=True)
    ]


def test_a_quoted_surname_first_cell_is_found_whole() -> None:
    value = names.surname_first(Random(18))
    text = f'Name,Ref\n"{value}",r1\n'
    found_alone(text, value)


def test_a_column_header_that_only_contains_a_label_word_is_not_a_name_header() -> None:
    value = names.full(Random(19))
    text = f"Company name,Ref\n{value},r1\n"
    assert name_spans(text) == []


@pytest.mark.parametrize("stop", ["", "."], ids=["letter", "initial"])
def test_a_lone_letter_in_a_name_column_is_not_a_name(stop: str) -> None:
    letter = names.given(Random(22))[0]
    assert name_spans(f"Name,Ref\n{letter}{stop},r1") == []


def test_a_tab_header_row_names_no_name() -> None:
    assert name_spans("Name\tSuburb\tRef\nx\ty\tz") == []


def test_a_name_column_is_read_in_linear_time() -> None:
    scans_in_linear_time("Name,Ref\n" + "Aa Bb van Cc,1\n" * 70_000)
