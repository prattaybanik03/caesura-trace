"""SYNTHETIC: CLI safety checks; inputs are generated from seeds."""

import io
import json
import sys
from pathlib import Path

import pytest

from caesura_trace.cli import main
from tests.trace.test_recognizers import written_forms


def _value() -> str:
    _, value = written_forms(31)["EMAIL"][0]
    return value


def _redact(tmp_path: Path, *extra: str) -> list[str]:
    return [
        "redact",
        str(tmp_path / "input.txt"),
        "--out",
        str(tmp_path / "redacted.txt"),
        "--map",
        str(tmp_path / "local-map.json"),
        "--receipt",
        str(tmp_path / "receipt.jsonl"),
        *extra,
    ]


def _rehydrate(tmp_path: Path, *extra: str) -> list[str]:
    return [
        "rehydrate",
        str(tmp_path / "redacted.txt"),
        "--out",
        str(tmp_path / "restored.txt"),
        "--map",
        str(tmp_path / "local-map.json"),
        "--receipt",
        str(tmp_path / "receipt.jsonl"),
        *extra,
    ]


def test_redact_keeps_an_existing_output_without_force(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "input.txt").write_text(f"Contact {_value()}\n", encoding="utf-8")
    existing = tmp_path / "redacted.txt"
    existing.write_bytes(b"keep me\n")
    assert main(_redact(tmp_path)) == 2
    assert "--force" in capsys.readouterr().err
    assert existing.read_bytes() == b"keep me\n"
    assert not (tmp_path / "local-map.json").exists()
    assert main(_redact(tmp_path, "--force")) == 0
    assert existing.read_bytes() != b"keep me\n"


def test_rehydrate_keeps_an_existing_output_without_force(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    text = f"Contact {_value()}\n"
    (tmp_path / "input.txt").write_text(text, encoding="utf-8")
    assert main(_redact(tmp_path)) == 0
    existing = tmp_path / "restored.txt"
    existing.write_bytes(b"keep me\n")
    capsys.readouterr()
    assert main(_rehydrate(tmp_path)) == 2
    assert "--force" in capsys.readouterr().err
    assert existing.read_bytes() == b"keep me\n"
    assert main(_rehydrate(tmp_path, "--force")) == 0
    assert existing.read_text(encoding="utf-8") == text


def test_leftover_staging_files_are_reported_by_count(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "input.txt").write_text(f"Contact {_value()}\n", encoding="utf-8")
    (tmp_path / ".caesura-left1").write_bytes(b"{}")
    (tmp_path / ".caesura-left2").write_bytes(b"{}")
    assert main(_redact(tmp_path)) == 0
    err = capsys.readouterr().err
    assert "2 leftover .caesura- files" in err
    assert "delete them" in err


@pytest.mark.parametrize("source", ["file", "stdin"])
def test_scan_refuses_input_over_the_size_limit(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    source: str,
) -> None:
    data = b"a" * (16 * 1024 * 1024 + 1)
    receipt = tmp_path / "receipt.jsonl"
    if source == "file":
        path = tmp_path / "big.txt"
        path.write_bytes(data)
        args = ["scan", str(path), "--receipt", str(receipt)]
    else:
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(data)))
        args = ["scan", "-", "--receipt", str(receipt)]
    assert main(args) == 2
    assert "scan input exceeds 16 MiB" in capsys.readouterr().err
    assert not receipt.exists()


def test_verify_prints_the_last_entry_hash(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "input.txt"
    path.write_text(f"Contact {_value()}\n", encoding="utf-8")
    receipt = tmp_path / "receipt.jsonl"
    assert main(["scan", str(path), "--receipt", str(receipt)]) == 0
    assert main(["scan", str(path), "--receipt", str(receipt)]) == 0
    capsys.readouterr()
    assert main(["verify-receipt", str(receipt)]) == 0
    last = json.loads(receipt.read_bytes().splitlines()[-1])["entry_hash"]
    assert capsys.readouterr().out == (f"intact: 2 entries\nlast entry hash: {last}\n")


def test_non_utf8_input_says_how_to_fix_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "input.txt"
    path.write_bytes(b"line one\n\xff\n")
    assert main(["scan", str(path), "--receipt", str(tmp_path / "r.jsonl")]) == 2
    err = capsys.readouterr().err
    assert "UnicodeDecodeError: scan input, line 2" in err
    assert "save the file as UTF-8" in err


def test_bench_help_describes_it_without_a_run_log(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["bench", "--help"]) == 0
    output = capsys.readouterr()
    assert "source checkout" in output.out
    assert output.err == ""
