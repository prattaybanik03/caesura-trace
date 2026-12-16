"""Scan every text file in a folder, shared by every front end.

The walk lists the folder first, without opening any file, and stops if it
holds more than MAX_FOLDER_FILES entries. It never follows a symbolic link
or a junction and never descends into a version control folder. Each file
it does not scan is reported with a reason. A relative path that itself
holds an identifier is replaced by its position in the walk, so a report
never prints a value.
"""

from __future__ import annotations

import os
import stat
from collections import Counter
from collections.abc import Iterator, Sequence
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
from caesura_trace.core.models import Count, Finding, Frozen, KindKey
from caesura_trace.core.packs import Pack, kind_order
from caesura_trace.core.scan import scan
from caesura_trace.packs import DEFAULT_PACKS

MAX_FOLDER_FILES = 100_000
_VERSION_CONTROL = frozenset({".git", ".hg", ".svn"})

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
    path: str  # relative, "/"-separated, or "file N (its name holds a KIND)"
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


def _shown(path: str, number: int, packs: Sequence[Pack]) -> str:
    named = scan(path, packs=packs, ner=NullNer()).findings
    if named:
        return f"file {number} (its name holds a {named[0].kind})"
    return _printable(path)


def _children(path: str) -> Iterator[os.DirEntry[str]]:
    with os.scandir(path) as entries:
        return iter(sorted(entries, key=lambda entry: entry.name))


def _walk(root: Path) -> list[tuple[str, str, SkipReason | None]]:
    """Every entry to report, as (relative path, path, skip reason), in order."""
    try:
        stack = [("", _children(str(root)))]
    except OSError as error:
        raise SafeError(f"{type(error).__name__}: scan folder") from None
    listed: list[tuple[str, str, SkipReason | None]] = []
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
        listed.append((relative, entry.path, reason))
    return listed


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


def scan_folder(
    root: Path, *, receipt: Path | None = None, packs: Sequence[Pack] = DEFAULT_PACKS
) -> FolderReport:
    """Scan every UTF-8 text file under root; receipt, if it exists, is skipped."""
    listed = _walk(root)
    receipt_status = None
    with suppress(OSError):
        receipt_status = None if receipt is None else os.stat(receipt)
    limit = read_limit("scan input")
    files: list[FileReport] = []
    skipped: list[Skip] = []
    totals: Counter[str] = Counter()
    for number, (relative, path, reason) in enumerate(listed, start=1):
        shown = _shown(relative, number, packs)
        text = None
        if reason is None:
            text, reason = _text(path, receipt_status, limit)
        if text is None:
            skipped.append(Skip(path=shown, reason=reason or "unreadable"))
            continue
        found = scan(text, packs=packs, ner=NullNer())
        totals.update(found.counts)
        files.append(
            FileReport(
                path=shown,
                findings=tuple(
                    FolderFinding(**item.model_dump(), line=line, column=column)
                    for line, column, item in line_columns(text, found.findings)
                ),
                counts=found.counts,
            )
        )
    order = {kind: index for index, kind in enumerate(kind_order(packs))}
    counts = dict(
        sorted(totals.items(), key=lambda pair: order.get(pair[0], len(order)))
    )
    return FolderReport(files=tuple(files), skipped=tuple(skipped), counts=counts)


def folder_summary(report: FolderReport) -> str:
    """Files scanned, files with findings, and skips by reason, without names."""
    scanned = len(report.files)
    found = sum(1 for item in report.files if item.findings)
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
