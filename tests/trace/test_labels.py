"""SYNTHETIC: values come from seeded generators; test IDs name layouts only."""

import random

import pytest

from caesura_trace.core.policy import LABEL_WINDOW, LabelIndex, label_distance
from caesura_trace.core.recognizers import recognize
from caesura_trace.packs import DEFAULT_PACKS
from tests.trace.test_checksums import make_tfn

ORDERS = frozenset(o for pack in DEFAULT_PACKS for o in pack.date_orders)


def tfn() -> str:
    return make_tfn(random.Random(11))


def found(text: str, kind: str = "AU_TFN") -> bool:
    return any(True for _ in recognize(text, kind, ORDERS))


@pytest.mark.parametrize(
    "label",
    [
        "tax_file_number",
        "client_tfn",
        "TFN_no",
        "tax-file-no",
        "Tax File No.",
        '"tfn"',
    ],
    ids=["snake-case", "prefixed-key", "suffixed-key", "hyphens", "abbrev", "json"],
)
def test_labels_inside_keys(label: str) -> None:
    assert found(f"{label}: {tfn()}")


@pytest.mark.parametrize(
    ("kind", "label"),
    [
        ("AU_ABN", "Australian Business Number"),
        ("AU_ACN", "Australian Company Number"),
        ("AU_IHI", "Individual Healthcare Identifier"),
        ("AU_BSB", "Bank State Branch"),
        ("AU_DVA", "Orange Card"),
        ("DOB", "Birth date"),
        ("DOB", "birthdate"),
        ("DOB", "Birthday"),
    ],
)
def test_long_label_names(kind: str, label: str) -> None:
    text = f"{label}: x"
    assert label_distance(kind, text, len(text) - 1) == 2


@pytest.mark.parametrize(
    ("layout", "is_found"),
    [
        ("Tax file number:\n{v}", True),
        ("TFN\r\n   {v}", True),
        ("TFN = {v}", True),
        ("TFN:\n\n{v}", False),
        ("TFN: see below\n{v}", False),
        ("TFN:\nref {v}", False),
        ("TFN:\nx\n{v}", False),
    ],
    ids=[
        "label-ends-line-above",
        "crlf-and-indent",
        "unicode-break",
        "blank-line-between",
        "text-after-label",
        "value-not-first",
        "two-lines-up",
    ],
)
def test_label_on_the_line_above(layout: str, is_found: bool) -> None:
    assert found(layout.format(v=tfn())) is is_found


@pytest.mark.parametrize(
    ("layout", "is_found"),
    [
        ("name,tfn,state\nA,{v},NSW\nB,{w},VIC", True),
        ("name\ttax file number\nA\t{v}\nB\t{w}", True),
        ('name;"Client TFN";note\nA;{v};"x;y"\nB;{w};z', True),
        ("| name | TFN |\n| A | {v} |\n| B | {w} |", True),
        ("name,tfn\n\nA,{v}\nB,{w}", False),
        ("name,state,tfn\nA,{v},NSW\nB,{w},VIC", False),
        ("name,tfn,state\nA,{v}\nB,{w}", False),
        ("tfn,x\nA,ref {v}\nB,ref {w}", False),
    ],
    ids=[
        "csv",
        "tsv",
        "quoted-semicolon",
        "pipe-table",
        "blank-line-breaks-table",
        "other-column",
        "different-cell-count",
        "text-before-value-in-cell",
    ],
)
def test_label_in_a_column_header(layout: str, is_found: bool) -> None:
    rng = random.Random(12)
    first, second = make_tfn(rng), make_tfn(rng)
    text = layout.format(v=first, w=second)
    starts = [text.index(first), text.index(second)]
    index = LabelIndex(text)
    distances = [index.distance("AU_TFN", start) for start in starts]
    assert distances == ([LABEL_WINDOW] * 2 if is_found else [None] * 2)
    assert found(text) is is_found


def test_header_row_itself_is_not_labelled() -> None:
    value = tfn()
    text = f"{value},tfn\nA,B"
    assert LabelIndex(text).distance("AU_TFN", 0) is None
