"""SYNTHETIC: scanning a folder from the window's presenter, without a display.

Every value comes from the seeded generators.
"""

from __future__ import annotations

import json
from pathlib import Path
from random import Random

import pytest

from caesura_trace.adapters import folders
from caesura_trace.adapters.files import SafeError, map_data
from caesura_trace.core.models import TokenMap
from caesura_trace.ui import presenter as presenter_module
from caesura_trace.ui.presenter import Presenter, attempt
from tests.trace import synthetic_names
from tests.trace.test_cli_folders import dense_text, peaks_by_file_count
from tests.trace.test_folders import numbered
from tests.trace.test_recognizers import written_forms

FORMS = written_forms(37)
EMAIL = FORMS["EMAIL"][0][1]
TFN = FORMS["AU_TFN"][2][1]
WRITTEN = "nothing was written (no receipt)"
NAMES = "names are found only where the text labels them"


def write(path: Path, data: str | bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode() if isinstance(data, str) else data)
    return path


def sample_folder(root: Path) -> Path:
    write(root / ".git" / "config", EMAIL)
    write(root / f"{TFN}.txt", EMAIL)
    write(root / "a.txt", f"{EMAIL} and {TFN}")
    write(root / "b.bin", b"\0")
    write(root / "clean.txt", "nothing here")
    return root


def finish(presenter: Presenter, steps: int = 50) -> list[str]:
    """Step the scan to its end; every status message on the way."""
    messages: list[str] = []
    for _ in range(1000):
        if not presenter.folder_running:
            return messages
        messages.append(presenter.folder_step(steps))
    pytest.fail("the folder scan did not finish")


def tree(root: Path) -> dict[str, bytes | None]:
    return {
        path.relative_to(root).as_posix(): None if path.is_dir() else path.read_bytes()
        for path in sorted(root.rglob("*"))
    }


def test_a_folder_lists_files_with_findings_and_skips_by_reason(
    tmp_path: Path,
) -> None:
    logs: list[str] = []
    presenter = Presenter(log=logs.append)
    first = presenter.start_folder(sample_folder(tmp_path))
    assert presenter.folder_running
    assert "nothing is written" in first
    messages = finish(presenter)
    assert [row.label for row in presenter.folder_rows] == [
        "file 2 (its name holds an AU_TFN): EMAIL 1",
        "a.txt: AU_TFN 1, EMAIL 1",
    ]
    assert messages[-1] == (
        "3 files scanned, 2 with findings, 2 skipped (version control folders: 1, "
        f"not UTF-8 text: 1); {WRITTEN}"
    )
    records = [json.loads(line) for line in logs]
    assert [(r["action"], r["counts"], r["error"]) for r in records] == [
        ("scan folder", {"AU_TFN": 1, "EMAIL": 2}, None)
    ]
    assert records[0]["cancelled"] is False
    rows = [row.label for row in presenter.folder_rows]
    for text in [first, *messages, *rows, *logs]:
        assert TFN not in text
        assert EMAIL not in text
        assert str(tmp_path) not in text


def test_a_bare_number_in_a_name_is_masked_in_the_list(tmp_path: Path) -> None:
    tfn = numbered("AU_TFN", 67)
    write(tmp_path / f"{tfn}.txt", EMAIL)
    logs: list[str] = []
    presenter = Presenter(log=logs.append)
    first = presenter.start_folder(tmp_path)
    messages = finish(presenter)
    rows = [row.label for row in presenter.folder_rows]
    assert rows == ["file 1 (its name may hold an AU_TFN): EMAIL 1"]
    presenter.open_listed(0)
    assert presenter.source_label == "file 1 (its name may hold an AU_TFN)"
    for text in [first, *messages, *rows, *logs, presenter.source_label]:
        assert tfn not in text


def test_a_listed_file_opens_in_the_main_view_under_its_masked_name(
    tmp_path: Path,
) -> None:
    presenter = Presenter(log=lambda line: None)
    presenter.start_folder(sample_folder(tmp_path))
    finish(presenter)
    message = presenter.open_listed(0)
    assert presenter.source_label == "file 2 (its name holds an AU_TFN)"
    assert presenter.source_text == EMAIL
    assert message == "1 finding: EMAIL 1"
    assert TFN not in message
    presenter.open_listed(1)
    assert presenter.source_label == "a.txt"
    assert presenter.summary() == "2 findings: AU_TFN 1, EMAIL 1"
    presenter.redact()
    assert TFN not in presenter.result_text


def test_a_listed_file_is_opened_with_the_rules_of_open_file(tmp_path: Path) -> None:
    presenter = Presenter(log=lambda line: None)
    presenter.start_folder(sample_folder(tmp_path))
    finish(presenter)
    # Replaced by a token map after the scan: refused, as Open file… refuses it.
    token_map = TokenMap(tag="K7QW2M", tokens={"[EMAIL_1_K7QW2M]": EMAIL})
    write(tmp_path / "a.txt", map_data(token_map))
    _, listed = attempt(lambda: presenter.open_listed(1))
    _, opened = attempt(lambda: presenter.open_file(tmp_path / "a.txt"))
    assert listed is not None
    assert listed == opened
    assert presenter.source_label == "Nothing open"


def test_progress_is_shown_step_by_step_and_a_scan_can_be_cancelled(
    tmp_path: Path,
) -> None:
    for index in range(3):
        write(tmp_path / f"note{index}.txt", EMAIL)
    logs: list[str] = []
    presenter = Presenter(log=logs.append)
    presenter.start_folder(tmp_path)
    steps = [presenter.folder_step(1) for _ in range(5)]
    assert [step.split(";")[0] for step in steps] == [
        "Listing the folder: 1 found",
        "Listing the folder: 2 found",
        "Listing the folder: 3 found",
        "Scanning the folder: 0 of 3",
        "Scanning the folder: 1 of 3",
    ]
    assert presenter.cancel_folder() == "Folder scan cancelled; nothing was written."
    assert not presenter.folder_running
    assert presenter.folder_rows == ()
    with pytest.raises(SafeError, match="no folder scan is running"):
        presenter.folder_step()
    assert presenter.cancel_folder() == "No folder scan is running."
    records = [json.loads(line) for line in logs]
    assert [(r["action"], r["cancelled"], r["error"]) for r in records] == [
        ("scan folder", True, None)
    ]


def test_a_new_scan_replaces_the_list_of_the_last(tmp_path: Path) -> None:
    presenter = Presenter(log=lambda line: None)
    presenter.start_folder(sample_folder(tmp_path / "first"))
    finish(presenter)
    assert len(presenter.folder_rows) == 2
    write(tmp_path / "second" / "only.txt", EMAIL)
    presenter.start_folder(tmp_path / "second")
    assert not presenter.folder_rows
    finish(presenter)
    assert [row.label for row in presenter.folder_rows] == ["only.txt: EMAIL 1"]


def test_scanning_a_folder_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        pytest.fail("the folder scan wrote a file")

    for name in ("publish", "publish_pair", "append_receipt"):
        monkeypatch.setattr(presenter_module, name, refuse)
    folder = sample_folder(tmp_path / "scanned")
    before = tree(folder)
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    presenter = Presenter(log=lambda line: None)
    presenter.start_folder(folder)
    messages = finish(presenter, steps=1)
    presenter.open_listed(1)
    assert messages[-1].endswith(WRITTEN)
    assert tree(folder) == before
    assert list(work.iterdir()) == []


def test_the_adapter_limit_stops_the_window_scan_before_reading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for index in range(3):
        write(tmp_path / f"file{index}.txt", EMAIL)
    monkeypatch.setattr(folders, "MAX_FOLDER_FILES", 2)
    logs: list[str] = []
    presenter = Presenter(log=logs.append)
    presenter.start_folder(tmp_path)
    _, failure = attempt(lambda: finish(presenter, steps=1))
    assert failure == "folder holds more than 2 files; scan a smaller folder"
    assert not presenter.folder_running
    assert presenter.folder_rows == ()
    assert json.loads(logs[-1])["error"] == "SafeError"


def test_only_a_local_folder_can_be_scanned(tmp_path: Path) -> None:
    presenter = Presenter(log=lambda line: None)
    with pytest.raises(SafeError, match="choose a folder, not a file"):
        presenter.start_folder(write(tmp_path / "one.txt", EMAIL))
    with pytest.raises(SafeError, match="network and device paths are refused"):
        presenter.start_folder(Path("//server/share"))
    assert not presenter.folder_running


def test_a_folder_scan_that_finds_a_name_says_where_names_are_found(
    tmp_path: Path,
) -> None:
    name = synthetic_names.full(Random(29))
    write(tmp_path / "c.txt", f"Name: {name}\n")
    presenter = Presenter(log=lambda line: None)
    presenter.start_folder(tmp_path)
    messages = finish(presenter)
    assert NAMES in messages[-1]
    assert messages[-1].endswith(WRITTEN)
    assert all(name not in text for text in messages)


def test_a_folder_scan_without_names_adds_no_names_note(tmp_path: Path) -> None:
    presenter = Presenter(log=lambda line: None)
    presenter.start_folder(sample_folder(tmp_path))
    assert NAMES not in finish(presenter)[-1]


def test_window_scan_memory_does_not_grow_with_the_number_of_files(
    tmp_path: Path,
) -> None:
    def scan(root: Path) -> None:
        presenter = Presenter(log=lambda line: None)
        presenter.start_folder(root)
        finish(presenter)

    one, four = peaks_by_file_count(tmp_path, scan)
    assert four < 1.5 * one


def test_a_step_stops_once_it_has_read_enough_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(presenter_module, "FOLDER_TICK_CHARS", 2_000)
    text = dense_text(47, 1_001)
    for index in range(4):
        write(tmp_path / f"part{index}.txt", text)
    presenter = Presenter(log=lambda line: None)
    presenter.start_folder(tmp_path)
    first = presenter.folder_step()
    assert first.split(";")[0] == "Scanning the folder: 2 of 4"
    assert presenter.folder_step().endswith(WRITTEN)
    assert not presenter.folder_running


def test_a_step_stops_once_its_time_is_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for index in range(6):
        write(tmp_path / f"note{index}.txt", EMAIL)
    ticks = iter(range(1000))
    # Each reading of the clock moves it on 0.6 of a step's time: two a step.
    tick = presenter_module.FOLDER_TICK_SECONDS * 0.6

    monkeypatch.setattr(presenter_module, "monotonic", lambda: next(ticks) * tick)
    presenter = Presenter(log=lambda line: None)
    presenter.start_folder(tmp_path)
    steps = [presenter.folder_step().split(";")[0] for _ in range(3)]
    assert steps == [
        "Listing the folder: 2 found",
        "Listing the folder: 4 found",
        "Listing the folder: 6 found",
    ]
