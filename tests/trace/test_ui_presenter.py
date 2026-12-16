"""SYNTHETIC: the desktop window's behaviour, driven without a display.

Every value comes from the seeded sample or from written_forms.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from caesura_trace.adapters.demo import demo_text
from caesura_trace.adapters.files import SafeError
from caesura_trace.core.packs import kind_order
from caesura_trace.packs import DEFAULT_PACKS
from caesura_trace.ui.presenter import Presenter, describe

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
    with pytest.raises(SafeError) as refused:
        presenter.open_file(source)
    messages = [presenter.summary(), describe(refused.value)]
    messages.append(describe(RuntimeError(" ".join(values))))
    assert messages[-1].startswith("RuntimeError")
    records = [json.loads(line) for line in logs]
    assert [r["action"] for r in records] == ["sample", "redact", "open"]
    assert records[-1]["error"] == "SafeError"
    kinds = set(kind_order(DEFAULT_PACKS))
    assert all(set(r["counts"]) <= kinds for r in records)
    for text in [*messages, *logs]:
        assert all(value not in text for value in values)
