"""SYNTHETIC: transform inputs are generated from seeds."""

import json
from pathlib import Path

import pytest

from caesura_trace import cli
from caesura_trace.adapters.audit_jsonl import JsonlAuditSink
from tests.trace.test_recognizers import written_forms


def email(seed: int) -> str:
    return written_forms(seed)["EMAIL"][0][1]


def redact_pair(folder: Path, text: str) -> tuple[Path, Path]:
    source, redacted, mapping = (folder / n for n in ("in.txt", "red.txt", "m.json"))
    source.write_text(text, encoding="utf-8")
    args = ["redact", str(source), "--out", str(redacted), "--map", str(mapping)]
    assert cli.main([*args, "--no-receipt"]) == 0
    return redacted, mapping


def test_rehydrate_reports_counts_only(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    value = email(31)
    redacted, mapping = redact_pair(tmp_path, f"to {value}")
    unknown = f"[EMAIL_9_{json.loads(mapping.read_bytes())['tag']}]"
    redacted.write_text(f"{redacted.read_text()} {unknown} {unknown}")
    capsys.readouterr()
    restored = tmp_path / "back.txt"
    args = ["rehydrate", str(redacted), "--map", str(mapping), "--out", str(restored)]
    assert cli.main([*args, "--no-receipt"]) == 0
    err = capsys.readouterr().err
    assert "restored 1 token; 2 tokens were not in the map" in err
    assert value not in err
    assert unknown not in err


def test_rehydrate_restores_tokens_a_reply_rewrote(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    value = email(34)
    redacted, mapping = redact_pair(tmp_path, f"to {value}")
    token = redacted.read_text(encoding="utf-8").split()[-1]
    escaped = "\\" + token.replace("_", "\\_")
    redacted.write_text(f"{token.lower()} {escaped} {token[:-1]}", encoding="utf-8")
    capsys.readouterr()
    restored, receipt = tmp_path / "back.txt", tmp_path / "r.jsonl"
    args = ["rehydrate", str(redacted), "--map", str(mapping), "--out", str(restored)]
    assert cli.main([*args, "--receipt", str(receipt)]) == 0
    assert restored.read_text(encoding="utf-8") == f"{value} {value} {token[:-1]}"
    err = capsys.readouterr().err
    assert (
        "restored 2 tokens (2 written differently by the reply); "
        "1 token-like text was not restored; check it by hand"
    ) in err
    assert value not in err
    assert token[1:-1] not in err.upper()
    assert json.loads(receipt.read_text(encoding="utf-8"))["counts"] == {"EMAIL": 2}


def test_rehydrate_refuses_a_file_from_another_redaction(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    value = email(32)
    _, mapping = redact_pair(first, f"to {value}")
    redacted, _ = redact_pair(second, f"to {value}")
    tag = json.loads(mapping.read_bytes())["tag"]
    capsys.readouterr()
    restored = tmp_path / "back.txt"
    args = ["rehydrate", str(redacted), "--map", str(mapping), "--out", str(restored)]
    assert cli.main([*args, "--no-receipt"]) == 2
    assert not restored.exists()
    err = capsys.readouterr().err
    assert "1 token is from another redaction" in err
    assert "nothing was written" in err
    assert value not in err
    assert tag not in err


def test_rehydrate_keeps_words_that_only_look_like_rewritten_tokens(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    value = email(35)
    redacted, mapping = redact_pair(tmp_path, f"to {value} data[row_1_column]")
    capsys.readouterr()
    restored = tmp_path / "back.txt"
    args = ["rehydrate", str(redacted), "--map", str(mapping), "--out", str(restored)]
    assert cli.main([*args, "--no-receipt"]) == 0
    assert restored.read_text(encoding="utf-8") == f"to {value} data[row_1_column]"
    assert "restored 1 token" in capsys.readouterr().err


def test_rehydrate_refuses_a_rewritten_token_of_a_kind_the_map_lacks(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    value = email(36)
    redacted, mapping = redact_pair(tmp_path, f"to {value}")
    foreign = "[au_tfn_1_b3xz5p]"
    redacted.write_text(f"{redacted.read_text(encoding='utf-8')} {foreign}")
    capsys.readouterr()
    restored = tmp_path / "back.txt"
    args = ["rehydrate", str(redacted), "--map", str(mapping), "--out", str(restored)]
    assert cli.main([*args, "--no-receipt"]) == 2
    assert not restored.exists()
    assert "1 token is from another redaction" in capsys.readouterr().err


def test_rehydrate_refuses_a_map_in_the_old_format(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    value = email(33)
    redacted, mapping = redact_pair(tmp_path, f"to {value}")
    tokens = json.loads(mapping.read_bytes())["tokens"]
    mapping.write_text(json.dumps({"format": "caesura-trace-map/1", "tokens": tokens}))
    capsys.readouterr()
    restored = tmp_path / "back.txt"
    args = ["rehydrate", str(redacted), "--map", str(mapping), "--out", str(restored)]
    assert cli.main([*args, "--no-receipt"]) == 2
    assert not restored.exists()
    assert value not in capsys.readouterr().err


def test_redact_says_when_nothing_was_found(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    redact_pair(tmp_path, "nothing to see")
    assert "no identifiers found; the output is the same as the input" in (
        capsys.readouterr().err
    )


def test_redact_refuses_input_rehydrate_could_not_restore(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "MAX_RESTORED_BYTES", 64)
    source, out, mapping = (tmp_path / n for n in ("in.txt", "out.txt", "m.json"))
    args = ["redact", str(source), "--out", str(out), "--map", str(mapping)]
    source.write_bytes(b"x" * 64)
    assert cli.main([*args, "--no-receipt"]) == 0
    out.unlink()
    mapping.unlink()
    source.write_bytes(b"x" * 65)
    assert cli.main([*args, "--no-receipt"]) == 2
    assert not out.exists()
    assert not mapping.exists()


def torn(path: Path) -> Path:
    path.write_bytes(b'{"seq":0')
    return path


def folder(path: Path) -> Path:
    path.mkdir()
    return path


BAD_RECEIPTS = {
    "torn-line": torn,
    "missing-folder": lambda path: path.parent / "absent" / path.name,
    "a-folder": folder,
}


@pytest.mark.parametrize("command", ["redact", "rehydrate"])
@pytest.mark.parametrize("receipt", BAD_RECEIPTS)
def test_unusable_receipt_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], command: str, receipt: str
) -> None:
    redacted, mapping = redact_pair(tmp_path, f"to {email(31)}")
    target = BAD_RECEIPTS[receipt](tmp_path / "receipt.jsonl")
    if command == "redact":
        source, mapping = tmp_path / "in.txt", tmp_path / "new-map.json"
    else:
        source = redacted
    out = tmp_path / "result.txt"
    capsys.readouterr()
    args = [command, str(source), "--out", str(out), "--map", str(mapping)]
    assert cli.main([*args, "--receipt", str(target)]) == 2
    assert not out.exists()
    if command == "redact":
        assert not mapping.exists()
    assert "nothing was written" in capsys.readouterr().err


@pytest.mark.parametrize("command", ["redact", "rehydrate"])
def test_receipt_failure_after_writing_says_so(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    command: str,
) -> None:
    redacted, mapping = redact_pair(tmp_path, f"to {email(31)}")
    source = tmp_path / "in.txt" if command == "redact" else redacted
    out = tmp_path / "result.txt"

    def refuse(self: JsonlAuditSink, entry: object) -> None:
        raise OSError("receipt write failed")

    monkeypatch.setattr(JsonlAuditSink, "append", refuse)
    capsys.readouterr()
    args = [command, str(source), "--out", str(out), "--map", str(mapping)]
    if command == "redact":
        args.append("--force")
    assert cli.main([*args, "--receipt", str(tmp_path / "r.jsonl")]) == 2
    assert out.exists()
    err = capsys.readouterr().err
    assert "the output files were written; this run may not be recorded" in err
    logs = [json.loads(line) for line in err.splitlines() if line.startswith("{")]
    assert [log["command"] for log in logs] == [command]
