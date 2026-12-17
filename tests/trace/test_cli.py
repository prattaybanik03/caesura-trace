"""SYNTHETIC: CLI inputs are generated from seeds."""

import io
import json
import re
import socket
import sys
from pathlib import Path
from random import Random

import pytest

from caesura_trace.cli import LocalParser, main
from caesura_trace.core.packs import policy_version
from caesura_trace.packs import DEFAULT_PACKS
from tests.trace import synthetic_names
from tests.trace.test_recognizers import written_forms


def forbid_io(*args: object, **kwargs: object) -> None:
    pytest.fail("unexpected I/O")


def test_scan_receipt_and_verify_offline(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(socket, "socket", forbid_io)
    monkeypatch.setattr(socket, "create_connection", forbid_io)
    path = tmp_path / "input.txt"
    receipt = tmp_path / "receipt.jsonl"
    _, value = written_forms(31)["EMAIL"][0]
    prefix = "Résumé\r\n  "
    path.write_bytes((prefix + value + "\r\n").encode())
    assert main(["scan", str(path), "--format", "json", "--receipt", str(receipt)]) == 0
    output = capsys.readouterr()
    result = json.loads(output.out)
    assert set(result) == {"findings", "counts", "policy_version"}
    assert result["counts"] == {"EMAIL": 1}
    assert result["policy_version"] == policy_version(DEFAULT_PACKS)
    (finding,) = result["findings"]
    assert set(finding) == {"kind", "start", "end", "basis", "recognizer"}
    assert (finding["kind"], finding["start"], finding["end"]) == (
        "EMAIL",
        len(prefix),
        len(prefix + value),
    )
    assert "receipt: file selected by --receipt" in output.err
    assert "verify-receipt" in output.err
    log = json.loads(output.err.splitlines()[-1])
    assert set(log) == {"run_id", "command", "counts", "policy_version", "elapsed_ms"}
    assert log["counts"] == result["counts"]
    assert main(["verify-receipt", str(receipt)]) == 0
    assert capsys.readouterr().out.startswith("intact: 1 entries\nlast entry hash: ")


def test_scan_stdin_and_directory(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, value = written_forms(31)["EMAIL"][0]
    monkeypatch.setattr(
        sys, "stdin", io.TextIOWrapper(io.BytesIO(f"\r\n {value}".encode()))
    )
    monkeypatch.chdir(tmp_path)
    assert main(["scan", "-", "--no-receipt"]) == 0
    output = capsys.readouterr()
    assert output.out == "2:2 EMAIL\n"
    assert "receipt: none (--no-receipt)" in output.err
    assert not Path("caesura_audit.jsonl").exists()
    assert main(["scan", str(tmp_path), "--no-receipt"]) == 0
    assert "0 files scanned, 0 with findings, 0 skipped" in capsys.readouterr().err


NAMES_NOTE = "note: names are found only where the text labels them"


@pytest.mark.parametrize("fmt", ["text", "json"])
def test_scan_says_names_are_found_only_where_labelled(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], fmt: str
) -> None:
    path = tmp_path / "input.txt"
    path.write_text(f"Name: {synthetic_names.full(Random(27))}\n", encoding="utf-8")
    assert main(["scan", str(path), "--format", fmt, "--no-receipt"]) == 0
    output = capsys.readouterr()
    assert NAMES_NOTE in output.err
    assert NAMES_NOTE not in output.out
    json.loads(output.err.splitlines()[-1])


def test_scan_without_names_adds_no_names_note(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "input.txt"
    path.write_text(written_forms(31)["EMAIL"][0][1], encoding="utf-8")
    assert main(["scan", str(path), "--no-receipt"]) == 0
    assert NAMES_NOTE not in capsys.readouterr().err


@pytest.mark.parametrize(
    "path",
    [r"\\host\share\f.txt", "//host/share/f.txt", r"\\?\C:\f.txt", r"/\host/share"],
    ids=["unc", "slash", "device", "mixed"],
)
@pytest.mark.parametrize(
    "command", ["scan", "verify-receipt", "receipt-option", "demo-out", "demo-receipt"]
)
def test_paths_refused_before_file_access(
    path: str,
    command: str,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("builtins.open", forbid_io)
    monkeypatch.setattr(Path, "open", forbid_io)
    monkeypatch.setattr(Path, "is_dir", forbid_io)
    args = {
        "receipt-option": ["scan", "input.txt", "--receipt", path],
        "demo-out": ["demo", "--out", path],
        "demo-receipt": ["demo", "--out", "sample.txt", "--receipt", path],
    }.get(command, [command, path])
    assert main(args) == 2
    assert "network and device paths are refused" in capsys.readouterr().err


@pytest.mark.parametrize("command", ["redact", "rehydrate"])
def test_transform_refuses_each_network_path(
    command: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("builtins.open", forbid_io)
    monkeypatch.setattr(Path, "open", forbid_io)
    for index in (1, 3, 5, 7):
        for bad in (r"\\host\share\file", "//host/share/file", r"\\?\C:\file"):
            args = [command, "in", "--map", "map", "--out", "out", "--receipt", "audit"]
            args[index] = bad
            assert main(args) == 2
            assert "network and device paths are refused" in capsys.readouterr().err


@pytest.mark.parametrize("option", ["--out", "--receipt"])
def test_demo_checks_every_path_option(
    option: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("builtins.open", forbid_io)
    monkeypatch.setattr(Path, "open", forbid_io)
    assert main(["demo", option, "//host/share/a", option, "local"]) == 2
    assert "network and device paths are refused" in capsys.readouterr().err


@pytest.mark.parametrize("command", ["scan", "verify-receipt", "demo"])
@pytest.mark.parametrize("setup", ["uuid.uuid4", "SystemClock.monotonic_ns"])
def test_failing_setup_keeps_one_log(
    command: str,
    setup: str,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(*args: object) -> None:
        raise OSError("synthetic setup failure")

    monkeypatch.setattr(f"caesura_trace.cli.{setup}", fail)
    assert main([command] if command == "demo" else [command, "input.txt"]) == 2
    output = capsys.readouterr()
    assert "synthetic setup failure" not in output.err
    (log,) = [
        json.loads(line) for line in output.err.splitlines() if line.startswith("{")
    ]
    assert set(log) == {"run_id", "command", "counts", "policy_version", "elapsed_ms"}
    assert log["command"] == command
    assert log["run_id"] is None
    assert log["counts"] == {}
    if setup == "SystemClock.monotonic_ns":
        assert log["policy_version"] is None
        assert log["elapsed_ms"] is None


def test_failed_file_identity_names_both_roles(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "input.txt"
    receipt = tmp_path / "receipt.jsonl"
    source.write_bytes(b"SYNTHETIC\n")
    receipt.write_bytes(b"")

    def denied(*args: object) -> None:
        raise PermissionError("synthetic identity failure")

    monkeypatch.setattr(Path, "samefile", denied)
    assert main(["scan", str(source), "--receipt", str(receipt)]) == 2
    assert "PermissionError: scan input or receipt file" in capsys.readouterr().err
    assert receipt.read_bytes() == b""
    assert source.read_bytes() == b"SYNTHETIC\n"


def test_interrupted_sync_keeps_receipt_and_run_id(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "input.txt"
    receipt = tmp_path / "receipt.jsonl"
    source.write_bytes(b"SYNTHETIC\n")

    def interrupt(*args: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr("caesura_trace.adapters.audit_jsonl.os.fsync", interrupt)
    assert main(["scan", str(source), "--receipt", str(receipt)]) == 2
    failed = capsys.readouterr()
    assert failed.out == ""
    assert "KeyboardInterrupt: receipt file" in failed.err
    assert "verify it before retrying" in failed.err
    (log,) = [
        json.loads(line) for line in failed.err.splitlines() if line.startswith("{")
    ]
    data = receipt.read_bytes()
    assert log["run_id"] == json.loads(data)["run_id"]
    assert main(["verify-receipt", str(receipt)]) == 0
    assert capsys.readouterr().out.startswith("intact: 1 entries\nlast entry hash: ")
    assert receipt.read_bytes() == data


def test_restore_inclusive_utf8_size_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(socket, "socket", forbid_io)
    monkeypatch.setattr(socket, "create_connection", forbid_io)
    source, mapping, output = (tmp_path / name for name in ("in", "map", "out"))
    tag = "K7QW2M"
    token = f"[EMAIL_1_{tag}]"
    value = "\u00e9" * 2048
    repeated = token * (16 * 1024 * 1024 // len(value.encode()))
    source.write_text(repeated, encoding="utf-8")
    mapping.write_text(
        json.dumps(
            {"format": "caesura-trace-map/2", "tag": tag, "tokens": {token: value}}
        )
    )
    destinations = ["--map", str(mapping), "--out", str(output), "--no-receipt"]
    args = ["rehydrate", str(source), *destinations]
    assert main(args) == 0
    assert output.stat().st_size == 16 * 1024 * 1024
    output.write_bytes(b"preserve me")
    source.write_text(repeated + "x", encoding="utf-8")
    assert main(args) == 2
    assert output.read_bytes() == b"preserve me"


def test_redact_aliases_and_map_overwrite_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(socket, "socket", forbid_io)
    monkeypatch.setattr(socket, "create_connection", forbid_io)
    source, mapping, output = (tmp_path / name for name in ("in", "map", "out"))
    source.write_bytes(b"ordinary text")
    mapping.write_bytes(b"preserve me")
    args = ["redact", str(source), "--map", str(mapping), "--no-receipt"]
    assert main([*args, "--out", str(source), "--force"]) == 2
    assert source.read_bytes() == b"ordinary text"
    assert main([*args, "--out", str(output)]) == 2
    assert mapping.read_bytes() == b"preserve me"
    assert not output.exists()
    assert main([*args, "--out", str(output), "--force"]) == 0
    written = json.loads(mapping.read_bytes())
    assert written["format"] == "caesura-trace-map/2"
    assert re.fullmatch("[A-Z2-7]{6}", written["tag"])
    assert written["tokens"] == {}


def test_redact_output_failure_rolls_back_map(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, mapping, output = (tmp_path / name for name in ("in", "map", "out"))
    source.write_bytes(b"new input")
    output.write_bytes(b"original output")
    destinations = ["--map", str(mapping), "--out", str(output), "--no-receipt"]
    args = ["redact", str(source), *destinations]
    replace = Path.replace

    def refuse(path: Path, target: Path) -> Path:
        if target == output:
            raise PermissionError
        return replace(path, target)

    monkeypatch.setattr(Path, "replace", refuse)
    assert main(args) == 2
    assert not mapping.exists()
    mapping.write_bytes(b"original map")
    assert main([*args, "--force"]) == 2
    assert mapping.read_bytes() == b"original map"
    assert output.read_bytes() == b"original output"
    assert not list(tmp_path.glob(".caesura-*"))


def test_bench_dispatches_to_runner(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from caesura_trace.benchmark import cli as benchmark

    def run(argv: list[str], parser_type: type[LocalParser]) -> int:
        assert argv == ["--allow-dirty", "--repeat", "3"]
        assert parser_type is LocalParser
        return 2

    monkeypatch.setattr(benchmark, "main", run)
    assert main(["bench", "--allow-dirty", "--repeat", "3"]) == 2
    (line,) = capsys.readouterr().err.splitlines()
    assert json.loads(line)["command"] == "bench"


@pytest.mark.parametrize("role", ["--data", "--out"])
@pytest.mark.parametrize(
    "bad", [r"\\host\share\f.txt", "//host/share/f.txt", r"\\?\C:\f.txt"]
)
def test_bench_refuses_network_paths_before_git(
    role: str,
    bad: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr("builtins.open", forbid_io)
    monkeypatch.setattr(Path, "open", forbid_io)
    monkeypatch.setattr("caesura_trace.benchmark.cli._provenance", forbid_io)
    assert main(["bench", role, bad, "--data", "input", "--out", "output"]) == 2
    assert "network and device paths are refused" in capsys.readouterr().err


COMMAND_NAMES = ("scan", "demo", "redact", "rehydrate", "bench", "verify-receipt")


def test_help_describes_every_command_and_argument(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["--help"]) == 0
    top = capsys.readouterr().out
    for name in COMMAND_NAMES:
        assert re.search(rf"^    {re.escape(name)}\s+\w", top, re.MULTILINE), name
    for name in COMMAND_NAMES:
        assert main([name, "--help"]) == 0
        text = capsys.readouterr().out
        # An argument printed alone on its line, at the first indent, has no help.
        bare = re.findall(r"^  [^ ]+(?: [A-Z|-]+)?$", text, re.MULTILINE)
        assert bare == [], name


@pytest.mark.parametrize("role", ["map", "output", "new-output"])
def test_interrupt_after_replace_keeps_matching_map(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, role: str
) -> None:
    source, mapping, output = (tmp_path / name for name in ("in", "map", "out"))
    args = [
        "redact",
        str(source),
        "--map",
        str(mapping),
        "--out",
        str(output),
        "--no-receipt",
    ]
    old, new = (written_forms(seed)["EMAIL"][0][1] for seed in (45, 46))
    if role != "new-output":
        source.write_text(old)
        assert main(args) == 0
        args.append("--force")
    source.write_text(new)
    replace = Path.replace
    interrupted = False

    def interrupt(path: Path, target: Path) -> Path:
        nonlocal interrupted
        result = replace(path, target)
        if not interrupted and target == (mapping if role == "map" else output):
            interrupted = True
            raise KeyboardInterrupt
        return result

    monkeypatch.setattr(Path, "replace", interrupt)
    assert main(args) == 2
    assert interrupted
    assert mapping.exists()
    tokens = json.loads(mapping.read_bytes())["tokens"]
    assert tokens.get(output.read_text()) == (old if role == "map" else new)
    assert not list(tmp_path.glob(".caesura-*"))


@pytest.mark.parametrize("role", ["receipt", "output"])
def test_redact_rejects_equivalent_new_paths(tmp_path: Path, role: str) -> None:
    source = tmp_path / "in"
    source.write_text(written_forms(47)["EMAIL"][0][1])
    mapping = tmp_path / "caf\u00e9"
    alias = tmp_path / "CAFE\u0301"
    output = alias if role == "output" else tmp_path / "out"
    receipt = alias if role == "receipt" else tmp_path / "receipt"
    args = ["redact", str(source), "--map", str(mapping), "--out", str(output)]
    assert main([*args, "--receipt", str(receipt)]) == 2
    assert not any(p.exists() for p in (mapping, output, receipt))


@pytest.mark.parametrize("role", ["map", "output", "combined"])
def test_new_file_alias_checked_before_publishing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, role: str
) -> None:
    source, mapping, output, receipt = (
        tmp_path / n for n in ("in", "map", "out", "audit")
    )
    source.write_text(written_forms(48)["EMAIL"][0][1])
    destination = mapping if role == "map" else output
    samefile = Path.samefile

    def alias(path: Path, other: Path) -> bool:
        active = role != "combined" or mapping.exists()
        if active and {path, other} == {destination, receipt} and destination.exists():
            assert destination.stat().st_size == 0
            return True
        return samefile(path, other)

    monkeypatch.setattr(Path, "samefile", alias)
    args = ["redact", str(source), "--map", str(mapping), "--out", str(output)]
    assert main([*args, "--receipt", str(receipt)]) == 2
    assert not any(p.exists() for p in (mapping, output, receipt))


def test_redact_refuses_an_escaped_token_rehydrate_would_refuse(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source, output = tmp_path / "input.txt", tmp_path / "out.txt"
    mapping = tmp_path / "map.json"
    source.write_text("one\n\\[EMAIL\\_1\\_K7QW2M\\]\n", encoding="utf-8")
    args = ["redact", str(source), "--out", str(output), "--map", str(mapping)]
    assert main([*args, "--no-receipt"]) == 2
    assert "Token collision on line 2" in capsys.readouterr().err
    assert not output.exists()
    assert not mapping.exists()
