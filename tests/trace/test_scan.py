"""SYNTHETIC: values in scan tests are generated from seeds."""

import ast
import random
import re
from collections import Counter
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path

import pytest

from caesura_trace.core.checksums import valid_abn, valid_acn, valid_tfn
from caesura_trace.core.models import ScanResult
from caesura_trace.core.packs import Pack, kind_order
from caesura_trace.core.scan import scan
from caesura_trace.packs import COMMON, DEFAULT_PACKS
from tests.trace.test_checksums import make_abn, make_acn, make_medicare, make_tfn
from tests.trace.test_packs import ZZ
from tests.trace.test_recognizers import written_forms


def test_scan_returns_sorted_winners_and_counts_without_values() -> None:
    forms = written_forms(7)
    examples = [forms[kind][0] for kind in forms] + [forms["EMAIL"][0]]
    text = "\n".join(label + value for label, value in examples)
    result = scan(text, packs=DEFAULT_PACKS)
    declared = kind_order(DEFAULT_PACKS)
    assert all(f.kind in declared for f in result.findings)
    assert all(a.end <= b.start for a, b in pairwise(result.findings))
    assert result.counts == Counter(f.kind for f in result.findings)
    assert result.counts == {kind: 2 if kind == "EMAIL" else 1 for kind in forms}
    serialized = result.model_dump_json()
    assert all(
        value not in serialized and value not in repr(result) for _, value in examples
    )


def test_hard_negatives() -> None:
    rng = random.Random(7)
    tfn, medicare = make_tfn(rng), make_medicare(rng)
    changed_tfn = tfn[:-1] + str((int(tfn[-1]) + 1) % 10)
    changed_medicare = medicare[:8] + str((int(medicare[8]) + 1) % 10) + medicare[9:]
    text = (
        f"Order ID: {tfn}\nSKU: {make_acn(rng)}\n"
        f"Invoice number: {make_abn(rng)}\nTracking code: {medicare}\n"
        f"TFN: {changed_tfn}\nMedicare: {changed_medicare}"
    )
    assert scan(text, packs=DEFAULT_PACKS).findings == ()


def test_empty_and_unknown_pack_kinds() -> None:
    forms = written_forms(7)
    tfn_label, tfn = forms["AU_TFN"][0]
    _, email = forms["EMAIL"][0]
    text = f"{tfn_label}{tfn}\n{email}"
    assert scan("", packs=DEFAULT_PACKS) == ScanResult(findings=(), counts={})
    assert scan(text, packs=()).findings == ()
    assert scan(text, packs=(ZZ,)).findings == ()
    assert scan(text, packs=(COMMON,)).counts == {"EMAIL": 1}
    assert scan(text, packs=(*DEFAULT_PACKS, ZZ)) == scan(text, packs=DEFAULT_PACKS)


@pytest.mark.parametrize(
    ("kind", "form_index"),
    [
        pytest.param("AU_PHONE", 2, id="international"),
        pytest.param("AU_PHONE", 4, id="parenthesized"),
        pytest.param("AU_DVA", 0, id="letter-led"),
    ],
)
def test_non_digit_led_forms_after_numbered_context(kind: str, form_index: int) -> None:
    seed = 7
    label, value = written_forms(seed)[kind][form_index]
    prefix = f"{label}line {seed} "
    result = scan(prefix + value, packs=DEFAULT_PACKS)
    assert [(f.kind, f.start, f.end) for f in result.findings] == [
        (kind, len(prefix), len(prefix) + len(value))
    ]


def test_grouped_number_suffix_after_digit_remains_rejected() -> None:
    seed = 7
    label, value = written_forms(seed)["AU_TFN"][1]
    assert scan(f"{label}{seed} {value}", packs=DEFAULT_PACKS).findings == ()


def test_contact_line_keeps_email_and_phone() -> None:
    forms = written_forms(7)
    _, email = forms["EMAIL"][0]
    _, mobile = forms["AU_PHONE"][0]
    phone_start = len(email) + 1
    found = scan(f"{email} {mobile} 9am", packs=DEFAULT_PACKS).findings
    assert [(f.kind, f.start, f.end) for f in found] == [
        ("EMAIL", 0, len(email)),
        ("AU_PHONE", phone_start, phone_start + len(mobile)),
    ]


def test_international_mobile_is_not_read_as_a_grouped_abn() -> None:
    rng = random.Random(7)
    mobile = next(
        digits
        for _ in range(10_000)
        if valid_abn("61" + (digits := f"4{rng.randrange(10**8):08d}"))
    )
    value = "+61 " + " ".join((mobile[:3], mobile[3:6], mobile[6:]))
    found = scan(f"Call {value} today", packs=DEFAULT_PACKS).findings
    assert [(f.kind, f.start, f.end) for f in found] == [
        ("AU_PHONE", 5, 5 + len(value))
    ]


def test_hyphenated_date_requires_two_digit_day_and_month() -> None:
    label, slash_date = written_forms(7)["DOB"][0]
    day, month, year = slash_date.split("/")
    for date in (f"{day}-{month.zfill(2)}-{year}", f"{day.zfill(2)}-{month}-{year}"):
        assert scan(label + date, packs=DEFAULT_PACKS).findings == ()


def test_scan_respects_loaded_date_orders() -> None:
    year = random.Random(7).randrange(1970, 2000)
    text = f"DOB: 2/17/{year}\nDOB: 17/2/{year}\nDOB: {year}-02-17"
    mdy = Pack(name="ZZ", version=1, kinds=(), date_orders=("MDY",))
    assert scan(text, packs=(COMMON,)).findings == ()
    first_line_end = text.index("\n")
    mdy_result = scan(text, packs=(COMMON, mdy))
    assert tuple(f.end for f in mdy_result.findings) == (first_line_end,)
    result = scan(text, packs=DEFAULT_PACKS)
    assert result.counts == {"DOB": 2}
    assert all(f.start > first_line_end for f in result.findings)


_FULL_VERSION = re.compile(r"trace-[0-9]+\.[0-9]+(?:\+[A-Z][A-Z0-9]*-[0-9]+)+")


def policy_version_literals(source: str) -> list[int]:
    tree = ast.parse(source)
    docstrings = {
        node.body[0].value
        for node in ast.walk(tree)
        if isinstance(
            node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
        )
        and ast.get_docstring(node, clean=False) is not None
        and isinstance(node.body[0], ast.Expr)
    }
    return [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and node not in docstrings
        and isinstance(node.value, str)
        and _FULL_VERSION.fullmatch(node.value)
    ]


def test_ast_rejects_assignment_and_other_executable_literals() -> None:
    version = "trace-1.2+ZZ-3"
    source = f"{version!r}\nVERSION = {version!r}\n{version!r}\n"
    assert policy_version_literals(source) == [2, 3]


@pytest.mark.parametrize("forbidden", ["EntityKind", "POLICY_VERSION"])
def test_core_does_not_define_closed_kinds_or_full_version(forbidden: str) -> None:
    core = Path(__file__).resolve().parents[2] / "src" / "caesura_trace" / "core"
    paths = sorted(core.rglob("*.py"))
    assert paths
    for path in paths:
        source = path.read_text(encoding="utf-8")
        assert not re.search(rf"\b{forbidden}\b", source), path.name
        assert not policy_version_literals(source), path.name


def _ndis_passing(check: Callable[[str], bool]) -> str:
    rng = random.Random(9)
    return next(
        digits
        for _ in range(10_000)
        if check(digits := f"43{rng.randrange(10**7):07d}")
    )


@pytest.mark.parametrize("grouping", ["compact", "spaced"])
@pytest.mark.parametrize("check", [valid_tfn, valid_acn], ids=["tfn", "acn"])
def test_a_labelled_ndis_number_stays_ndis(
    check: Callable[[str], bool], grouping: str
) -> None:
    digits = _ndis_passing(check)
    value = (
        digits if grouping == "compact" else f"{digits[:3]} {digits[3:6]} {digits[6:]}"
    )
    found = scan(f"NDIS: {value}", packs=DEFAULT_PACKS).findings
    assert [(f.kind, f.start, f.end) for f in found] == [("AU_NDIS", 6, 6 + len(value))]


def test_account_number_after_a_bsb_is_not_a_tfn() -> None:
    # The digits after the hyphen, with the account number, pass the TFN check.
    rng = random.Random(9)
    tfn = make_tfn(rng)
    bsb = f"{rng.randrange(10**3):03d}-{tfn[:3]}"
    text = f"BSB: {bsb} {tfn[3:6]} {tfn[6:]}"
    found = scan(text, packs=DEFAULT_PACKS).findings
    assert [(f.kind, f.start, f.end) for f in found] == [("AU_BSB", 5, 5 + len(bsb))]
