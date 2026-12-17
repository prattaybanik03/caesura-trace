"""Everything the desktop window does, without a window, so it runs headless.

Open the sample or a file, or take typed or pasted text, scan it, redact
it, restore a redacted file or an AI's reply, and save results with the
command line's file guarantees. A folder is scanned a few entries at a
time, so the window can redraw and stop it between steps; that writes
nothing. A step ends after FOLDER_STEPS entries, FOLDER_TICK_SECONDS or
FOLDER_TICK_CHARS characters of text, whichever comes first, and always
covers at least one entry: one large file still holds the window while it
is scanned.
Values appear only in the texts the view shows. Messages, logs and receipts
hold none, and the map is never shown.
"""

from __future__ import annotations

import json
import sys
import uuid
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from types import TracebackType
from typing import Literal

from pydantic import ValidationError

from caesura_trace.adapters.clock import SystemClock
from caesura_trace.adapters.demo import demo_text
from caesura_trace.adapters.files import (
    MAX_RESTORED_BYTES,
    MapExists,
    SafeError,
    append_receipt,
    check_distinct,
    check_local_paths,
    check_map_folder,
    check_new_paths,
    check_receipt,
    collision_message,
    fit_restored_output,
    is_map,
    leftover_warning,
    map_data,
    new_tag,
    publish,
    publish_pair,
    read_input_file,
    read_map,
    restore_summary,
)
from caesura_trace.adapters.folders import FolderScan, folder_summary
from caesura_trace.adapters.null_ner import NullNer
from caesura_trace.core.errors import safe_errors
from caesura_trace.core.models import Finding, TokenMap
from caesura_trace.core.names import NAME_KIND
from caesura_trace.core.packs import kind_order, policy_version
from caesura_trace.core.redact import TokenCollision, TokenMismatch, redact, rehydrate
from caesura_trace.core.scan import scan
from caesura_trace.packs import DEFAULT_PACKS

RECEIPT_NAME = "caesura_audit.jsonl"
SAMPLE_SEED = 1
MAP_WARNING = (
    "The map file holds the original values. Keep it on this machine, in a "
    "private folder, and delete it when done."
)

# The most text the window works on, in UTF-8 bytes: what rehydrate restores.
MAX_TEXT_BYTES = MAX_RESTORED_BYTES
NOTHING_SAVED = "nothing was saved"
CLOSE_QUESTION = (
    "The map for this redaction is only in memory. Without it, a reply that "
    "arrives later cannot be restored. Close anyway?"
)
NO_MAP = (
    "no redaction was made in this window; choose the map saved with the "
    "redaction the reply answers"
)

# At most this many entries, seconds or characters of text scanned between
# two redraws of the window, whichever is reached first.
FOLDER_STEPS = 50
FOLDER_TICK_SECONDS = 0.1
FOLDER_TICK_CHARS = 256 * 1024
FOLDER_NOTHING_WRITTEN = "nothing was written (no receipt)"
FOLDER_NAMES_NOTE = "names are found only where the text labels them"

Confirm = Callable[[str], bool]


@dataclass(frozen=True)
class Segment:
    """A piece of the shown text: the user's text, a finding, or its kind."""

    text: str
    role: Literal["plain", "finding", "label"]
    kind: str | None = None


@dataclass(frozen=True)
class Copied:
    """Text for the clipboard, and a message about it that holds no value."""

    text: str
    message: str


@dataclass(frozen=True)
class FolderRow:
    """A scanned file with findings: its name, masked if it holds a value."""

    name: str
    counts: dict[str, int]

    @property
    def kinds(self) -> str:
        return ", ".join(f"{k} {n}" for k, n in sorted(self.counts.items()))

    @property
    def label(self) -> str:
        return f"{self.name}: {self.kinds}"


@dataclass(frozen=True)
class Saved:
    written: bool
    message: str
    receipt: Path | None = None


def attempt[T](action: Callable[[], T]) -> tuple[T | None, str | None]:
    """Run action, and on failure return a message that cannot hold a value.

    Only this package's own messages are shown in full; any other error is
    named by its type, since its text could repeat a value.
    """
    try:
        return action(), None
    except SafeError as error:
        return None, str(error)
    except ValidationError as error:
        return None, "\n".join(safe_errors(error))
    except Exception as error:
        return None, f"{type(error).__name__}: the action failed; nothing more is shown"


def _stderr(line: str) -> None:
    # A windowed Python can run with no stderr at all.
    if sys.stderr is not None:
        print(line, file=sys.stderr, flush=True)


def _read_text(path: Path, role: str) -> str:
    if path.is_dir():
        raise SafeError("choose one text file, not a folder")
    return read_input_file(path, role)


def label_text(kind: str) -> str:
    """A finding's kind as shown after it."""
    return f"‹{kind}›"


def _check_size(text: str, what: str, outcome: str) -> None:
    # A character is at least one UTF-8 byte, so a long string needs no encoding.
    if len(text) > MAX_TEXT_BYTES or (
        len(text.encode("utf-8", "surrogatepass")) > MAX_TEXT_BYTES
    ):
        raise SafeError(
            f"{what} is over 16 MiB, the most the window works on; {outcome}"
        )


def _replace_question(names: list[str]) -> str:
    if len(names) == 1:
        return f"The {names[0]} already exists. Replace it?"
    return f"The {' and the '.join(names)} already exist. Replace them?"


class _Record:
    """Log one action by name, run ID, counts and error type only."""

    def __init__(self, log: Callable[[str], None], policy: str, action: str) -> None:
        self._log, self._clock = log, SystemClock()
        self.entry: dict[str, object] = {
            "run_id": uuid.uuid4().hex,
            "action": action,
            "counts": {},
            "policy_version": policy,
            "error": None,
        }

    def __enter__(self) -> dict[str, object]:
        self._start = self._clock.monotonic_ns()
        return self.entry

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        # Only the type's name is kept: the error itself may hold a value.
        self.entry["error"] = None if kind is None else kind.__name__
        elapsed = self._clock.monotonic_ns() - self._start
        self.entry["elapsed_ms"] = elapsed // 1_000_000
        with suppress(Exception):
            self._log(json.dumps(self.entry))


class _EndOnError:
    """Call end with the error's type if the block raises; the error goes on."""

    def __init__(self, end: Callable[[type[BaseException]], None]) -> None:
        self._end = end

    def __enter__(self) -> None:
        return None

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        if kind is not None:
            self._end(kind)


class Presenter:
    def __init__(
        self,
        *,
        log: Callable[[str], None] = _stderr,
        tag: Callable[[], str] = new_tag,
    ) -> None:
        self._log = log
        self._tag = tag
        self._policy = policy_version(DEFAULT_PACKS)
        self.source_text = ""
        self.source_label = "Nothing open"
        self.findings: tuple[Finding, ...] = ()
        self.can_redact = False
        self.result_kind: Literal["none", "redacted", "restored"] = "none"
        self.result_text = ""
        self._source_path: Path | None = None
        self._counts: dict[str, int] = {}
        self._token_map: TokenMap | None = None
        self._restore_inputs: tuple[Path, Path] = (Path(), Path())
        self.restored_reply: str | None = None
        # The latest redaction's map, kept for a reply after the text changes.
        self._session_map: TokenMap | None = None
        self._map_unsaved = False
        self._folder: FolderScan | None = None
        self._folder_record: _Record | None = None
        self.folder_rows: tuple[FolderRow, ...] = ()
        self._folder_paths: tuple[Path, ...] = ()

    def _record(self, action: str) -> _Record:
        return _Record(self._log, self._policy, action)

    def _show(self, text: str, label: str, path: Path | None) -> str:
        result = scan(text, packs=DEFAULT_PACKS, ner=NullNer())
        self.source_text, self.source_label = text, label
        self.findings, self._counts = result.findings, dict(result.counts)
        self._source_path, self.can_redact = path, True
        self.result_kind, self.result_text, self._token_map = "none", "", None
        return self.summary()

    def load_sample(self, seed: int = SAMPLE_SEED) -> str:
        """Show the seeded synthetic sample, scanned. Writes nothing."""
        with self._record("sample") as entry:
            message = self._show(demo_text(seed), "Built-in sample (SYNTHETIC)", None)
            entry["counts"] = self._counts
        return message

    def open_file(self, path: Path, label: str | None = None) -> str:
        """Open a text file; label, if given, is shown in place of its name."""
        with self._record("open") as entry:
            check_local_paths(str(path))
            text = _read_text(path, "scan input")
            message = self._show(text, path.name if label is None else label, path)
            entry["counts"] = self._counts
        return message

    def summary(self) -> str:
        if not self.findings:
            return "No identifiers found."
        noun = "finding" if len(self.findings) == 1 else "findings"
        kinds = ", ".join(f"{k} {n}" for k, n in sorted(self._counts.items()))
        return f"{len(self.findings)} {noun}: {kinds}"

    def segments(self) -> list[Segment]:
        """The shown text in order, each finding followed by its kind as text."""
        parts: list[Segment] = []
        cursor = 0
        text = self.source_text
        for item in self.findings:
            if item.start > cursor:
                parts.append(Segment(text[cursor : item.start], "plain"))
            parts.append(Segment(text[item.start : item.end], "finding", item.kind))
            parts.append(Segment(label_text(item.kind), "label", item.kind))
            cursor = item.end
        if cursor < len(text):
            parts.append(Segment(text[cursor:], "plain"))
        return parts

    def shown_offset(self, offset: int) -> int:
        """Where offset in the text falls in the shown text, past earlier labels."""
        shown = offset
        for item in self.findings:
            if item.end > offset:
                break
            shown += len(label_text(item.kind))
        return shown

    def check_paste(self, text: str) -> None:
        """Refuse clipboard text over the size limit, or a token map."""
        _check_size(text, "the clipboard text", "nothing was pasted")
        if is_map(text.encode("utf-8", "surrogatepass")):
            raise SafeError(
                "the clipboard holds a token map; it holds the original values "
                "and is not pasted here"
            )

    def use_text(self, text: str) -> str:
        """Make typed or pasted text the text worked on, scanned, with no result."""
        with self._record("edit") as entry:
            _check_size(text, "the text", "it was not changed")
            message = self._show(text, "Your text", self._source_path)
            entry["counts"] = self._counts
        return message

    def text_edited(self) -> str | None:
        """The text on screen changed: drop the result so none is out of date."""
        if self.result_kind == "none":
            return None
        self.result_kind, self.result_text, self._token_map = "none", "", None
        return "The text changed, so the earlier result was cleared."

    def reply_edited(self) -> None:
        self.restored_reply = None

    @property
    def has_session_map(self) -> bool:
        return self._session_map is not None

    def close_question(self) -> str | None:
        """The question to ask before closing, if a map exists only in memory."""
        return CLOSE_QUESTION if self._map_unsaved else None

    @property
    def folder_running(self) -> bool:
        return self._folder is not None

    def start_folder(self, path: Path) -> str:
        """Begin scanning the folder at path; folder_step does the work."""
        self.cancel_folder()
        check_local_paths(str(path))
        if not path.is_dir():
            raise SafeError("choose a folder, not a file")
        self.folder_rows, self._folder_paths = (), ()
        self._folder_record = self._record("scan folder")
        self._folder_record.__enter__()["cancelled"] = False
        self._folder = FolderScan(path, keep_findings=False)
        return self._folder_progress(self._folder)

    @staticmethod
    def _folder_progress(folder: FolderScan) -> str:
        if folder.listing:
            done = f"Listing the folder: {folder.listed:,} found"
        else:
            done = f"Scanning the folder: {folder.scanned:,} of {folder.listed:,}"
        return f"{done}; nothing is written. Cancel scan stops it."

    def _end_folder(self, kind: type[BaseException] | None = None) -> None:
        """Forget the running scan and log it, with the type of what stopped it."""
        record, self._folder, self._folder_record = self._folder_record, None, None
        if record is not None:
            record.__exit__(kind, None, None)

    def folder_step(self, steps: int = FOLDER_STEPS) -> str:
        """List or scan a few more entries; the message says how far it got."""
        folder = self._folder
        if folder is None or self._folder_record is None:
            raise SafeError("no folder scan is running")
        with _EndOnError(self._end_folder):
            done, started, characters = folder.done, monotonic(), folder.characters
            for _ in range(steps):
                done = folder.advance(1)
                if (
                    done
                    or monotonic() - started >= FOLDER_TICK_SECONDS
                    or folder.characters - characters >= FOLDER_TICK_CHARS
                ):
                    break
        if not done:
            return self._folder_progress(folder)
        report = folder.report()
        listed = [
            (index, item) for index, item in enumerate(report.files) if item.counts
        ]
        self.folder_rows = tuple(
            FolderRow(item.path, dict(item.counts)) for _, item in listed
        )
        self._folder_paths = tuple(folder.source(index) for index, _ in listed)
        self._folder_record.entry["counts"] = dict(report.counts)
        self._end_folder()
        parts = [folder_summary(report), FOLDER_NOTHING_WRITTEN]
        if report.counts.get(NAME_KIND):
            parts.insert(1, FOLDER_NAMES_NOTE)
        return "; ".join(parts)

    def cancel_folder(self) -> str:
        """Stop a running folder scan; what it found so far is dropped."""
        if self._folder_record is None:
            return "No folder scan is running."
        self._folder_record.entry["cancelled"] = True
        self._end_folder()
        return "Folder scan cancelled; nothing was written."

    def open_listed(self, index: int) -> str:
        """Open a file the folder scan listed, as Open file… would."""
        row, path = self.folder_rows[index], self._folder_paths[index]
        return self.open_file(path, label=row.name)

    def redact(self) -> str:
        with self._record("redact") as entry:
            if not self.can_redact:
                raise SafeError("open a file or the sample to redact first")
            try:
                result = redact(
                    self.source_text,
                    self.findings,
                    self._tag(),
                    kind_order(DEFAULT_PACKS),
                )
            except TokenCollision as error:
                raise SafeError(collision_message(error)) from None
            self.result_kind, self.result_text = "redacted", result.text
            self._token_map = self._session_map = result.token_map
            self._map_unsaved = bool(result.token_map.tokens)
            entry["counts"] = self._counts
        if not self.findings:
            return "No identifiers found; the output is the same as the input."
        return (
            f"Redacted; {NOTHING_SAVED}. Copy redacted puts it on the clipboard; "
            "Save redacted… keeps it with its map."
        )

    def copy_redacted(self) -> Copied:
        """The redacted text, with tokens for the values found, for the clipboard."""
        with self._record("copy redacted") as entry:
            if self.result_kind != "redacted":
                raise SafeError("redact the text before copying it")
            entry["counts"] = self._counts
        return Copied(
            self.result_text,
            "Copied the redacted text: found values are tokens; "
            f"check it before sharing; {NOTHING_SAVED}.",
        )

    def restore_reply(self, reply: str, map_path: Path | None = None) -> str:
        """Restore a pasted reply with this window's map, or with map_path."""
        with self._record("restore reply") as entry:
            _check_size(reply, "the reply", "nothing was restored")
            if not reply.strip():
                raise SafeError("paste the reply into the reply pane first")
            mapping: TokenMap
            if map_path is not None:
                check_local_paths(str(map_path))
                mapping = read_map(map_path)
            elif self._session_map is not None:
                mapping = self._session_map
            else:
                raise SafeError(NO_MAP)
            counts: dict[str, int] = {}
            fit_restored_output(reply, mapping, counts)
            try:
                restored = rehydrate(reply, mapping, kind_order(DEFAULT_PACKS))
            except TokenMismatch as error:
                raise SafeError(
                    f"{error}: the reply answers a different redaction"
                ) from None
            self.restored_reply = restored.text
            entry["counts"] = counts
        return f"{restore_summary(restored)}; {NOTHING_SAVED}"

    def copy_restored(self) -> Copied:
        """The restored reply, which holds the original values, for the clipboard."""
        with self._record("copy restored"):
            if self.restored_reply is None:
                raise SafeError("restore a reply before copying it")
        return Copied(
            self.restored_reply,
            "Copied the restored text; it holds the original values, and "
            f"clipboard history or sync can keep them; {NOTHING_SAVED}.",
        )

    def _destinations(self, out: Path, *extra: Path) -> tuple[Path, list[Path]]:
        """The receipt beside out, and every path that must name its own file."""
        check_local_paths(str(out), *(str(path) for path in extra))
        receipt = out.parent / RECEIPT_NAME
        paths = [out, *extra, receipt]
        check_distinct(paths)
        return receipt, paths

    def _finish(
        self, entry: dict[str, object], receipt: Path, command: str, done: str
    ) -> Saved:
        entry["counts"] = self._counts
        try:
            append_receipt(
                receipt, str(entry["run_id"]), self._policy, self._counts, command
            )
        except SafeError as error:
            raise SafeError(
                f"{error}; the files were saved; this run may not be recorded"
            ) from None
        return Saved(True, f"{done} Receipt: {receipt}", receipt)

    def save_redacted(self, out: Path, map_path: Path, confirm: Confirm) -> Saved:
        """Save the redacted text and its map together, asking before replacing."""
        with self._record("save") as entry:
            if self.result_kind != "redacted" or self._token_map is None:
                raise SafeError("redact the text before saving it")
            mapping_data = map_data(self._token_map)
            sources = [] if self._source_path is None else [self._source_path]
            receipt, paths = self._destinations(out, map_path, *sources)
            check_map_folder(map_path)
            existing = [
                name
                for path, name in ((out, "output file"), (map_path, "map file"))
                if path.exists()
            ]
            if existing and not confirm(_replace_question(existing)):
                return Saved(False, "Nothing was saved.")
            warning = leftover_warning(out, map_path)
            check_receipt(str(receipt))
            check_new_paths([map_path, out], lambda: check_distinct(paths))
            try:
                publish_pair(
                    out,
                    map_path,
                    self.result_text,
                    mapping_data,
                    force=bool(existing),
                )
            except MapExists:
                raise SafeError(
                    "a map file appeared while saving; nothing was written"
                ) from None
            if self._token_map is self._session_map:
                self._map_unsaved = False
            done = "Saved the redacted text and its map."
            if warning is not None:
                done = f"{done} Also {warning}."
            return self._finish(entry, receipt, "redact", done)

    def restore(self, redacted: Path, map_path: Path) -> str:
        """Put the original values back, using the map from the same redaction."""
        with self._record("restore") as entry:
            check_local_paths(str(redacted), str(map_path))
            check_distinct([redacted, map_path])
            text = _read_text(redacted, "rehydrate input")
            mapping = read_map(map_path)
            counts: dict[str, int] = {}
            fit_restored_output(text, mapping, counts)
            try:
                restored = rehydrate(text, mapping, kind_order(DEFAULT_PACKS))
            except TokenMismatch as error:
                raise SafeError(
                    f"{error}: this map belongs to a different redaction"
                ) from None
            self.source_text, self.source_label = text, redacted.name
            self.findings, self.can_redact = (), False
            self._source_path, self._counts = redacted, counts
            self.result_kind, self.result_text = "restored", restored.text
            self._token_map, self._restore_inputs = None, (redacted, map_path)
            entry["counts"] = counts
        return restore_summary(restored)

    def save_restored(self, out: Path, confirm: Confirm) -> Saved:
        """Save the restored text, asking before replacing a file."""
        with self._record("save") as entry:
            if self.result_kind != "restored":
                raise SafeError("restore a redacted file before saving it")
            redacted, map_path = self._restore_inputs
            receipt, paths = self._destinations(out, map_path, redacted)
            if out.exists() and not confirm(_replace_question(["output file"])):
                return Saved(False, "Nothing was saved.")
            warning = leftover_warning(out, map_path)
            check_receipt(str(receipt))
            check_new_paths([out], lambda: check_distinct(paths))
            publish(out, self.result_text.encode("utf-8"))
            done = "Saved the restored text."
            if warning is not None:
                done = f"{done} Also {warning}."
            return self._finish(entry, receipt, "rehydrate", done)
