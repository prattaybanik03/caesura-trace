"""SYNTHETIC benchmark contract, exercised through the standalone command."""

import ast
import re
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import datetime
from hashlib import sha256
from pathlib import Path

from bench.generate import Case, Header, valid

from caesura_trace.core.checksums import valid_medicare

ROOT = Path(__file__).resolve().parents[2]
ORIGINAL = 232  # the first cases; later layouts are appended after them
SCRIPT = ROOT / "bench" / "generate.py"


def test_imports() -> None:
    allowed = {"argparse", "collections", "pathlib", "pydantic", "random", "typing"}
    for node in ast.walk(ast.parse(SCRIPT.read_bytes())):
        if isinstance(node, ast.Import):
            assert all(a.name in allowed for a in node.names)
        if isinstance(node, ast.ImportFrom):
            assert not node.level
            assert node.module in allowed | {"collections.abc"}


def generate(folder: Path, seed: int) -> bytes:
    out = folder / "data" / "cases.jsonl"
    args = [sys.executable, str(SCRIPT), "--seed", str(seed), "--out", str(out)]
    run = subprocess.run(args, capture_output=True, timeout=15)
    if run.returncode or run.stdout or run.stderr:
        raise AssertionError("generator failed or emitted diagnostics")
    return out.read_bytes()


def test_repeatable(tmp_path: Path) -> None:
    first = generate(tmp_path, 1)
    if sha256(first).digest() != sha256(generate(tmp_path, 1)).digest():
        raise AssertionError("unstable dataset")
    if first.splitlines()[1:] == generate(tmp_path, 2).splitlines()[1:]:
        raise AssertionError("seed did not affect cases")


def form(kind: str, value: str) -> str:
    value = value.replace("\u00a0", " ")  # a no-break space groups like a space
    digits = re.sub(r"\D", "", value)
    shape = re.sub(r"\d", "#", value)
    if kind == "EMAIL":
        assert bool(re.fullmatch(r"[a-z0-9.]+@example\.(com|org|net)", value))
        return "email"
    if kind == "NAME":  # its shape: A for a run of capitals, a for lower case
        word = r"[^\W\d_]+"
        assert bool(re.fullmatch(rf"{word}(?:(?:, | |-|'){word})*", value))
        shape = "".join(
            "A" if c.isupper() else "a" if c.isalpha() else c for c in value
        )
        return re.sub(r"(.)\1+", r"\1", shape)
    if kind == "DOB":
        plain = re.sub(r"(?<=\d)(?:st|nd|rd|th)\b|(?<=[a-z])\.", "", value)
        dates = ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d %b %Y", "%d %B %Y")
        for fmt in (*dates, "%d.%m.%Y", "%B %d, %Y"):
            try:
                datetime.strptime(plain, fmt)
            except ValueError:
                continue
            return fmt
        raise AssertionError("invalid date")
    if kind == "AU_PHONE":
        pattern = (
            r"(?:0|\+61 ?(?:\(0\))?)4\d{2} ?\d{3} ?\d{3}|04 \d{4} \d{4}|"
            r"(?:\(0\d\)|0\d|\+61 ?\d) ?\d{4} ?\d{4}"
        )
        assert bool(re.fullmatch(pattern, value))
        national = "0" + digits[2:] if value.startswith("+61") else digits
        national = "0" + national[2:] if "(0)" in value else national
        assert bool(re.fullmatch(r"049157015[6-9]|0[2378]5550\d{4}", national))
        return ("mobile" if national[1] == "4" else "land") + shape
    if kind == "AU_DVA":
        pattern = r"[NVQSWT](?:[ A-Z]\d{6}|[A-Z]{2}\d{5}|[A-Z]{3}\d{4})[A-Z]?"
        assert bool(re.fullmatch(pattern, value))
        return re.sub("[A-Z]", "X", shape)
    if kind == "AU_PASSPORT":
        assert bool(re.fullmatch(r"[A-Z]{1,2}\d{7}", value))
        return re.sub("[A-Z]", "X", shape)
    if kind == "AU_DRIVER_LICENCE":
        pattern = r"[A-Z]{0,2}[1-9]\d{3,9}[A-Z]?|[1-9]\d{1,2}([ -])\d{2,3}\1\d{3,4}"
        assert bool(re.fullmatch(pattern, value))
        assert 6 <= len(re.sub("[ -]", "", value)) <= 10
        assert len(digits) >= 4
        assert not any(valid(k, digits) for k in ("AU_TFN", "AU_ACN", "AU_MEDICARE"))
        return re.sub("[A-Z]", "X", shape)
    formats = {
        "AU_BSB": r"\d{3}[- ]?\d{3}",
        "AU_TFN": r"\d{3}([- ]?)\d{3}\1\d{3}",
        "AU_ACN": r"\d{3}([- ]?)\d{3}\1\d{3}",
        "AU_ABN": r"\d{2}([- ]?)\d{3}\1\d{3}\1\d{3}",
        "AU_NDIS": r"\d{3}( ?)\d{3}\1\d{3}",
        "AU_IHI": r"\d{4}( ?)\d{4}\1\d{4}\1\d{4}",
        "AU_MEDICARE": r"\d{4}( ?)\d{5}\1\d(?:[ /-]\d)?|\d{11}",
    }
    assert bool(re.fullmatch(formats[kind], value))
    assert valid(kind, digits)
    return shape


def test_medicare_cards_have_an_issue_number_from_1_to_9(tmp_path: Path) -> None:
    # The scanner refuses issue number 0, so a planted card holding it would be
    # scored as a miss. The negative cases' damaged cards are not entities.
    cards = 0
    for line in generate(tmp_path, 1).splitlines()[1:]:
        case = Case.model_validate_json(line)
        for e in case.entities:
            if e.kind == "AU_MEDICARE":
                digits = re.sub(r"\D", "", case.text[e.start : e.end])
                cards += 1
                if not valid_medicare(digits[:10]):
                    raise AssertionError(f"{case.id}: a card the scanner refuses")
    assert cards >= 50


def test_cases(tmp_path: Path) -> None:
    try:
        check_cases(generate(tmp_path, 1).splitlines())
    except (AssertionError, ValueError, KeyError) as exc:
        # Pytest renders helper arguments and expression values on failure.
        raise AssertionError(f"invalid dataset ({type(exc).__name__})") from None


def check_cases(lines: list[bytes]) -> None:
    header = Header.model_validate_json(lines[0])
    assert header.model_fields_set == set(Header.model_fields)
    assert header.seed == 1
    assert "SYNTHETIC" in header.note
    assert header.schema_id == "caesura-bench-case/2"
    assert header.generator == "bench/generate.py"
    counts: Counter[str] = Counter()
    forms: dict[str, Counter[str]] = defaultdict(Counter)
    traps: Counter[str] = Counter()
    later: dict[str, Counter[str]] = defaultdict(Counter)
    for i, line in enumerate(lines[1:], 1):
        case = Case.model_validate_json(line)
        assert rb"\t" not in line  # tabs are written \u0009
        assert case.id == f"case-{i:04d}"
        counts[case.category] += 1
        assert bool(case.entities) == (case.category != "negative")
        assert case.text.count("@") == sum(e.kind == "EMAIL" for e in case.entities)
        if i > ORIGINAL:  # the layouts added later: their own checks below
            for e in case.entities:
                later[case.category][form(e.kind, case.text[e.start : e.end])] += 1
            continue
        assert case.text.count("Phone: ") == sum(
            e.kind == "AU_PHONE" for e in case.entities
        )
        if not case.entities:
            label, number = case.text.split(": ")
            assert bool(re.fullmatch(r"\d{9,11}", number))
            traps[label] += 1
            if label in ("TFN", "Medicare"):
                assert not valid("AU_" + label.upper(), number)
            elif valid("AU_TFN", number):
                traps["valid"] += 1
        end = 0
        for e in case.entities:
            assert end <= e.start < e.end <= len(case.text)
            end = e.end
            forms[e.kind][form(e.kind, case.text[e.start : end])] += 1
    layouts = {"table", "form", "json", "prose", "noisy", "names", "documents"}
    assert counts.keys() == {"clinical", "tax", "legal", "retail", "negative"} | layouts
    assert counts["negative"] == 40 + 30 + 12 + 12
    assert all(counts[name] == 24 for name in layouts)
    assert counts.total() - sum(counts[name] for name in layouts) - 94 == 192
    assert later.keys() == layouts
    assert all(len(found) >= 4 for found in later.values())
    labels = {"Order ID", "SKU", "Invoice", "Tracking"}
    assert traps.keys() == labels | {"TFN", "Medicare", "valid"}
    expected = dict(
        TFN=3, ABN=2, ACN=2, MEDICARE=7, IHI=2, DVA=8, BSB=3, NDIS=2, PHONE=10
    )
    assert {k: len(v) for k, v in forms.items()} == {
        **{"AU_" + k: n for k, n in expected.items()},
        "EMAIL": 1,
        "DOB": 5,
    }
    assert all(c.total() >= 10 and min(c.values()) >= 2 for c in forms.values())


def test_committed_dataset_is_the_generator_output_for_its_seed(
    tmp_path: Path,
) -> None:
    committed = (ROOT / "bench" / "data" / "cases.jsonl").read_bytes()
    seed = Header.model_validate_json(committed.splitlines()[0]).seed
    if generate(tmp_path, seed) != committed:
        raise AssertionError("bench/data differs from the generator's output")
