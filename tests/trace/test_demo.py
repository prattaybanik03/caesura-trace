"""SYNTHETIC: check the seeded sample through the offline command line."""

import json
import socket
from pathlib import Path

import pytest

from caesura_trace.cli import main
from caesura_trace.core import checksums
from tests.trace.test_cli import forbid_io

VALIDATORS = {
    "AU_TFN": checksums.valid_tfn,
    "AU_ABN": checksums.valid_abn,
    "AU_ACN": checksums.valid_acn,
    "AU_MEDICARE": checksums.valid_medicare,
    "AU_IHI": checksums.valid_ihi,
}


def test_demo_offline(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(socket, "socket", forbid_io)
    monkeypatch.setattr(socket, "create_connection", forbid_io)
    args = ["demo", "--format", "json"]
    assert main(args) == 0
    first = capsys.readouterr()
    receipt = Path("caesura_audit.jsonl")
    assert list(tmp_path.iterdir()) == [tmp_path / receipt]
    assert "receipt: caesura_audit.jsonl (current directory)" in first.err
    entry = json.loads(receipt.read_bytes())
    result = json.loads(first.out)
    log = json.loads(first.err.splitlines()[-1])
    assert entry["command"] == log["command"] == "demo"
    assert entry["run_id"] == log["run_id"]
    expected = dict.fromkeys([*VALIDATORS, "EMAIL"], 1)
    assert entry["counts"] == result["counts"] == log["counts"] == expected

    args += ["--no-receipt", "--out"]
    assert main([*args, "sample.txt", "--seed", "1"]) == 0
    second = capsys.readouterr()
    assert second.out == first.out
    assert "receipt: none (--no-receipt)" in second.err
    sample = Path("sample.txt").read_bytes()
    assert sample.startswith(b"SYNTHETIC\n")
    assert main([*args, "repeat.txt", "--seed", "1"]) == 0
    assert capsys.readouterr().out == first.out
    assert Path("repeat.txt").read_bytes() == sample
    assert main([*args, "other.txt", "--seed", "2"]) == 0
    assert Path("other.txt").read_bytes() != sample
    assert main(["verify-receipt", str(receipt)]) == 0
    assert "intact: 1 entries\nlast entry hash: " in capsys.readouterr().out


@pytest.mark.parametrize("seed", [0, 1, 17, 91])
def test_demo_matches_scan_and_validates_each_span(
    seed: int, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "sample.txt"
    args = ["demo", "--seed", str(seed), "--no-receipt"]
    scan = ["scan", str(path), "--no-receipt"]
    assert main([*args, "--out", str(path)]) == 0
    plain = capsys.readouterr().out
    assert main(scan) == 0
    assert plain == capsys.readouterr().out
    assert main([*args, "--format", "json"]) == 0
    output = capsys.readouterr().out
    assert main([*scan, "--format", "json"]) == 0
    assert output == capsys.readouterr().out
    text = path.read_bytes().decode("utf-8")
    findings = json.loads(output)["findings"]
    assert [item["kind"] for item in findings] == [*VALIDATORS, "EMAIL"]
    for item in findings:
        value = text[item["start"] : item["end"]]
        if item["kind"] == "EMAIL":
            assert value.endswith("@example.com")
        else:
            assert VALIDATORS[item["kind"]](value)


def test_demo_keeps_output_and_receipt_separate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    path = Path("existing.txt")
    path.write_bytes(b"SYNTHETIC\n")
    assert main(["demo", "--out", str(path)]) == 2
    assert "FileExistsError: demo output" in capsys.readouterr().err
    assert path.read_bytes() == b"SYNTHETIC\n"
    assert main(["demo", "--out", "./caesura_audit.jsonl"]) == 2
    assert main(["demo", "--out", "same", "--receipt", "same"]) == 2
    assert capsys.readouterr().err.count("must be different files") == 2
    assert list(tmp_path.iterdir()) == [tmp_path / path]


def test_demo_preserves_bad_receipt(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    receipt = tmp_path / "audit.jsonl"
    receipt.write_bytes(b"invalid\n")
    sample = tmp_path / "sample.txt"
    args = ["demo", "--out", str(sample), "--receipt", str(receipt)]
    assert main(args) == 2
    failed = capsys.readouterr()
    assert not failed.out
    assert "receipt preparation failed; line 1" in failed.err
    assert receipt.read_bytes() == b"invalid\n"
    saved = sample.read_bytes()
    assert saved.startswith(b"SYNTHETIC\n")
    assert main(args) == 2
    assert "FileExistsError" in capsys.readouterr().err
    fresh = tmp_path / "fresh.jsonl"
    assert main(["demo", "--receipt", str(fresh)]) == 0
    assert main(["verify-receipt", str(fresh)]) == 0
    assert sample.read_bytes() == saved
    assert receipt.read_bytes() == b"invalid\n"


@pytest.mark.parametrize("operation", ["resolve", "samefile"])
def test_demo_identity_failure(
    operation: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    sample = tmp_path / "sample.txt"
    receipt = tmp_path / "audit.jsonl"

    def denied(*args: object) -> None:
        raise PermissionError("synthetic identity failure")

    with monkeypatch.context() as patch:
        patch.setattr(Path, operation, denied)
        assert main(["demo", "--out", str(sample), "--receipt", str(receipt)]) == 2
    assert "PermissionError: demo output or receipt file" in capsys.readouterr().err
    assert not receipt.exists()
    assert not sample.exists() or sample.stat().st_size == 0
