"""SYNTHETIC: command line verification through the module entry point."""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Literal

import pytest

from caesura_trace.core import models
from caesura_trace.core.packs import policy_version
from caesura_trace.core.receipt import entry_line, next_entry
from caesura_trace.packs import DEFAULT_PACKS
from tests.trace.test_packs import ZZ
from tests.trace.test_receipt import START, synthetic_run_id
from tests.trace.test_recognizers import written_forms

CLI_TIMEOUT = 15


def invoke(folder: Path, *args: str) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-I", "-m", "caesura_trace", *args]
    return subprocess.run(
        command, cwd=folder, capture_output=True, text=True, timeout=CLI_TIMEOUT
    )


def test_scan_chain_and_tamper_detection(tmp_path: Path) -> None:
    _, value = written_forms(31)["EMAIL"][0]
    (tmp_path / "input.txt").write_bytes(value.encode())
    for _ in range(3):
        assert invoke(tmp_path, "scan", "input.txt").returncode == 0
    path = tmp_path / "caesura_audit.jsonl"
    verify = ("verify-receipt", path.name)
    result = invoke(tmp_path, *verify)
    assert result.returncode == 0
    assert result.stdout.startswith("intact: 3 entries\nlast entry hash: ")
    original = path.read_bytes()
    assert invoke(tmp_path, "scan", path.name).returncode == 2
    assert path.read_bytes() == original
    offset = 0
    for number, line in enumerate(original.splitlines(keepends=True), 1):
        positions = {
            0: "canonical JSON",
            line.index(b'"prev_hash":"') + 24: "entry_hash",
            len(line) - 1: "newline" if number == 3 else "canonical JSON",
            line.index(b'"sig":null') + 6: "canonical JSON",
        }
        for position, field in positions.items():
            point = offset + position
            path.write_bytes(
                original[:point] + bytes([original[point] ^ 1]) + original[point + 1 :]
            )
            failed = invoke(tmp_path, *verify)
            assert failed.returncode == 1
            assert f"line {number}: {field}" in failed.stderr.splitlines()[0]
        offset += len(line)


def test_verify_receipt_from_another_pack(tmp_path: Path) -> None:
    private_name = f"ZZ_{synthetic_run_id(31).upper()}"
    entry = next_entry(
        None,
        run_id=synthetic_run_id(31),
        now=START,
        policy_version=policy_version((*DEFAULT_PACKS, ZZ)),
        command="scan",
        counts={ZZ.kinds[0]: 1, private_name: 1},
    )
    path = tmp_path / "receipt.jsonl"
    path.write_bytes(entry_line(entry))
    result = invoke(tmp_path, "verify-receipt", path.name)
    assert result.returncode == 0
    intact, last, unknown = result.stdout.splitlines()
    assert (intact, unknown) == ("intact: 1 entries", "unknown to this build: 2")
    assert last.startswith("last entry hash: ")
    assert ZZ.kinds[0] not in result.stderr
    assert private_name not in result.stderr


def test_verify_receipt_says_how_many_unknown_names_were_not_listed(
    tmp_path: Path,
) -> None:
    limit = models.MAX_UNKNOWN_NAMES
    entry = next_entry(
        None,
        run_id=synthetic_run_id(32),
        now=START,
        policy_version=policy_version(DEFAULT_PACKS),
        command="scan",
        counts={f"ZZ_K{number}": 1 for number in range(limit + 3)},
    )
    path = tmp_path / "receipt.jsonl"
    path.write_bytes(entry_line(entry))
    result = invoke(tmp_path, "verify-receipt", path.name)
    assert result.returncode == 0
    assert result.stdout.splitlines()[-1] == (
        f"unknown to this build: {limit}, and 3 more seen after the list was "
        "full (repeats included)"
    )


def invoke_closed_pipe(
    folder: Path, *args: str, closed: Literal["stdout", "stderr", "both"]
) -> tuple[int, str]:
    # Close the reader before launch so even a fast child sees a broken pipe.
    reader, writer = os.pipe()
    os.close(reader)
    with os.fdopen(writer, "wb") as broken:
        result = subprocess.run(
            [sys.executable, "-I", "-m", "caesura_trace", *args],
            cwd=folder,
            stdout=subprocess.PIPE if closed == "stderr" else broken,
            stderr=subprocess.PIPE if closed == "stdout" else broken,
            text=True,
            timeout=CLI_TIMEOUT,
        )
    return result.returncode, result.stdout or result.stderr or ""


def test_closed_stdout_preserves_receipt_and_reports_safe_failure(
    tmp_path: Path,
) -> None:
    (tmp_path / "input.txt").write_bytes(b"SYNTHETIC\n")
    status, errors = invoke_closed_pipe(
        tmp_path, "scan", "input.txt", "--format", "json", closed="stdout"
    )
    assert status == 2
    assert "Error: stdout" in errors
    assert "Traceback" not in errors
    assert "Exception ignored" not in errors
    record = json.loads((tmp_path / "caesura_audit.jsonl").read_bytes())
    (log,) = [json.loads(line) for line in errors.splitlines() if line.startswith("{")]
    assert log["run_id"] == record["run_id"]
    assert invoke(tmp_path, "verify-receipt", "caesura_audit.jsonl").returncode == 0


def test_closed_stderr_preserves_receipt_and_exits_cleanly(tmp_path: Path) -> None:
    (tmp_path / "input.txt").write_bytes(b"SYNTHETIC\n")
    status, output = invoke_closed_pipe(tmp_path, "scan", "input.txt", closed="stderr")
    assert status == 2
    assert output == ""
    assert invoke(tmp_path, "verify-receipt", "caesura_audit.jsonl").returncode == 0


@pytest.mark.parametrize(
    "args",
    [
        (),
        ("--version",),
        ("scan", "--help"),
        ("verify-receipt", "--help"),
        ("bench", "--help"),
    ],
    ids=["empty", "version", "scan-help", "verify-help", "bench-help"],
)
def test_closed_stdout_for_parser_output(tmp_path: Path, args: tuple[str, ...]) -> None:
    status, errors = invoke_closed_pipe(tmp_path, *args, closed="stdout")
    assert status == 2
    assert "Error: stdout" in errors
    assert "Traceback" not in errors
    assert "Exception ignored" not in errors


def test_both_closed_pipes_exit_without_finalization_error(tmp_path: Path) -> None:
    (tmp_path / "input.txt").write_bytes(b"SYNTHETIC\n")
    assert invoke(tmp_path, "scan", "input.txt").returncode == 0
    status, _ = invoke_closed_pipe(
        tmp_path, "verify-receipt", "caesura_audit.jsonl", closed="both"
    )
    assert status == 2


def test_transform_crlf_and_unicode_round_trip(tmp_path: Path) -> None:
    _, value = written_forms(31)["EMAIL"][0]
    original = f"\u00e9\r\nEmail: {value}\r\n".encode()
    (tmp_path / "source.txt").write_bytes(original)
    result = invoke(
        tmp_path, "redact", "source.txt", "--out", "redacted.txt", "--map", "map.json"
    )
    assert result.returncode == 0
    tag = json.loads((tmp_path / "map.json").read_bytes())["tag"]
    expected = f"\u00e9\r\nEmail: [EMAIL_1_{tag}]\r\n".encode()
    assert (tmp_path / "redacted.txt").read_bytes() == expected
    assert (
        invoke(
            tmp_path,
            "rehydrate",
            "redacted.txt",
            "--out",
            "restored.txt",
            "--map",
            "map.json",
        ).returncode
        == 0
    )
    assert (tmp_path / "restored.txt").read_bytes() == original
    result = invoke(tmp_path, "verify-receipt", "caesura_audit.jsonl")
    assert result.returncode == 0
    assert result.stdout.startswith("intact: 2 entries\nlast entry hash: ")


def test_redirected_stdin_cannot_also_be_output(tmp_path: Path) -> None:
    source = tmp_path / "input.txt"
    original = b"synthetic local text"
    source.write_bytes(original)
    args = ["redact", "-", "--out", source.name, "--map", "map.json", "--no-receipt"]
    with source.open("rb") as redirected:
        result = subprocess.run(
            [sys.executable, "-I", "-m", "caesura_trace", *args],
            cwd=tmp_path,
            stdin=redirected,
            capture_output=True,
            timeout=CLI_TIMEOUT,
        )
    assert result.returncode == 2
    assert b"stdin and its destination must be different files" in result.stderr
    assert source.read_bytes() == original
    assert not (tmp_path / "map.json").exists()
