"""SYNTHETIC: a token map offered where text is expected, from the seeded sample.

The map holds the original values, so no front end opens it as text.
"""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from caesura_trace import cli
from caesura_trace.adapters import files
from caesura_trace.adapters.demo import demo_text
from caesura_trace.adapters.files import SafeError
from caesura_trace.adapters.null_ner import NullNer
from caesura_trace.core.redact import redact
from caesura_trace.core.scan import scan
from caesura_trace.packs import DEFAULT_PACKS
from caesura_trace.ui.presenter import Presenter

MAP_REFUSED = "this is a map file; it holds the original values and is not opened here"


def never(question: str) -> bool:
    pytest.fail("asked to replace a file that does not exist")


def saved_sample(folder: Path) -> tuple[Path, Path, list[str]]:
    """Redact the sample into folder: the redacted file, its map, the values."""
    presenter = Presenter(log=lambda line: None)
    presenter.load_sample()
    text = presenter.source_text
    values = [text[f.start : f.end] for f in presenter.findings]
    presenter.redact()
    out, mapping = folder / "redacted.txt", folder / "local-map.json"
    assert presenter.save_redacted(out, mapping, never).written
    return out, mapping, values


def map_forms(mapping: Path) -> dict[str, bytes]:
    data = mapping.read_bytes()
    fields = json.loads(data)
    pretty = json.dumps(fields, indent=2).encode()
    first = json.dumps({"format": fields.pop("format"), **fields}).encode()
    return {
        "as-saved": data,
        "pretty": pretty,
        "cut-short": data[: len(data) // 2],
        "format-first-cut-short": first[: len(first) // 2],
    }


FORMS = ["as-saved", "pretty", "cut-short", "format-first-cut-short"]


@pytest.mark.parametrize("form", FORMS)
def test_the_window_does_not_open_a_map(tmp_path: Path, form: str) -> None:
    _, mapping, values = saved_sample(tmp_path)
    offered = tmp_path / "offered.txt"
    offered.write_bytes(map_forms(mapping)[form])
    presenter = Presenter(log=lambda line: None)
    presenter.load_sample()
    with pytest.raises(SafeError) as refused:
        presenter.open_file(offered)
    assert str(refused.value) == MAP_REFUSED
    assert presenter.source_label == "Built-in sample (SYNTHETIC)"
    assert all(value not in str(refused.value) for value in values)


def test_restore_does_not_take_a_map_as_the_redacted_file(tmp_path: Path) -> None:
    _, mapping, _ = saved_sample(tmp_path)
    copy = tmp_path / "copy-of-map.txt"
    copy.write_bytes(mapping.read_bytes())
    presenter = Presenter(log=lambda line: None)
    with pytest.raises(SafeError, match="this is a map file"):
        presenter.restore(copy, mapping)
    assert presenter.result_kind == "none"
    assert presenter.source_text == ""


@pytest.mark.parametrize("command", ["scan", "redact"])
def test_the_command_line_does_not_read_a_map_as_input(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], command: str
) -> None:
    _, mapping, values = saved_sample(tmp_path)
    out, new_map = tmp_path / "out.txt", tmp_path / "new-map.json"
    args = [command, str(mapping), "--no-receipt"]
    if command == "redact":
        args += ["--out", str(out), "--map", str(new_map)]
    capsys.readouterr()
    assert cli.main(args) == 2
    output = capsys.readouterr()
    assert MAP_REFUSED in output.err
    assert output.out == ""
    assert not out.exists()
    assert not new_map.exists()
    assert all(value not in output.err for value in values)


def test_the_command_line_does_not_read_a_map_from_stdin(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, mapping, _ = saved_sample(tmp_path)
    stream = io.TextIOWrapper(io.BytesIO(mapping.read_bytes()))
    monkeypatch.setattr(sys, "stdin", stream)
    capsys.readouterr()
    assert cli.main(["scan", "-", "--no-receipt"]) == 2
    assert MAP_REFUSED in capsys.readouterr().err


def test_other_json_text_still_opens(tmp_path: Path) -> None:
    source = tmp_path / "settings.json"
    source.write_text('{"format": "notes/1", "tokens": {}}\n', encoding="utf-8")
    presenter = Presenter(log=lambda line: None)
    presenter.open_file(source)
    assert presenter.source_label == "settings.json"


MAP_LIMIT = 64 * 1024 * 1024


def oversized_map(folder: Path) -> tuple[Path, Path]:
    """A saved redacted file, and a sparse map twice the limit beside it.

    Twice the limit, so a read with no limit returns more than the limit
    and one byte, and the bounded-read test catches it.
    """
    out, _, _ = saved_sample(folder)
    large = folder / "large-map.json"
    with large.open("wb") as stream:
        stream.truncate(2 * MAP_LIMIT)
    return out, large


def test_the_window_refuses_a_map_over_64_mib(tmp_path: Path) -> None:
    out, large = oversized_map(tmp_path)
    with pytest.raises(SafeError) as refused:
        Presenter(log=lambda line: None).restore(out, large)
    assert str(refused.value) == "map file exceeds 64 MiB"


def test_rehydrate_refuses_a_map_over_64_mib(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out, large = oversized_map(tmp_path)
    back = tmp_path / "back.txt"
    args = ["rehydrate", str(out), "--map", str(large), "--out", str(back)]
    capsys.readouterr()
    assert cli.main([*args, "--no-receipt"]) == 2
    assert "map file exceeds 64 MiB" in capsys.readouterr().err
    assert not back.exists()


class CountingStream:
    """A file object that records how many bytes each read returned."""

    def __init__(self, stream: io.BufferedReader, sizes: list[int]) -> None:
        self._stream, self._sizes = stream, sizes

    def __enter__(self) -> CountingStream:
        return self

    def __exit__(self, *exc: object) -> None:
        self._stream.close()

    def read(self, size: int = -1) -> bytes:
        data = self._stream.read(size)
        self._sizes.append(len(data))
        return data


def test_a_map_is_read_only_up_to_the_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out, large = oversized_map(tmp_path)
    sizes: list[int] = []
    original = Path.open

    def counted(path: Path, *args: Any, **kwargs: Any) -> Any:
        stream = original(path, *args, **kwargs)
        return CountingStream(stream, sizes) if path == large else stream

    monkeypatch.setattr(Path, "open", counted)
    with pytest.raises(SafeError, match="exceeds"):
        Presenter(log=lambda line: None).restore(out, large)
    assert sizes == [MAP_LIMIT + 1]


MAP_TOO_LARGE = (
    "map file would exceed 64 MiB, the most a restore reads; nothing was written"
)


def test_a_map_is_written_only_up_to_the_read_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = demo_text(1)
    findings = scan(text, packs=DEFAULT_PACKS, ner=NullNer()).findings
    token_map = redact(text, findings, files.new_tag()).token_map
    size = len(files.map_data(token_map))
    monkeypatch.setattr(files, "MAX_MAP_BYTES", size)
    assert len(files.map_data(token_map)) == size
    monkeypatch.setattr(files, "MAX_MAP_BYTES", size - 1)
    with pytest.raises(SafeError) as refused:
        files.map_data(token_map)
    assert str(refused.value) == MAP_TOO_LARGE


def test_the_window_saves_no_map_over_the_read_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    presenter = Presenter(log=lambda line: None)
    presenter.load_sample()
    text = presenter.source_text
    values = [text[f.start : f.end] for f in presenter.findings]
    presenter.redact()
    monkeypatch.setattr(files, "MAX_MAP_BYTES", 64)
    out, mapping = tmp_path / "redacted.txt", tmp_path / "local-map.json"
    with pytest.raises(SafeError) as refused:
        presenter.save_redacted(out, mapping, never)
    assert str(refused.value) == MAP_TOO_LARGE
    assert all(value not in str(refused.value) for value in values)
    assert list(tmp_path.iterdir()) == []


def test_redact_writes_no_map_over_the_read_limit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "in.txt"
    source.write_text(demo_text(1), encoding="utf-8")
    out, mapping = tmp_path / "out.txt", tmp_path / "map.json"
    receipt = tmp_path / "receipt.jsonl"
    monkeypatch.setattr(files, "MAX_MAP_BYTES", 64)
    args = ["redact", str(source), "--out", str(out), "--map", str(mapping)]
    capsys.readouterr()
    assert cli.main([*args, "--receipt", str(receipt)]) == 2
    output = capsys.readouterr()
    assert MAP_TOO_LARGE in output.err
    assert output.out == ""
    assert sorted(p.name for p in tmp_path.iterdir()) == ["in.txt"]


MISSING_FOLDER = "map file: folder not found; nothing was written"


def test_the_window_names_a_missing_map_folder(tmp_path: Path) -> None:
    presenter = Presenter(log=lambda line: None)
    presenter.load_sample()
    presenter.redact()
    out, mapping = tmp_path / "redacted.txt", tmp_path / "missing" / "map.json"
    with pytest.raises(SafeError) as refused:
        presenter.save_redacted(out, mapping, never)
    assert str(refused.value) == MISSING_FOLDER
    assert list(tmp_path.iterdir()) == []


def test_redact_names_a_missing_map_folder(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "in.txt"
    source.write_text("nothing to find\n", encoding="utf-8")
    out, mapping = tmp_path / "out.txt", tmp_path / "missing" / "map.json"
    args = ["redact", str(source), "--out", str(out), "--map", str(mapping)]
    capsys.readouterr()
    assert cli.main([*args, "--no-receipt"]) == 2
    assert MISSING_FOLDER in capsys.readouterr().err
    assert sorted(p.name for p in tmp_path.iterdir()) == ["in.txt"]
