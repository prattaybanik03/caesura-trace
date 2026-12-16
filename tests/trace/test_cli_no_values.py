"""SYNTHETIC: exercise CLI failure paths with generated values."""

import io
import json
import sys
from pathlib import Path

import pytest

from caesura_trace import cli
from caesura_trace.adapters.audit_jsonl import JsonlAuditSink
from tests.trace.test_receipt import synthetic_run_id
from tests.trace.test_recognizers import written_forms


def test_scan_outputs_and_errors_hold_no_source(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, value = written_forms(31)["EMAIL"][0]
    canary = "source-" + synthetic_run_id(31)
    path = tmp_path / f"{canary}.txt"
    receipt = tmp_path / f"{canary}.jsonl"
    path.write_bytes(f"{canary}\r\n{value}".encode())
    args = ["scan", str(path), "--receipt", str(receipt), "--format", "json"]
    assert cli.main(args) == 0
    raw = receipt.read_bytes()
    assert value.encode() not in raw
    assert canary.encode() not in raw
    assert cli.main(["scan", str(path), "--format", value]) == 2
    path.write_bytes(path.read_bytes() + b"\xff")
    assert cli.main(args) == 2

    def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError(f"{canary} {value}")

    with monkeypatch.context() as patch:
        patch.setattr(cli, "scan", fail)
        path.write_bytes(value.encode())
        assert cli.main(args) == 2
        patch.setattr(cli, "verify_receipt_file", fail)
        assert cli.main(["verify-receipt", str(receipt)]) == 2

    def reject_receipt(*args: object, **kwargs: object) -> None:
        cli.VerifyArgs.model_validate({"path": str(path), canary: value})

    with monkeypatch.context() as patch:
        patch.setattr(JsonlAuditSink, "last", reject_receipt)
        assert cli.main(args) == 2
    broken = raw + raw.replace(b'"sig":null', f'"sig":"{canary}" '.encode())
    receipt.write_bytes(broken)
    assert cli.main(args) == 2
    assert receipt.read_bytes() == broken
    assert cli.main(["verify-receipt", str(receipt)]) == 1
    output = capsys.readouterr()
    assert output.err.count("RuntimeError") == 2
    assert "VerifyArgs: <key>: extra_forbidden" in output.err
    assert "receipt preparation failed; line 2: canonical JSON" in output.err
    logs = [
        json.loads(line) for line in output.err.splitlines() if line.startswith("{")
    ]
    assert [item["command"] for item in logs] == [
        "scan",
        "scan",
        "scan",
        "verify-receipt",
        "scan",
        "scan",
        "verify-receipt",
    ]
    for stream in (output.out, output.err):
        assert all(term not in stream for term in (value, canary, "Traceback"))


def test_folder_scan_outputs_hold_no_values(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    forms = written_forms(31)
    _, email = forms["EMAIL"][0]
    _, tfn = forms["AU_TFN"][1]
    canary = "source-" + synthetic_run_id(31)
    root = tmp_path / "root"
    (root / email).mkdir(parents=True)
    (root / email / "note.txt").write_text(f"{canary}\n{tfn}", encoding="utf-8")
    (root / f"{tfn}.dat").write_bytes(f"{canary}\0".encode())
    (root / "plain.txt").write_text(f"{canary} {email}", encoding="utf-8")
    receipt = tmp_path / "receipt.jsonl"
    for output in ("text", "json"):
        args = ["scan", str(root), "--format", output, "--receipt", str(receipt)]
        assert cli.main(args) == 0
    captured = capsys.readouterr()
    saved = receipt.read_text(encoding="utf-8")
    assert len(saved.splitlines()) == 2
    assert "file 1 (its name holds an AU_TFN)" in captured.out
    assert "file 3 (its name holds an EMAIL)" in captured.out
    for stream in (captured.out, captured.err, saved):
        assert all(term not in stream for term in (email, tfn, canary, "Traceback"))


def test_failed_stderr_does_not_escape_main(monkeypatch: pytest.MonkeyPatch) -> None:
    class BrokenStream(io.StringIO):
        def write(self, text: str) -> int:
            raise OSError("synthetic unavailable stderr")

    monkeypatch.setattr(sys, "stderr", BrokenStream())
    assert cli.main(["scan", "--format", "invalid"]) == 2


def test_demo_keeps_values_in_sample_only(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    canary = "private-" + synthetic_run_id(41)
    sample = tmp_path / f"{canary}.txt"
    receipt = tmp_path / f"{canary}.jsonl"
    args = ["demo", "--receipt", str(receipt)]
    assert cli.main([*args, "--out", str(sample), "--format", "json"]) == 0
    values = [line.split(": ")[1] for line in sample.read_text().splitlines()[1:]]
    assert len(values) == 6
    assert cli.main(args) == 0
    before = receipt.read_bytes()
    assert cli.main([*args, "--out", str(sample)]) == 2
    assert cli.main([*args, "--seed", canary]) == 2

    def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError(f"{canary} {values[-1]}")

    monkeypatch.setattr(cli, "scan", fail)
    assert cli.main(args) == 2
    assert receipt.read_bytes() == before
    output = capsys.readouterr()
    assert "RuntimeError" in output.err
    assert "receipt: file selected by --receipt" in output.err
    logs = [json.loads(s) for s in output.err.splitlines() if s.startswith("{")]
    assert [log["command"] for log in logs] == ["demo"] * 4
    for stream in (output.out, output.err, before.decode()):
        assert all(term not in stream for term in (*values, canary, "Traceback"))


def test_transform_diagnostics_and_receipt_exclude_values(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, value = written_forms(31)["EMAIL"][0]
    canary = "private-" + synthetic_run_id(41)
    source = tmp_path / "source.txt"
    output = tmp_path / "output.txt"
    restored = tmp_path / "restored.txt"
    token_map = tmp_path / "map.json"
    receipt = tmp_path / "receipt.jsonl"
    source.write_text(f"{canary}\n{value}", encoding="utf-8")
    redact = ["redact", str(source), "--out", str(output)]
    rehydrate = ["rehydrate", str(output), "--out", str(restored)]
    common = ["--map", str(token_map), "--receipt", str(receipt)]
    assert cli.main(redact + common) == 0
    assert cli.main(rehydrate + common) == 0
    saved = receipt.read_text()
    valid_map = token_map.read_bytes()
    token_map.write_text(
        json.dumps(
            {
                "format": "caesura-trace-map/2",
                "tag": "K7QW2M",
                "tokens": {canary: value},
            }
        )
    )
    assert cli.main(rehydrate + common) == 2
    source.write_text(f"{canary}\n[EMAIL_1_K7QW2M]\n{value}", encoding="utf-8")
    assert cli.main([*redact, *common, "--force"]) == 2

    def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError(f"{value} {canary}")

    monkeypatch.setattr(cli, "redact", fail)
    assert cli.main([*redact, *common, "--force"]) == 2
    token_map.write_bytes(valid_map)
    monkeypatch.setattr(cli, "rehydrate", fail)
    assert cli.main(rehydrate + common) == 2
    assert receipt.read_text() == saved
    capture = capsys.readouterr()
    assert "Token collision on line 2" in capture.err
    assert "RuntimeError" in capture.err
    for stream in (capture.out, capture.err, saved):
        assert all(term not in stream for term in (value, canary, "Traceback"))


def test_bench_failure_reports_type_only(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    canary = "private-" + synthetic_run_id(41)

    def fail() -> None:
        raise RuntimeError(canary)

    monkeypatch.setattr("caesura_trace.benchmark.cli._provenance", fail)
    assert cli.main(["bench", "--data", canary, "--out", canary]) == 2
    result = capsys.readouterr()
    assert "RuntimeError: benchmark data or output" in result.err
    assert canary not in result.err
    assert "Traceback" not in result.err
    assert not result.out
