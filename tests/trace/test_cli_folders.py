"""SYNTHETIC: the scan command over folders of generated values."""

from __future__ import annotations

import json
import tracemalloc
from collections.abc import Callable
from functools import partial
from pathlib import Path
from random import Random

import pytest

from caesura_trace.adapters import folders
from caesura_trace.cli import NAMES_NOTE, main
from caesura_trace.core.packs import policy_version
from caesura_trace.packs import DEFAULT_PACKS
from tests.trace import synthetic_names
from tests.trace.test_folders import numbered
from tests.trace.test_recognizers import written_forms

FORMS = written_forms(37)
EMAIL = FORMS["EMAIL"][0][1]
TFN = FORMS["AU_TFN"][2][1]


def sample_folder(root: Path) -> Path:
    for relative, data in (
        ("notes/b.txt", f"first\n  {EMAIL}\n"),
        ("notes/a.md", f"TFN: {TFN} and {EMAIL}"),
        ("clean.txt", "nothing to see"),
        (f"{TFN}.txt", EMAIL),
        (".git/config", EMAIL),
        ("image.bin", "\0"),
    ):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data.encode())
    return root


def test_folder_text_output_summary_and_receipt(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = sample_folder(tmp_path / "root")
    receipt = tmp_path / "receipt.jsonl"
    assert main(["scan", str(root), "--receipt", str(receipt)]) == 0
    output = capsys.readouterr()
    assert output.out.splitlines() == [
        "file 2 (its name holds an AU_TFN):1:1 EMAIL",
        "notes/a.md:1:6 AU_TFN",
        "notes/a.md:1:22 EMAIL",
        "notes/b.txt:2:3 EMAIL",
    ]
    assert (
        "4 files scanned, 3 with findings, 2 skipped "
        "(version control folders: 1, not UTF-8 text: 1)"
    ) in output.err
    (line,) = receipt.read_text(encoding="utf-8").splitlines()
    entry = json.loads(line)
    assert entry["command"] == "scan"
    assert entry["counts"] == {"AU_TFN": 1, "EMAIL": 3}
    log = json.loads(output.err.splitlines()[-1])
    assert log["counts"] == {"AU_TFN": 1, "EMAIL": 3}
    for text in (line, output.err.splitlines()[-1]):
        assert all(name not in text for name in ("notes", "clean", "root", ".txt"))
    for text in (output.out, output.err, line):
        assert TFN not in text
        assert EMAIL not in text


def test_a_bare_number_in_a_name_is_masked_in_every_output(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tfn = numbered("AU_TFN", 61)
    root = tmp_path / "root"
    root.mkdir()
    (root / f"{tfn}.txt").write_text(EMAIL, encoding="utf-8")
    (root / f"{tfn}.bin").write_bytes(b"\0")
    receipt = tmp_path / "receipt.jsonl"
    args = ["scan", str(root), "--receipt", str(receipt)]
    assert main([*args, "--format", "json"]) == 0
    as_json = capsys.readouterr()
    result = json.loads(as_json.out)
    assert [item["path"] for item in result["skipped"]] == [
        "file 1 (its name may hold an AU_TFN)"
    ]
    assert [item["path"] for item in result["files"]] == [
        "file 2 (its name may hold an AU_TFN)"
    ]
    assert main(args) == 0
    as_text = capsys.readouterr()
    assert as_text.out.splitlines() == [
        "file 2 (its name may hold an AU_TFN):1:1 EMAIL"
    ]
    saved = receipt.read_text(encoding="utf-8")
    for stream in (as_json.out, as_json.err, as_text.out, as_text.err, saved):
        assert tfn not in stream


def test_folder_json_shape(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = sample_folder(tmp_path)
    assert main(["scan", str(root), "--format", "json", "--no-receipt"]) == 0
    output = capsys.readouterr()
    result = json.loads(output.out)
    assert set(result) == {"files", "skipped", "counts", "policy_version"}
    assert result["policy_version"] == policy_version(DEFAULT_PACKS)
    assert result["counts"] == {"AU_TFN": 1, "EMAIL": 3}
    assert [item["path"] for item in result["files"]] == [
        "file 2 (its name holds an AU_TFN)",
        "clean.txt",
        "notes/a.md",
        "notes/b.txt",
    ]
    assert result["skipped"] == [
        {"path": ".git", "reason": "version_control"},
        {"path": "image.bin", "reason": "not_text"},
    ]
    for item in result["files"]:
        assert set(item) == {"path", "findings", "counts"}
    (finding,) = result["files"][3]["findings"]
    assert finding == {
        "kind": "EMAIL",
        "start": 8,
        "end": 8 + len(EMAIL),
        "basis": finding["basis"],
        "recognizer": finding["recognizer"],
        "line": 2,
        "column": 3,
    }
    assert result["files"][2]["counts"] == {"AU_TFN": 1, "EMAIL": 1}
    assert TFN not in output.out
    assert EMAIL not in output.out


def test_the_folder_order_is_the_same_every_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = sample_folder(tmp_path)
    runs = []
    for _ in range(2):
        assert main(["scan", str(root), "--format", "json", "--no-receipt"]) == 0
        runs.append(capsys.readouterr().out)
    assert runs[0] == runs[1]


def test_too_many_files_stops_before_reading_or_recording(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    root = sample_folder(tmp_path / "root")
    receipt = tmp_path / "receipt.jsonl"
    monkeypatch.setattr(folders, "MAX_FOLDER_FILES", 3)
    assert main(["scan", str(root), "--receipt", str(receipt)]) == 2
    output = capsys.readouterr()
    assert "folder holds more than 3 files; scan a smaller folder" in output.err
    assert not output.out
    assert not receipt.exists()


@pytest.mark.parametrize("command", ["redact", "rehydrate"])
def test_transforms_refuse_a_folder(
    command: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = sample_folder(tmp_path / "root")
    out, mapping, receipt = (tmp_path / name for name in ("out", "map", "r.jsonl"))
    args = [command, str(root), "--out", str(out), "--map", str(mapping)]
    assert main([*args, "--receipt", str(receipt)]) == 2
    assert (
        f"{command} takes one file, not a folder; nothing was written"
        in capsys.readouterr().err
    )
    assert not any(path.exists() for path in (out, mapping, receipt))


@pytest.mark.parametrize("fmt", ["text", "json"])
def test_folder_scan_says_names_are_found_only_where_labelled(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], fmt: str
) -> None:
    root = sample_folder(tmp_path / "root")
    name = synthetic_names.full(Random(29))
    (root / "notes" / "c.txt").write_text(f"Name: {name}\n", encoding="utf-8")
    assert main(["scan", str(root), "--format", fmt, "--no-receipt"]) == 0
    output = capsys.readouterr()
    assert NAMES_NOTE in output.err
    assert NAMES_NOTE not in output.out
    json.loads(output.err.splitlines()[-1])


def test_folder_scan_without_names_adds_no_names_note(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = sample_folder(tmp_path / "root")
    assert main(["scan", str(root), "--no-receipt"]) == 0
    assert NAMES_NOTE not in capsys.readouterr().err


def dense_text(seed: int, size: int) -> str:
    """Lines of labelled values, about size characters of them."""
    lines: list[str] = []
    total = 0
    while total < size:
        forms = written_forms(seed + len(lines) // 40)
        kind = ("AU_TFN", "EMAIL", "AU_PHONE", "AU_ABN")[len(lines) % 4]
        label, value = forms[kind][0]
        lines.append(f"{label}{value}\n")
        total += len(lines[-1])
    return "".join(lines)


def peak_memory(run: Callable[[], object]) -> int:
    tracemalloc.start()
    try:
        run()
        return tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


def peaks_by_file_count(
    tmp_path: Path, scan: Callable[[Path], object]
) -> tuple[int, int]:
    """Peak memory scanning a folder of one dense file, then of four."""
    text = dense_text(43, 60_000)
    peaks = []
    for count in (1, 4):
        root = tmp_path / f"files{count}"
        for index in range(count):
            write_text(root / f"part{index}.txt", text)
        peaks.append(peak_memory(partial(scan, root)))
    return peaks[0], peaks[1]


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.mark.parametrize("output", ["text", "json"])
def test_folder_scan_memory_does_not_grow_with_the_number_of_files(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], output: str
) -> None:
    def scan(root: Path) -> None:
        assert main(["scan", str(root), "--format", output, "--no-receipt"]) == 0
        capsys.readouterr()

    one, four = peaks_by_file_count(tmp_path, scan)
    assert four < 1.5 * one


def test_folder_json_streams_the_document_scan_folder_reports(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = sample_folder(tmp_path / "root")
    assert main(["scan", str(root), "--format", "json", "--no-receipt"]) == 0
    report = folders.scan_folder(root).model_dump(mode="json")
    expected = json.dumps({**report, "policy_version": policy_version(DEFAULT_PACKS)})
    assert capsys.readouterr().out == expected + "\n"
    empty = tmp_path / "empty"
    empty.mkdir()
    assert main(["scan", str(empty), "--format", "json", "--no-receipt"]) == 0
    report = folders.scan_folder(empty).model_dump(mode="json")
    expected = json.dumps({**report, "policy_version": policy_version(DEFAULT_PACKS)})
    assert capsys.readouterr().out == expected + "\n"
