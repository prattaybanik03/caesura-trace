"""SYNTHETIC: the desktop window's behaviour, driven without a display.

Every value comes from the seeded sample or from written_forms.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from caesura_trace.adapters.demo import demo_text
from caesura_trace.adapters.files import MapFile, SafeError
from caesura_trace.core.packs import kind_order
from caesura_trace.core.receipt import verify_lines
from caesura_trace.packs import DEFAULT_PACKS
from caesura_trace.ui.presenter import RECEIPT_NAME, Presenter, attempt
from tests.trace.test_recognizers import written_forms

SAMPLE_KINDS = {"AU_TFN", "AU_ABN", "AU_ACN", "AU_MEDICARE", "AU_IHI", "EMAIL"}


def never(question: str) -> bool:
    pytest.fail("asked to replace a file that does not exist")


def sample_values() -> list[str]:
    presenter = Presenter(log=lambda line: None)
    presenter.load_sample()
    text = presenter.source_text
    return [text[f.start : f.end] for f in presenter.findings]


def redacted_sample(logs: list[str] | None = None) -> Presenter:
    presenter = Presenter(log=(logs.append if logs is not None else lambda _: None))
    presenter.load_sample()
    presenter.redact()
    return presenter


def test_the_sample_opens_scanned_with_each_kind_as_text() -> None:
    presenter = Presenter(log=lambda line: None)
    presenter.load_sample()
    assert presenter.source_text == demo_text(1)
    assert {f.kind for f in presenter.findings} == SAMPLE_KINDS
    segments = presenter.segments()
    assert "".join(s.text for s in segments if s.role != "label") == demo_text(1)
    for index, segment in enumerate(segments):
        if segment.role == "finding":
            label = segments[index + 1]
            assert label.role == "label"
            assert segment.kind is not None
            assert segment.kind in label.text
    assert presenter.summary().startswith("6 findings")
    assert presenter.can_redact


def test_viewing_and_redacting_the_sample_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    presenter = redacted_sample()
    assert presenter.result_kind == "redacted"
    assert all(value not in presenter.result_text for value in sample_values())
    assert list(tmp_path.iterdir()) == []


def test_open_refuses_text_that_is_not_utf8(tmp_path: Path) -> None:
    source = tmp_path / "input.txt"
    source.write_bytes(b"first\n\xff second\n")
    with pytest.raises(SafeError, match="line 2; save the file as UTF-8"):
        Presenter(log=lambda line: None).open_file(source)


def test_redact_refuses_text_that_already_holds_a_token(tmp_path: Path) -> None:
    source = tmp_path / "input.txt"
    source.write_text("one\n[EMAIL_1_K7QW2M]\n", encoding="utf-8")
    presenter = Presenter(log=lambda line: None)
    presenter.open_file(source)
    with pytest.raises(SafeError, match="Token collision on line 2"):
        presenter.redact()


def test_redact_needs_text_first() -> None:
    presenter = Presenter(log=lambda line: None)
    with pytest.raises(SafeError, match="open a file"):
        presenter.redact()


def test_logs_and_errors_hold_no_values(tmp_path: Path) -> None:
    logs: list[str] = []
    presenter = redacted_sample(logs)
    values = sample_values()
    source = tmp_path / "input.txt"
    source.write_bytes(f"{values[0]}\n".encode() + b"\xff")
    opened, refused = attempt(lambda: presenter.open_file(source))
    assert opened is None
    assert refused is not None

    def fail() -> None:
        raise RuntimeError(" ".join(values))

    _, failed = attempt(fail)
    assert failed is not None
    assert failed.startswith("RuntimeError")
    messages = [presenter.summary(), refused, failed]
    records = [json.loads(line) for line in logs]
    assert [r["action"] for r in records] == ["sample", "redact", "open"]
    assert records[-1]["error"] == "SafeError"
    kinds = set(kind_order(DEFAULT_PACKS))
    assert all(set(r["counts"]) <= kinds for r in records)
    for text in [*messages, *logs]:
        assert all(value not in text for value in values)


def test_save_writes_output_map_and_receipt_then_restores(tmp_path: Path) -> None:
    presenter = redacted_sample()
    out, mapping = tmp_path / "redacted.txt", tmp_path / "local-map.json"
    saved = presenter.save_redacted(out, mapping, never)
    receipt = tmp_path / RECEIPT_NAME
    assert saved.written
    assert saved.receipt == receipt
    assert str(receipt) in saved.message
    assert out.read_text(encoding="utf-8") == presenter.result_text
    assert MapFile.model_validate_json(mapping.read_bytes()).tokens

    restoring = Presenter(log=lambda line: None)
    summary = restoring.restore(out, mapping)
    assert summary == "restored 6 tokens"
    assert restoring.result_text == demo_text(1)
    assert not restoring.can_redact
    restored = tmp_path / "restored.txt"
    assert restoring.save_restored(restored, never).written
    assert restored.read_text(encoding="utf-8") == demo_text(1)
    result = verify_lines(receipt.read_bytes(), known_kinds=())
    assert result.ok
    assert result.entries == 2
    commands = [json.loads(line)["command"] for line in receipt.read_text().split()]
    assert commands == ["redact", "rehydrate"]


def test_restore_puts_back_tokens_a_reply_rewrote(tmp_path: Path) -> None:
    presenter = redacted_sample()
    out, mapping = tmp_path / "redacted.txt", tmp_path / "local-map.json"
    presenter.save_redacted(out, mapping, never)
    redacted = presenter.result_text
    reply = tmp_path / "reply.txt"
    reply.write_text(redacted.lower().replace("_", "\\_"), encoding="utf-8")

    restoring = Presenter(log=lambda line: None)
    summary = restoring.restore(reply, mapping)

    assert summary == "restored 6 tokens (6 written differently by the reply)"
    assert all(value in restoring.result_text for value in sample_values())
    reply.write_text(redacted.replace("]", ""), encoding="utf-8")
    summary = restoring.restore(reply, mapping)
    assert summary == (
        "restored 0 tokens; 6 token-like texts were not restored; check them by hand"
    )


def test_restore_keeps_words_and_refuses_rewritten_foreign_tokens(
    tmp_path: Path,
) -> None:
    presenter = redacted_sample()
    out, mapping = tmp_path / "redacted.txt", tmp_path / "local-map.json"
    presenter.save_redacted(out, mapping, never)
    reply = tmp_path / "reply.txt"
    reply.write_text(f"{presenter.result_text} [row_1_column]", encoding="utf-8")

    restoring = Presenter(log=lambda line: None)
    assert restoring.restore(reply, mapping) == "restored 6 tokens"
    assert restoring.result_text.endswith(" [row_1_column]")
    reply.write_text(f"{presenter.result_text} [au_bsb_1_b3xz5p]", encoding="utf-8")
    with pytest.raises(SafeError, match="1 token is from another redaction"):
        restoring.restore(reply, mapping)


@pytest.mark.parametrize("answer", [True, False], ids=["replace", "keep"])
@pytest.mark.parametrize("existing", ["output", "map"])
def test_saving_redacted_asks_before_replacing(
    tmp_path: Path, answer: bool, existing: str
) -> None:
    out, mapping = tmp_path / "redacted.txt", tmp_path / "local-map.json"
    target = out if existing == "output" else mapping
    target.write_bytes(b"keep me\n")
    questions: list[str] = []

    def confirm(question: str) -> bool:
        questions.append(question)
        return answer

    saved = redacted_sample().save_redacted(out, mapping, confirm)
    assert len(questions) == 1
    assert f"{existing} file" in questions[0]
    assert saved.written is answer
    assert (target.read_bytes() != b"keep me\n") is answer
    assert out.exists() is answer or existing == "output"
    assert mapping.exists() is answer or existing == "map"
    assert (tmp_path / RECEIPT_NAME).exists() is answer


@pytest.mark.parametrize("answer", [True, False], ids=["replace", "keep"])
def test_saving_restored_asks_before_replacing(tmp_path: Path, answer: bool) -> None:
    out, mapping = tmp_path / "redacted.txt", tmp_path / "local-map.json"
    redacted_sample().save_redacted(out, mapping, never)
    restored = tmp_path / "restored.txt"
    restored.write_bytes(b"keep me\n")
    restoring = Presenter(log=lambda line: None)
    restoring.restore(out, mapping)
    saved = restoring.save_restored(restored, lambda question: answer)
    assert saved.written is answer
    assert (restored.read_text(encoding="utf-8") == demo_text(1)) is answer
    entries = verify_lines((tmp_path / RECEIPT_NAME).read_bytes(), known_kinds=())
    assert entries.entries == (2 if answer else 1)


@pytest.mark.parametrize("clash", ["map", "receipt", "input"])
def test_one_file_cannot_take_two_roles(tmp_path: Path, clash: str) -> None:
    source = tmp_path / "input.txt"
    source.write_text(f"Contact {written_forms(31)['EMAIL'][0][1]}\n", "utf-8")
    presenter = Presenter(log=lambda line: None)
    presenter.open_file(source)
    presenter.redact()
    out = {
        "map": tmp_path / "local-map.json",
        "receipt": tmp_path / RECEIPT_NAME,
        "input": source,
    }[clash]
    with pytest.raises(SafeError, match="must be different files"):
        presenter.save_redacted(out, tmp_path / "local-map.json", never)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["input.txt"]


def test_network_paths_are_refused(tmp_path: Path) -> None:
    presenter = redacted_sample()
    with pytest.raises(SafeError, match="network"):
        presenter.save_redacted(Path("//host/share/out.txt"), tmp_path / "m", never)
    with pytest.raises(SafeError, match="network"):
        Presenter(log=lambda line: None).restore(Path("//host/share/r"), tmp_path)


def test_a_map_from_another_redaction_is_refused(tmp_path: Path) -> None:
    first, second = tmp_path / "a", tmp_path / "b"
    first.mkdir()
    second.mkdir()
    redacted_sample().save_redacted(first / "out.txt", first / "map.json", never)
    redacted_sample().save_redacted(second / "out.txt", second / "map.json", never)
    with pytest.raises(SafeError, match="different redaction"):
        Presenter(log=lambda line: None).restore(first / "out.txt", second / "map.json")


def test_a_damaged_receipt_stops_the_save(tmp_path: Path) -> None:
    (tmp_path / RECEIPT_NAME).write_bytes(b"not a receipt\n")
    out, mapping = tmp_path / "redacted.txt", tmp_path / "local-map.json"
    with pytest.raises(SafeError, match="nothing was written"):
        redacted_sample().save_redacted(out, mapping, never)
    assert not out.exists()
    assert not mapping.exists()


def test_saving_needs_a_result_first(tmp_path: Path) -> None:
    presenter = Presenter(log=lambda line: None)
    presenter.load_sample()
    with pytest.raises(SafeError, match="redact"):
        presenter.save_redacted(tmp_path / "out", tmp_path / "map", never)
    with pytest.raises(SafeError, match="restore"):
        presenter.save_restored(tmp_path / "out", never)
    assert list(tmp_path.iterdir()) == []


def test_save_and_restore_messages_and_logs_hold_no_values(tmp_path: Path) -> None:
    logs: list[str] = []
    out, mapping = tmp_path / "redacted.txt", tmp_path / "local-map.json"
    messages = [redacted_sample(logs).save_redacted(out, mapping, never).message]
    restoring = Presenter(log=logs.append)
    messages.append(restoring.restore(out, mapping))
    messages.append(restoring.save_restored(tmp_path / "back.txt", never).message)
    records = [json.loads(line) for line in logs]
    actions = [r["action"] for r in records]
    assert actions == ["sample", "redact", "save", "restore", "save"]
    receipt = (tmp_path / RECEIPT_NAME).read_text(encoding="utf-8").split()
    run_ids = [json.loads(line)["run_id"] for line in receipt]
    assert run_ids == [records[2]["run_id"], records[4]["run_id"]]
    values = sample_values()
    for text in [*messages, *logs, *receipt]:
        assert all(value not in text for value in values)


def test_a_folder_is_refused_with_a_plain_message(tmp_path: Path) -> None:
    out, mapping = tmp_path / "redacted.txt", tmp_path / "local-map.json"
    redacted_sample().save_redacted(out, mapping, never)
    folder = tmp_path / "folder"
    folder.mkdir()
    presenter = Presenter(log=lambda line: None)
    with pytest.raises(SafeError) as opened:
        presenter.open_file(folder)
    with pytest.raises(SafeError) as restored:
        presenter.restore(folder, mapping)
    assert str(opened.value) == "choose one text file, not a folder"
    assert str(restored.value) == "choose one text file, not a folder"


def test_redact_refuses_a_token_a_reply_wrote_in_lower_case(tmp_path: Path) -> None:
    source = tmp_path / "input.txt"
    source.write_text("one\n[email_1_k7qw2m]\n", encoding="utf-8")
    presenter = Presenter(log=lambda line: None)
    presenter.open_file(source)
    with pytest.raises(SafeError, match="Token collision on line 2"):
        presenter.redact()
