"""Scan every text file in a folder, shared by every front end.

The walk lists the folder first, without opening any file, and stops if it
holds more than MAX_FOLDER_FILES entries. It never follows a symbolic link
or a junction and never descends into a version control folder. Each file
it does not scan is reported with a reason. A relative path that itself
holds an identifier, or a number that passes an identifier's checksum, is
replaced by its position in the walk, so a report never prints a value.
"""

from __future__ import annotations

import os
import re
import stat
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from contextlib import suppress
from pathlib import Path
from typing import Literal

from pydantic import Field

from caesura_trace.adapters.files import (
    DEFAULT_RECEIPT,
    STAGING_PREFIX,
    SafeError,
    is_map,
    read_limit,
)
from caesura_trace.adapters.null_ner import NullNer
from caesura_trace.core.fold import FoldedText
from caesura_trace.core.models import Count, Finding, Frozen, KindKey
from caesura_trace.core.packs import Pack, kind_order
from caesura_trace.core.recognizers import CHECKSUMS
from caesura_trace.core.scan import scan
from caesura_trace.packs import DEFAULT_PACKS

MAX_FOLDER_FILES = 100_000
_VERSION_CONTROL = frozenset({".git", ".hg", ".svn"})

# Digits, with at most one space, hyphen, dot or underscore between two of them.
_NUMBER = re.compile(r"[0-9]+(?:[ ._-][0-9]+)*")
_NUMBER_GAP = re.compile(r"[ ._-]")
# A name carries no label, so a number is checked against every check the
# recognizers apply (CHECKSUMS), up to the longest such number.
_LONGEST_NUMBER = 16

SkipReason = Literal[
    "link", "version_control", "not_text", "too_large", "trace_file", "unreadable"
]
# Summary labels, in the order the summary lists them.
SKIP_LABELS: dict[SkipReason, str] = {
    "link": "symbolic links or junctions",
    "version_control": "version control folders",
    "not_text": "not UTF-8 text",
    "too_large": "over 16 MiB",
    "trace_file": "Trace's own files",
    "unreadable": "unreadable",
}


class FolderFinding(Finding):
    line: int = Field(ge=1)  # 1-based; lines end at "\n"
    column: int = Field(ge=1)  # 1-based, in characters


class FileReport(Frozen):
    # relative, "/"-separated, or "file N (its name holds an AU_TFN)", or
    # "file N (its name may hold an AU_TFN)" when only a checksum matched
    path: str
    findings: tuple[FolderFinding, ...]
    counts: dict[KindKey, Count]


class Skip(Frozen):
    path: str  # as FileReport.path
    reason: SkipReason


class FolderReport(Frozen):
    files: tuple[FileReport, ...]  # every file scanned, in walk order
    skipped: tuple[Skip, ...]  # in walk order
    counts: dict[KindKey, Count]  # totals over every file


def line_columns(
    text: str, findings: Sequence[Finding]
) -> Iterator[tuple[int, int, Finding]]:
    """Each finding with its 1-based line and column, for findings sorted by start."""
    line = 1
    cursor = 0
    line_start = 0
    for item in findings:
        line += text.count("\n", cursor, item.start)
        newline = text.rfind("\n", cursor, item.start)
        if newline >= 0:
            line_start = newline + 1
        yield line, item.start - line_start + 1, item
        cursor = item.start


def _printable(path: str) -> str:
    # A name can hold control characters or undecodable bytes; show them escaped.
    return "".join(
        char if char.isprintable() else char.encode("unicode_escape").decode("ascii")
        for char in path
    )


def with_article(kind: str) -> str:
    """The kind after "an" if it starts with a vowel letter, else after "a"."""
    return f"{'an' if kind.startswith(tuple('AEIOU')) else 'a'} {kind}"


def _numbered_kinds(path: str) -> list[str]:
    """The kinds whose checksum some number in path passes, sorted.

    The name is read as the scanner reads text: digits of any script as 0
    to 9, Unicode dashes and spaces as ASCII ones, and with and without its
    invisible characters. Each run of digits is split at its separators,
    and every stretch of whole groups up to 16 digits is checked, so a
    number beside a date or a counter in the same name is still found.
    """
    folded = FoldedText(path)
    kinds: set[str] = set()
    for view in {folded.aligned, folded.text}:
        for run in _NUMBER.finditer(view):
            groups = _NUMBER_GAP.split(run.group())
            for first in range(len(groups)):
                digits = ""
                for group in groups[first:]:
                    digits += group
                    if len(digits) > _LONGEST_NUMBER:
                        break
                    kinds.update(
                        kind for kind, valid in CHECKSUMS.items() if valid(digits)
                    )
    return sorted(kinds)


def _shown(path: str, number: int, packs: Sequence[Pack]) -> str:
    named = scan(path, packs=packs, ner=NullNer()).findings
    if named:
        return f"file {number} (its name holds {with_article(named[0].kind)})"
    kinds = _numbered_kinds(path)
    if kinds:
        held = " or ".join(with_article(kind) for kind in kinds)
        return f"file {number} (its name may hold {held})"
    return _printable(path)


def _children(path: str) -> Iterator[os.DirEntry[str]]:
    with os.scandir(path) as entries:
        return iter(sorted(entries, key=lambda entry: entry.name))


def _walk(root: Path) -> Iterator[tuple[str, str, SkipReason | None]]:
    """Every entry to report, as (relative path, path, skip reason), in order."""
    try:
        stack = [("", _children(str(root)))]
    except OSError as error:
        raise SafeError(f"{type(error).__name__}: scan folder") from None
    seen = 0
    while stack:
        prefix, entries = stack[-1]
        entry = next(entries, None)
        if entry is None:
            stack.pop()
            continue
        seen += 1
        if seen > MAX_FOLDER_FILES:
            raise SafeError(
                f"folder holds more than {MAX_FOLDER_FILES:,} files; "
                "scan a smaller folder"
            )
        relative = prefix + entry.name
        reason: SkipReason | None = None
        try:
            if entry.is_symlink() or entry.is_junction():
                reason = "link"
            elif entry.is_dir(follow_symlinks=False):
                if entry.name.casefold() in _VERSION_CONTROL:
                    reason = "version_control"
                else:
                    stack.append((relative + "/", _children(entry.path)))
                    continue
        except OSError:
            reason = "unreadable"
        yield relative, entry.path, reason


def _read(path: str, limit: int) -> bytes | SkipReason:
    """At most limit and one more byte of an ordinary file, or why not."""
    flags = os.O_RDONLY
    for name in ("O_BINARY", "O_NOFOLLOW", "O_NONBLOCK"):
        flags |= getattr(os, name, 0)
    try:
        descriptor = os.open(path, flags)
    except OSError:
        return "unreadable"
    try:
        with os.fdopen(descriptor, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                return "not_text"
            return stream.read(limit + 1)
    except OSError:
        return "unreadable"


def _text(
    path: str, receipt: os.stat_result | None, limit: int
) -> tuple[str, None] | tuple[None, SkipReason]:
    """The file's text, or the reason it is not scanned."""
    name = os.path.basename(path)
    if name.startswith(STAGING_PREFIX) or name.casefold() == DEFAULT_RECEIPT:
        return None, "trace_file"
    try:
        status = os.stat(path, follow_symlinks=False)
    except OSError:
        return None, "unreadable"
    if receipt is not None and os.path.samestat(status, receipt):
        return None, "trace_file"
    if status.st_size > limit:
        return None, "too_large"
    data = _read(path, limit)
    if isinstance(data, str):
        return None, data
    if len(data) > limit:
        return None, "too_large"
    if b"\0" in data:
        return None, "not_text"
    if is_map(data):
        return None, "trace_file"
    try:
        return data.decode("utf-8", errors="strict"), None
    except UnicodeDecodeError:
        return None, "not_text"


class FolderScan:
    """A folder scan done a few entries at a time, so a caller can stop it.

    The whole folder is listed, without opening a file, before any file is
    read; listing past MAX_FOLDER_FILES entries raises SafeError.

    on_file, if given, is handed each file's report, findings and all, as
    soon as the file is scanned. Without keep_findings, report() keeps only
    each file's path and counts, so memory does not grow with the findings
    of every file in the folder.
    """

    def __init__(
        self,
        root: Path,
        *,
        receipt: Path | None = None,
        packs: Sequence[Pack] = DEFAULT_PACKS,
        on_file: Callable[[FileReport], None] | None = None,
        keep_findings: bool = True,
    ) -> None:
        self._packs = packs
        self._on_file = on_file
        self._keep_findings = keep_findings
        self._entries = _walk(root)
        self._listed: list[tuple[str, str, SkipReason | None]] = []
        self._receipt: os.stat_result | None = None
        with suppress(OSError):
            self._receipt = None if receipt is None else os.stat(receipt)
        self._limit = read_limit("scan input")
        self._files: list[FileReport] = []
        self._sources: list[Path] = []
        self._skipped: list[Skip] = []
        self._totals: Counter[str] = Counter()
        self.listing = True
        self.scanned = 0  # entries listed so far that were scanned or skipped
        self.characters = 0  # characters of text scanned so far

    @property
    def listed(self) -> int:
        return len(self._listed)

    @property
    def done(self) -> bool:
        return not self.listing and self.scanned == len(self._listed)

    def advance(self, steps: int) -> bool:
        """List or scan up to steps more entries; True once every one is done."""
        for _ in range(steps):
            if self.listing:
                entry = next(self._entries, None)
                if entry is None:
                    self.listing = False
                else:
                    self._listed.append(entry)
            elif not self.done:
                self._scan_next()
            else:
                break
        return self.done

    def _scan_next(self) -> None:
        relative, path, reason = self._listed[self.scanned]
        self.scanned += 1
        shown = _shown(relative, self.scanned, self._packs)
        text = None
        if reason is None:
            text, reason = _text(path, self._receipt, self._limit)
        if text is None:
            self._skipped.append(Skip(path=shown, reason=reason or "unreadable"))
            return
        found = scan(text, packs=self._packs, ner=NullNer())
        self.characters += len(text)
        self._totals.update(found.counts)
        counted = FileReport(path=shown, findings=(), counts=found.counts)
        if self._keep_findings or self._on_file is not None:
            findings = tuple(
                FolderFinding(**item.model_dump(), line=line, column=column)
                for line, column, item in line_columns(text, found.findings)
            )
            report = FileReport(path=shown, findings=findings, counts=found.counts)
            if self._on_file is not None:
                self._on_file(report)
            if self._keep_findings:
                counted = report
        self._files.append(counted)
        self._sources.append(Path(path))

    def source(self, index: int) -> Path:
        """Where the report's file at index is; its name may hold a value."""
        return self._sources[index]

    def report(self) -> FolderReport:
        """The report so far: every file once the scan is done."""
        order = {kind: index for index, kind in enumerate(kind_order(self._packs))}
        counts = dict(
            sorted(
                self._totals.items(),
                key=lambda pair: order.get(pair[0], len(order)),
            )
        )
        return FolderReport(
            files=tuple(self._files), skipped=tuple(self._skipped), counts=counts
        )


def scan_folder(
    root: Path,
    *,
    receipt: Path | None = None,
    packs: Sequence[Pack] = DEFAULT_PACKS,
    on_file: Callable[[FileReport], None] | None = None,
) -> FolderReport:
    """Scan every UTF-8 text file under root; receipt, if it exists, is skipped.

    With on_file, each file's findings go to it as the file is scanned, and
    the report keeps only each file's path and counts (see FolderScan).
    """
    folder = FolderScan(
        root,
        receipt=receipt,
        packs=packs,
        on_file=on_file,
        keep_findings=on_file is None,
    )
    while not folder.advance(MAX_FOLDER_FILES):
        pass
    return folder.report()


def folder_summary(report: FolderReport) -> str:
    """Files scanned, files with findings, and skips by reason, without names."""
    scanned = len(report.files)
    found = sum(1 for item in report.files if item.counts)
    noun = "file" if scanned == 1 else "files"
    message = (
        f"{scanned} {noun} scanned, {found} with findings, "
        f"{len(report.skipped)} skipped"
    )
    reasons = Counter(item.reason for item in report.skipped)
    detail = ", ".join(
        f"{label}: {reasons[reason]}"
        for reason, label in SKIP_LABELS.items()
        if reasons[reason]
    )
    return f"{message} ({detail})" if detail else message
