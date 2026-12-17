"""SYNTHETIC: values come from seeded generators; test IDs name layouts only."""

import random

import pytest

from caesura_trace.core.checksums import valid_tfn
from caesura_trace.core.policy import LABEL_WINDOW, LabelIndex, label_distance
from caesura_trace.core.recognizers import recognize
from caesura_trace.core.scan import scan
from caesura_trace.packs import DEFAULT_PACKS
from tests.trace.test_checksums import make_tfn
from tests.trace.test_names import scans_in_linear_time
from tests.trace.test_recognizers import written_forms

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


@pytest.mark.parametrize(
    ("kind", "label"),
    [
        ("AU_ABN", "A.B.N."),
        ("AU_ABN", "A.B.N"),
        ("AU_ABN", "a.b.n."),
        ("AU_ACN", "A.C.N."),
        ("AU_ACN", "A.C.N"),
    ],
    ids=[
        "abn-dotted",
        "abn-dotted-no-final-dot",
        "abn-lower",
        "acn-dotted",
        "acn-no-dot",
    ],
)
def test_dotted_company_labels(kind: str, label: str) -> None:
    value = written_forms(7)[kind][0][1]  # one run of digits: it needs a label
    text = f"{label} {value}"
    assert found(text, kind)
    assert label_distance(kind, text, len(label) + 1) == 1


@pytest.mark.parametrize(
    ("kind", "key"),
    [
        ("AU_TFN", "clientTfn"),
        ("AU_TFN", "ClientTFN"),
        ("AU_TFN", "clientTaxFileNumber"),
        ("AU_TFN", "clientTfnValue"),
        ("AU_TFN", "notTFN"),
        ("AU_ABN", "customerAbn"),
        ("AU_ACN", "companyAcnNo"),
        ("AU_MEDICARE", "patientMedicareNo"),
        ("AU_BSB", "payeeBsb"),
        ("AU_NDIS", "participantNdisNumber"),
        ("AU_DVA", "veteranDvaNo"),
        ("DOB", "patientDateOfBirth"),
        ("DOB", "clientBirthDate"),
        ("DOB", "patientBirthday"),
        ("AU_ABN", "payeeAustralianBusinessNumber"),
    ],
    ids=[
        "tfn-camel",
        "tfn-pascal-acronym",
        "tfn-long-name",
        "tfn-word-after",
        "tfn-acronym-after-word",
        "abn",
        "acn",
        "medicare",
        "bsb",
        "ndis",
        "dva",
        "dob",
        "dob-birth-date",
        "dob-birthday",
        "abn-words",
    ],
)
def test_labels_inside_camel_case_keys(kind: str, key: str) -> None:
    value = written_forms(7)[kind][0][1]
    for text in (f'"{key}": "{value}"', f"{key}={value}"):
        assert found(text, kind)
    assert label_distance(kind, f"{key}: x", len(key) + 2) is not None


@pytest.mark.parametrize(
    ("kind", "word"),
    [
        ("AU_ABN", "abnormal"),
        ("AU_ABN", "Abnormal"),
        ("AU_ABN", "isAbnormal"),
        ("AU_ABN", "ABNORMAL"),
        ("AU_TFN", "nottfn"),
        ("AU_TFN", "TFNs"),
        ("AU_IHI", "nihilism"),
        ("AU_IHI", "NIHILISM"),
        ("AU_DVA", "Veterans"),
        ("AU_DVA", "canDVAnce"),
        ("DOB", "stubborn"),
        ("DOB", "Stubborn"),
        ("DOB", "newBorn"),
        ("DOB", "FirstBorn"),
        ("AU_DVA", "myGoldCard"),
        ("AU_DVA", "hasWhiteCardNo"),
        ("AU_DVA", "MyOrangeCard"),
        ("AU_DVA", "isVeteran"),
    ],
    ids=[
        "abn-lower-word",
        "abn-capital-word",
        "abn-camel-word",
        "abn-upper-word",
        "tfn-lower-word",
        "tfn-plural",
        "ihi-lower-word",
        "ihi-upper-word",
        "dva-plural",
        "dva-mixed-case-word",
        "dob-lower-word",
        "dob-capital-word",
        "dob-camel-word",
        "dob-pascal-word",
        "dva-camel-card",
        "dva-camel-card-number",
        "dva-pascal-card",
        "dva-camel-word",
    ],
)
def test_ordinary_words_are_not_labels(kind: str, word: str) -> None:
    assert label_distance(kind, f"{word}: x", len(word) + 2) is None
    label, value = written_forms(7)[kind][0]
    if label:  # the value needs a label, so the word decides
        assert not found(f"{word}: {value}", kind)


@pytest.mark.parametrize(
    ("kind", "label"),
    [
        ("DOB", "born"),
        ("DOB", "Born"),
        ("DOB", "date_born"),
        ("AU_DVA", "gold_card_no"),
        ("AU_DVA", "White card number"),
        ("AU_DVA", "orange-card"),
        ("AU_DVA", "Veteran"),
        ("AU_DVA", "is_veteran"),
    ],
    ids=[
        "dob-word",
        "dob-capital-word",
        "dob-snake-key",
        "dva-snake-key",
        "dva-spaced",
        "dva-kebab-key",
        "dva-word",
        "dva-snake-word",
    ],
)
def test_broad_labels_still_count_as_words_and_snake_case_keys(
    kind: str, label: str
) -> None:
    value = written_forms(7)[kind][0][1]
    assert found(f"{label}: {value}", kind)


@pytest.mark.parametrize(
    ("layout", "is_found"),
    [
        ("{v} (TFN)", True),
        ("{v}(TFN)", True),
        ("{v} (Tax File Number).", True),
        ("{v}  ( tfn )", True),
        ('{{"x": "{v} (TFN)"}}', True),
        ("{v} TFN", False),
        ("{v} is my TFN", False),
        ("{v} (my TFN)", False),
        ("{v} (TFN of the client)", False),
        ("{v} (TFNs)", False),
        ("{v}\n(TFN)", False),
        ("{v}, (TFN)", False),
    ],
    ids=[
        "space-then-parens",
        "parens-touching",
        "long-name",
        "spaces-inside",
        "inside-json-string",
        "bare-label-after",
        "label-later-in-sentence",
        "word-before-label",
        "words-after-label",
        "label-suffix",
        "next-line",
        "comma-between",
    ],
)
def test_label_in_parentheses_after_the_value(layout: str, is_found: bool) -> None:
    value = tfn()
    text = layout.format(v=value)
    start = text.index(value)
    distance = LabelIndex(text).distance("AU_TFN", start, start + len(value))
    assert (distance is not None) is is_found
    assert found(text) is is_found


def test_label_after_the_value_decides_the_kind() -> None:
    # A grouped NDIS number whose digits also pass the TFN check, named by
    # the label after it, is reported as an NDIS number.
    rng = random.Random(13)
    value = next(
        number
        for number in (f"43{rng.randrange(10**7):07d}" for _ in range(10_000))
        if valid_tfn(number)
    )
    grouped = f"{value[:3]} {value[3:6]} {value[6:]}"
    result = scan(f"{grouped} (NDIS)", packs=DEFAULT_PACKS)
    assert [f.kind for f in result.findings] == ["AU_NDIS"]


def test_a_large_cell_under_a_labelled_header_is_read_in_linear_time() -> None:
    """Each number in the cell is checked for blanks before it without a copy."""
    rng = random.Random(41)
    numbers = " ".join(f"{rng.randrange(10**8, 10**9)}" for _ in range(100_000))
    scans_in_linear_time(f"id,TFN,z\nr1,{numbers},z\n")
