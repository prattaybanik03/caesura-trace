"""SYNTHETIC: folder scans over files holding generated values."""

from __future__ import annotations

import io
import os
import random
import sys
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

import pytest

from caesura_trace.adapters import folders
from caesura_trace.adapters.files import MAX_RESTORED_BYTES, SafeError, map_data
from caesura_trace.adapters.folders import FolderScan, folder_summary, scan_folder
from caesura_trace.core.models import TokenMap
from caesura_trace.core.packs import kind_order
from caesura_trace.core.recognizers import CHECKSUMS
from caesura_trace.packs import DEFAULT_PACKS
from tests.trace.test_checksums import (
    make_abn,
    make_acn,
    make_ihi,
    make_medicare,
    make_tfn,
)
from tests.trace.test_recognizers import written_forms

FORMS = written_forms(31)
EMAIL = FORMS["EMAIL"][0][1]
TFN = FORMS["AU_TFN"][2][1]


MAKERS: dict[str, Callable[[random.Random], str]] = {
    "AU_ABN": make_abn,
    "AU_ACN": make_acn,
    "AU_IHI": make_ihi,
    "AU_MEDICARE": make_medicare,
    "AU_MEDICARE_IRN": lambda rng: make_medicare(rng, irn=True),
    "AU_TFN": make_tfn,
}


def passing(value: str) -> list[str]:
    """The kinds whose check the digits pass, sorted."""
    return sorted(kind for kind, valid in CHECKSUMS.items() if valid(value))


def numbered(maker: str, seed: int, kinds: Sequence[str] = ()) -> str:
    """A generated number whose passing checks are exactly kinds (or its own)."""
    rng = random.Random(seed)
    wanted = list(kinds) or [maker.removesuffix("_IRN")]
    while True:
        value = MAKERS[maker](rng)
        if passing(value) == wanted:
            return value


def grouped(value: str, sep: str) -> str:
    return sep.join(value[index : index + 3] for index in range(0, len(value), 3))


def write(path: Path, data: str | bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode() if isinstance(data, str) else data)
    return path


def record_opens(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    opened: list[str] = []
    real_open = os.open

    def recording(path: str, flags: int, *args: int) -> int:
        opened.append(str(path))
        return real_open(path, flags, *args)

    monkeypatch.setattr(os, "open", recording)
    return opened


def test_walk_is_sorted_and_finds_lines_and_columns(tmp_path: Path) -> None:
    write(tmp_path / "b.txt", f"first\n  {EMAIL}\n")
    write(tmp_path / "b" / "inner.txt", f"TFN: {TFN}")
    write(tmp_path / "a.txt", "nothing here")
    write(tmp_path / "c" / "d" / "deep.md", f"{EMAIL} and {EMAIL}")
    report = scan_folder(tmp_path)
    assert [item.path for item in report.files] == [
        "a.txt",
        "b/inner.txt",
        "b.txt",
        "c/d/deep.md",
    ]
    assert report.skipped == ()
    clean, inner, outer, deep = report.files
    assert clean.findings == ()
    assert clean.counts == {}
    assert [(f.line, f.column, f.kind) for f in outer.findings] == [(2, 3, "EMAIL")]
    assert [(f.line, f.column, f.kind) for f in inner.findings] == [(1, 6, "AU_TFN")]
    assert deep.counts == {"EMAIL": 2}
    assert report.counts == {"AU_TFN": 1, "EMAIL": 3}
    assert scan_folder(tmp_path) == report
    assert folder_summary(report) == "4 files scanned, 3 with findings, 0 skipped"


def test_a_scan_in_steps_lists_everything_before_it_reads_a_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tmp_path / "a.txt", EMAIL)
    write(tmp_path / "b.bin", b"\0")
    write(tmp_path / "c" / "d.txt", f"{EMAIL} {TFN}")
    opened = record_opens(monkeypatch)
    folder = FolderScan(tmp_path)
    assert folder.advance(3) is False
    assert (folder.listing, folder.listed, folder.scanned) == (True, 3, 0)
    assert opened == []
    assert folder.advance(1) is False
    assert (folder.listing, folder.listed, folder.scanned) == (False, 3, 0)
    assert folder.advance(1) is False
    assert folder.scanned == 1
    assert opened == [str(tmp_path / "a.txt")]
    assert [item.path for item in folder.report().files] == ["a.txt"]
    assert folder.advance(100) is True
    assert folder.done
    assert folder.advance(1) is True
    assert folder.report() == scan_folder(tmp_path)
    assert [folder.source(index) for index in range(2)] == [
        tmp_path / "a.txt",
        tmp_path / "c" / "d.txt",
    ]


def test_each_skip_reason_is_counted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tmp_path / ".git" / "config", EMAIL)
    write(tmp_path / "sub" / ".svn" / "entries", EMAIL)
    write(tmp_path / ".hg" / "store", EMAIL)
    write(tmp_path / "binary.dat", f"{EMAIL}\0".encode())
    write(tmp_path / "latin.txt", EMAIL.encode() + b"\xff")
    with (tmp_path / "large.txt").open("wb") as large:
        large.truncate(MAX_RESTORED_BYTES + 1)
    token_map = TokenMap(tag="K7QW2M", tokens={"[EMAIL_1_K7QW2M]": EMAIL})
    write(tmp_path / "notes.json", map_data(token_map))
    write(tmp_path / "caesura_audit.jsonl", EMAIL)
    receipt = write(tmp_path / "sub" / "log.jsonl", EMAIL)
    write(tmp_path / ".caesura-staged", EMAIL)
    write(tmp_path / "locked.txt", EMAIL)
    write(tmp_path / "shut" / "inside.txt", EMAIL)
    write(tmp_path / "plain.txt", EMAIL)
    real_open, real_scandir = os.open, os.scandir

    def deny_open(path: str, flags: int, *args: int) -> int:
        if Path(path).name == "locked.txt":
            raise PermissionError("synthetic")
        return real_open(path, flags, *args)

    def deny_scandir(path: str) -> object:
        if Path(path).name == "shut":
            raise PermissionError("synthetic")
        return real_scandir(path)

    monkeypatch.setattr(os, "open", deny_open)
    monkeypatch.setattr(os, "scandir", deny_scandir)
    report = scan_folder(tmp_path, receipt=receipt)
    assert [item.path for item in report.files] == ["plain.txt"]
    assert report.counts == {"EMAIL": 1}
    assert {item.path: item.reason for item in report.skipped} == {
        ".caesura-staged": "trace_file",
        ".git": "version_control",
        ".hg": "version_control",
        "binary.dat": "not_text",
        "caesura_audit.jsonl": "trace_file",
        "large.txt": "too_large",
        "latin.txt": "not_text",
        "locked.txt": "unreadable",
        "notes.json": "trace_file",
        "shut": "unreadable",
        "sub/.svn": "version_control",
        "sub/log.jsonl": "trace_file",
    }
    assert folder_summary(report) == (
        "1 file scanned, 1 with findings, 12 skipped (version control folders: 3, "
        "not UTF-8 text: 2, over 16 MiB: 1, Trace's own files: 4, unreadable: 2)"
    )


def test_a_file_past_the_limit_is_read_no_further(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The file grows after the size check: the read still stops at limit + 1.
    write(tmp_path / "grows.txt", "x" * 64)
    monkeypatch.setattr(folders, "read_limit", lambda role: 16)
    reads: list[int] = []

    class Counted(io.FileIO):
        def read(self, size: int | None = -1) -> bytes:
            reads.append(-1 if size is None else size)
            return super().read(size) or b""

    real_stat = os.stat

    def small_stat(path: str, **kwargs: bool) -> os.stat_result:
        status = real_stat(path, **kwargs)
        return os.stat_result((*status[:6], 1, *status[7:10]))

    monkeypatch.setattr(os, "fdopen", lambda fd, mode: Counted(fd, "r"))
    monkeypatch.setattr(os, "stat", small_stat)
    report = scan_folder(tmp_path)
    assert [(s.path, s.reason) for s in report.skipped] == [("grows.txt", "too_large")]
    assert reads == [17]


def test_more_files_than_the_limit_stops_before_reading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for index in range(4):
        write(tmp_path / f"file{index}.txt", EMAIL)
    monkeypatch.setattr(folders, "MAX_FOLDER_FILES", 3)
    opened = record_opens(monkeypatch)
    with pytest.raises(SafeError) as raised:
        scan_folder(tmp_path)
    assert str(raised.value) == (
        "folder holds more than 3 files; scan a smaller folder"
    )
    assert opened == []
    monkeypatch.setattr(folders, "MAX_FOLDER_FILES", 4)
    assert len(scan_folder(tmp_path).files) == 4


def test_a_scan_in_steps_stops_at_the_limit_while_listing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for index in range(4):
        write(tmp_path / f"file{index}.txt", EMAIL)
    monkeypatch.setattr(folders, "MAX_FOLDER_FILES", 3)
    opened = record_opens(monkeypatch)
    folder = FolderScan(tmp_path)
    assert folder.advance(3) is False
    with pytest.raises(SafeError, match="more than 3 files"):
        folder.advance(1)
    assert opened == []


def test_a_name_holding_an_identifier_is_shown_by_position(tmp_path: Path) -> None:
    write(tmp_path / "a.txt", EMAIL)
    write(tmp_path / f"{TFN}.txt", EMAIL)
    write(tmp_path / "people" / EMAIL / "note.txt", "clean")
    write(tmp_path / f"{TFN}.bin", b"\0")
    report = scan_folder(tmp_path)
    # Digits sort before letters: the two numbered names come first.
    assert [item.path for item in report.files] == [
        "file 2 (its name holds an AU_TFN)",
        "a.txt",
        "file 4 (its name holds an EMAIL)",
    ]
    assert [item.path for item in report.skipped] == [
        "file 1 (its name holds an AU_TFN)"
    ]
    dumped = report.model_dump_json() + repr(report) + folder_summary(report)
    assert TFN not in dumped
    assert EMAIL not in dumped


def test_a_bare_checksum_valid_number_in_a_name_is_masked(tmp_path: Path) -> None:
    tfn = numbered("AU_TFN", 41)
    write(tmp_path / f"{tfn}.txt", EMAIL)
    write(tmp_path / f"{tfn}.bin", b"\0")
    report = scan_folder(tmp_path)
    assert [item.path for item in report.skipped] == [
        "file 1 (its name may hold an AU_TFN)"
    ]
    assert [item.path for item in report.files] == [
        "file 2 (its name may hold an AU_TFN)"
    ]
    assert tfn not in report.model_dump_json() + repr(report)


@pytest.mark.parametrize(
    "sep", ["", " ", "-", ".", "_"], ids=["bare", "space", "hyphen", "dot", "under"]
)
@pytest.mark.parametrize("maker", sorted(MAKERS))
def test_a_name_with_a_checksum_valid_number_never_shows_it(
    tmp_path: Path, maker: str, sep: str
) -> None:
    kind = maker.removesuffix("_IRN")
    value = numbered(maker, 43)
    write(tmp_path / f"{grouped(value, sep)}.txt", "clean")
    write(tmp_path / "z" / f"{grouped(value, sep)}.bin", b"\0")
    report = scan_folder(tmp_path)
    article = folders.with_article(kind)
    (scanned,) = report.files
    (skipped,) = report.skipped
    for number, shown in enumerate((scanned.path, skipped.path), start=1):
        assert shown.startswith(f"file {number} (its name ")
        if sep in (".", "_"):  # the scanner reads no number here; the checks do
            # A stretch of the groups may pass another check too: both are named.
            assert shown.startswith(f"file {number} (its name may hold ")
            assert f"{article} " in shown or shown.endswith(f"{article})")
    dumped = report.model_dump_json() + repr(report)
    assert value not in dumped
    assert grouped(value, sep) not in dumped


def test_a_number_passing_two_checks_names_both_kinds(tmp_path: Path) -> None:
    value = numbered("AU_TFN", 47, kinds=["AU_ACN", "AU_TFN"])
    write(tmp_path / f"{value}.txt", "clean")
    (scanned,) = scan_folder(tmp_path).files
    assert scanned.path == "file 1 (its name may hold an AU_ACN or an AU_TFN)"


def test_a_number_among_other_digits_or_in_a_folder_name_is_masked(
    tmp_path: Path,
) -> None:
    tfn = numbered("AU_TFN", 53)
    write(tmp_path / f"2026-12-16_{tfn}_v2.txt", "clean")
    write(tmp_path / f"x{tfn}" / "note.txt", "clean")
    report = scan_folder(tmp_path)
    for number, item in enumerate(report.files, start=1):
        assert item.path.startswith(f"file {number} (its name may hold ")
        assert "an AU_TFN" in item.path
    assert tfn not in report.model_dump_json()


def test_numbers_that_pass_no_check_stay_visible(tmp_path: Path) -> None:
    tfn = numbered("AU_TFN", 59)
    near = next(
        tfn[:-1] + digit for digit in "0123456789" if not passing(tfn[:-1] + digit)
    )
    names = [
        f"{near}.txt",
        f"{grouped(near, '_')}.txt",
        "notes 20261216.txt",
        "release v1.2.3.txt",
        "scan_00042.txt",
    ]
    for name in names:
        write(tmp_path / name, "clean")
    report = scan_folder(tmp_path)
    assert sorted(item.path for item in report.files) == sorted(names)


@pytest.mark.parametrize("kind", kind_order(DEFAULT_PACKS))
def test_each_kind_takes_the_article_its_first_letter_calls_for(kind: str) -> None:
    article = "an" if kind[0] in "AEIOU" else "a"
    assert folders.with_article(kind) == f"{article} {kind}"


def test_articles_for_vowel_and_consonant_kinds() -> None:
    assert folders.with_article("AU_TFN") == "an AU_TFN"
    assert folders.with_article("EMAIL") == "an EMAIL"
    assert folders.with_article("DOB") == "a DOB"
    assert folders.with_article("NAME") == "a NAME"


def test_names_that_cannot_be_printed_are_escaped() -> None:
    assert folders._printable("bell\a.txt") == "bell\\x07.txt"
    assert folders._printable("raw\udcff.txt") == "raw\\udcff.txt"
    assert folders._printable("Résumé notes.txt") == "Résumé notes.txt"


def stand_in_links(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    """Report the entry called name as a symbolic link, as the system would."""
    real_scandir = os.scandir

    class Linked:
        def __init__(self, entry: os.DirEntry[str]) -> None:
            self.name, self.path = entry.name, entry.path

        def is_symlink(self) -> bool:
            return True

        def is_junction(self) -> bool:
            return False

        def is_dir(self, *, follow_symlinks: bool = True) -> bool:
            return False

    @contextmanager
    def scandir(path: str) -> Iterator[list[object]]:
        with real_scandir(path) as entries:
            yield [Linked(e) if e.name == name else e for e in entries]

    monkeypatch.setattr(os, "scandir", scandir)


def test_links_and_junctions_are_skipped_and_never_followed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    outside = tmp_path / "outside"
    write(outside / "secret.txt", EMAIL)
    root = tmp_path / "root"
    write(root / "plain.txt", "clean")
    if sys.platform == "win32":
        import _winapi

        # A junction needs no privilege, so this runs on every Windows system.
        _winapi.CreateJunction(str(outside), str(root / "folder-link"))
    else:
        (root / "folder-link").symlink_to(outside, target_is_directory=True)
    try:
        (root / "file-link.txt").symlink_to(outside / "secret.txt")
    except OSError:
        # Windows without the symbolic link privilege: a file holding the value,
        # reported as a link, fails the same way if the walk reads it.
        write(root / "file-link.txt", EMAIL)
        stand_in_links(monkeypatch, "file-link.txt")
    opened = record_opens(monkeypatch)
    report = scan_folder(root)
    assert [item.path for item in report.files] == ["plain.txt"]
    assert [(s.path, s.reason) for s in report.skipped] == [
        ("file-link.txt", "link"),
        ("folder-link", "link"),
    ]
    assert report.counts == {}
    assert opened == [str(root / "plain.txt")]


def test_the_walk_reads_only_inside_the_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tmp_path / "beside.txt", EMAIL)
    root = tmp_path / "root"
    write(root / "a.txt", EMAIL)
    write(root / "deep" / "b.txt", EMAIL)
    opened = record_opens(monkeypatch)
    report = scan_folder(root)
    assert report.counts == {"EMAIL": 2}
    assert len(opened) == 2
    assert all(Path(path).resolve().is_relative_to(root.resolve()) for path in opened)


def test_an_unreadable_folder_is_a_safe_error(tmp_path: Path) -> None:
    with pytest.raises(SafeError, match=r"^FileNotFoundError: scan folder$"):
        scan_folder(tmp_path / "absent")


def test_a_scan_that_hands_on_each_file_keeps_only_its_counts(tmp_path: Path) -> None:
    write(tmp_path / "a.txt", f"{EMAIL} and {EMAIL}")
    write(tmp_path / "b.txt", f"TFN: {TFN}")
    seen: list[folders.FileReport] = []
    report = scan_folder(tmp_path, on_file=seen.append)
    full = scan_folder(tmp_path)
    assert seen == list(full.files)
    assert [(item.path, item.findings, item.counts) for item in report.files] == [
        (item.path, (), item.counts) for item in full.files
    ]
    assert report.counts == full.counts
    assert folder_summary(report) == folder_summary(full)
    folder = FolderScan(tmp_path, keep_findings=False)
    assert folder.advance(100) is True
    assert folder.report() == report
