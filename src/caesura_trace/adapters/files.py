"""Local files, and the messages about them, shared by every front end.

Every message raised here is set by this module and holds no value read
from a file, so a caller may show it as it is.
"""

from __future__ import annotations

import os
import re
import secrets
import unicodedata
from collections.abc import Callable, Iterator, Sequence
from contextlib import ExitStack, contextmanager, suppress
from itertools import combinations
from pathlib import Path
from shutil import copyfileobj
from tempfile import NamedTemporaryFile
from typing import Literal

from pydantic import ValidationError

from caesura_trace.adapters.audit_jsonl import JsonlAuditSink
from caesura_trace.adapters.clock import SystemClock
from caesura_trace.core.errors import safe_errors
from caesura_trace.core.models import (
    Rehydration,
    TokenMap,
    token_parts,
)
from caesura_trace.core.packs import kind_order
from caesura_trace.core.receipt import next_entry, verify_lines
from caesura_trace.core.redact import TokenCollision, token_spans
from caesura_trace.packs import DEFAULT_PACKS

DEFAULT_RECEIPT = "caesura_audit.jsonl"
MAX_RESTORED_BYTES = 16 * 1024 * 1024
MAX_MAP_BYTES = 64 * 1024 * 1024
# Tokens can be longer than the values they replace, so a redacted file may be
# larger than the text it restores to.
_READ_LIMITS = {"rehydrate input": 64 * 1024 * 1024}
_MAP_FORMAT = "caesura-trace-map/2"
# The start of a map, even one cut short: its tag then its tokens, as written,
# or its format first.
_MAP_MARKER = re.compile(
    rb'\A(?:\xef\xbb\xbf)?\s*\{\s*"(?:tag"\s*:\s*"[A-Z2-7]{6}"\s*,\s*"tokens"\s*:'
    rb'|format"\s*:\s*"caesura-trace-map/)'
)
# Staging files written beside an output or map; they may hold values.
STAGING_PREFIX = ".caesura-"
MAP_AS_INPUT = "this is a map file; it holds the original values and is not opened here"
_COLLISION = re.compile(r"Token collision on line [1-9][0-9]*")


class SafeError(Exception):
    """A diagnostic whose message is set by this package and holds no value."""


class RecoveryError(SafeError):
    """A staged recovery map must be retained."""


class MapExists(SafeError):
    """A map file appeared after the checks ran; nothing was written."""


class MapFile(TokenMap):
    format: Literal["caesura-trace-map/2"]


def new_tag() -> str:
    """Six base32 characters, drawn fresh for each redaction."""
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
    return "".join(secrets.choice(alphabet) for _ in range(6))


def map_data(token_map: TokenMap) -> bytes:
    """The map file's bytes; refused over MAX_MAP_BYTES, so read_map can read it."""
    mapping = MapFile(format=_MAP_FORMAT, tag=token_map.tag, tokens=token_map.tokens)
    data = mapping.model_dump_json().encode()
    if len(data) > MAX_MAP_BYTES:
        raise SafeError(
            "map file would exceed 64 MiB, the most a restore reads; "
            "nothing was written"
        )
    return data


def read_map(path: Path) -> MapFile:
    """Read at most MAX_MAP_BYTES and one more byte, and refuse a larger map."""
    try:
        with path.open("rb") as stream:
            data = stream.read(MAX_MAP_BYTES + 1)
    except OSError as error:
        raise SafeError(f"{type(error).__name__}: map file") from None
    if len(data) > MAX_MAP_BYTES:
        raise SafeError("map file exceeds 64 MiB")
    try:
        return MapFile.model_validate_json(data)
    except ValidationError as error:
        raise SafeError("\n".join(safe_errors(error))) from None


def is_map(data: bytes) -> bool:
    """Whether data is a token map, or the start of one cut short."""
    if _MAP_MARKER.match(data):
        return True
    if data.lstrip()[:1] != b"{":
        return False
    try:
        MapFile.model_validate_json(data)
    except ValidationError:
        return False
    return True


def refuse_map(data: bytes) -> None:
    """Refuse a token map offered as text: it holds the original values."""
    if is_map(data):
        raise SafeError(MAP_AS_INPUT)


def collision_message(error: TokenCollision) -> str:
    """The collision's line, or a fixed text if the message is not the usual one."""
    detail = str(error)
    return detail if _COLLISION.fullmatch(detail) else "token collision"


def restore_summary(restored: Rehydration) -> str:
    def tokens(count: int) -> str:
        return f"{count} token" if count == 1 else f"{count} tokens"

    message = f"restored {tokens(restored.restored)}"
    if restored.rewritten:
        message += f" ({restored.rewritten} written differently by the reply)"
    if left := len(restored.unknown_tokens):
        verb = "was" if left == 1 else "were"
        message += f"; {tokens(left)} {verb} not in the map, left as written"
    if broken := restored.not_restored:
        texts, verb, them = (
            ("text", "was", "it") if broken == 1 else ("texts", "were", "them")
        )
        message += (
            f"; {broken} token-like {texts} {verb} not restored; check {them} by hand"
        )
    return message


def read_limit(role: str) -> int:
    return _READ_LIMITS.get(role, MAX_RESTORED_BYTES)


def decode_input(data: bytes, role: str) -> str:
    """Refuse data over the role's limit, a map, or not UTF-8, naming the line only."""
    limit = read_limit(role)
    if len(data) > limit:
        if role == "redact input":
            raise SafeError(
                "input exceeds 16 MiB, the most rehydrate can restore; "
                "nothing was written"
            )
        size = f"{limit // (1024 * 1024)} MiB"
        raise SafeError(f"{role} exceeds {size}; split it into smaller files")
    refuse_map(data)
    try:
        return data.decode("utf-8", errors="strict")
    except UnicodeDecodeError as error:
        line = data.count(b"\n", 0, error.start) + 1
        raise SafeError(
            f"UnicodeDecodeError: {role}, line {line}; save the file as UTF-8 text"
        ) from None


def read_input_file(path: Path, role: str, receipt: str | None = None) -> str:
    """Read at most the role's limit from an ordinary file that is not receipt."""
    if path.is_dir():
        raise SafeError(
            "scan takes one file, not a folder"
            if role == "scan input"
            else "input must be an ordinary file"
        )
    try:
        same_file = receipt is not None and path.samefile(receipt)
    except FileNotFoundError:
        same_file = False
    except OSError as error:
        raise SafeError(
            f"{type(error).__name__}: scan input or receipt file; "
            "could not check that the files are different"
        ) from None
    if same_file:
        raise SafeError("scan input and receipt must be different files")
    with path.open("rb") as stream:
        data = stream.read(read_limit(role) + 1)
    return decode_input(data, role)


def fit_restored_output(text: str, mapping: TokenMap, counts: dict[str, int]) -> None:
    """Count UTF-8 bytes before assembling the restored text."""
    remaining = MAX_RESTORED_BYTES
    cursor = 0
    encoded_sizes: dict[str, int] = {}
    known_kinds = set(kind_order(DEFAULT_PACKS))
    for start, end, token in token_spans(text):
        kind, number, _ = token_parts(token)
        if number == 0:
            continue
        original = mapping.tokens.get(token)
        if original is None:
            continue
        if start - cursor > remaining:
            raise SafeError("restored output exceeds 16 MiB")
        remaining -= len(text[cursor:start].encode("utf-8"))
        if len(original) > remaining:
            raise SafeError("restored output exceeds 16 MiB")
        if token not in encoded_sizes:
            encoded_sizes[token] = len(original.encode("utf-8"))
        remaining -= encoded_sizes[token]
        if remaining < 0:
            raise SafeError("restored output exceeds 16 MiB")
        if kind in known_kinds:
            counts[kind] = counts.get(kind, 0) + 1
        cursor = end
    if len(text[cursor:]) > remaining or len(text[cursor:].encode("utf-8")) > remaining:
        raise SafeError("restored output exceeds 16 MiB")


def check_receipt(path: str | None) -> None:
    """Refuse an unusable receipt before a transform writes any file."""
    if path is None:
        return
    target = Path(path)
    if not target.parent.is_dir():
        raise SafeError("receipt file: folder not found; nothing was written")
    try:
        JsonlAuditSink(target).last()
    except (OSError, ValueError) as error:
        detail = ""
        if isinstance(error, ValueError):
            # Ask the verifier for the location without rendering sink error text.
            with suppress(Exception):
                reason = verify_lines(target.read_bytes(), known_kinds=()).reason
                if reason is not None:
                    detail = f"; {reason}"
        raise SafeError(
            f"{type(error).__name__}: receipt file{detail}; "
            "use verify-receipt to check the file; nothing was written"
        ) from None


def check_map_folder(path: Path) -> None:
    """Refuse a map whose folder is missing before a redaction writes any file."""
    if not path.parent.is_dir():
        raise SafeError("map file: folder not found; nothing was written")


def append_receipt(
    target: Path, run_id: str, policy: str, counts: dict[str, int], command: str
) -> None:
    """Add one entry for the run to the receipt's chain."""
    sink = JsonlAuditSink(target)
    guidance = "receipt preparation failed"
    try:
        entry = next_entry(
            sink.last(),
            run_id=run_id,
            now=SystemClock().now(),
            policy_version=policy,
            command=command,
            counts=counts,
        )
        guidance = "keep the receipt and verify it before retrying"
        sink.append(entry)
    except ValidationError as error:
        raise SafeError("\n".join(safe_errors(error))) from None
    except (OSError, ValueError, KeyboardInterrupt) as error:
        if guidance == "receipt preparation failed":
            if isinstance(error, ValueError):
                # Ask the verifier for the location without rendering sink error text.
                with suppress(Exception, KeyboardInterrupt):
                    reason = verify_lines(target.read_bytes(), known_kinds=()).reason
                    if reason is not None:
                        guidance = f"{guidance}; {reason}"
            guidance += "; use verify-receipt to check the file"
        raise SafeError(f"{type(error).__name__}: receipt file; {guidance}") from None


def check_local_paths(*paths: str | None) -> None:
    if any(
        path is not None and path.replace("\\", "/").startswith("//") for path in paths
    ):
        raise SafeError("network and device paths are refused")


def check_distinct(paths: Sequence[Path], source: os.stat_result | None = None) -> None:
    """Refuse two names for one file among paths.

    source is the status of an ordinary file read as standard input, if any:
    no path may name it either.
    """
    if os.name == "nt" and any(
        part != ".." and (part.endswith((" ", ".")) or ":" in part)
        for path in paths
        for part in path.parts
        if part != path.anchor
    ):
        raise SafeError("use ordinary file names without trailing spaces or dots")
    if source is not None:
        for path in paths:
            with suppress(FileNotFoundError):
                if os.path.samestat(source, path.stat()):
                    raise SafeError("stdin and its destination must be different files")
    # New destinations cannot be checked with samefile yet. Treat case and
    # canonical Unicode variants as aliases even on case-sensitive volumes.
    names = [
        unicodedata.normalize("NFC", str(path.resolve()).casefold()) for path in paths
    ]
    for (left, a), (right, b) in combinations(zip(paths, names, strict=True), 2):
        same = a == b
        if not same:
            with suppress(FileNotFoundError):
                same = left.samefile(right)
        if same:
            raise SafeError("input, output, map and receipt must be different files")


def check_new_paths(paths: Sequence[Path], check: Callable[[], None]) -> None:
    """Run check while every path exists, creating empty probes as needed.

    Some aliases (such as short names) only exist once the filesystem has
    assigned a name. Probe with empty files before publishing any values.
    """
    with ExitStack() as cleanup:
        for path in paths:
            try:
                probe = path.open("xb")
            except FileExistsError:
                continue
            cleanup.callback(path.unlink)
            probe.close()
        check()


def leftover_warning(*paths: Path) -> str | None:
    """Report staging files an interrupted run left behind, by count only."""
    folders = {path.resolve().parent for path in paths}
    count = 0
    for folder in folders:
        with suppress(OSError):
            count += sum(
                1 for item in folder.glob(f"{STAGING_PREFIX}*") if item.is_file()
            )
    if not count:
        return None
    noun = "file" if count == 1 else "files"
    return (
        f"found {count} leftover .caesura- {noun} next to the output or map "
        "from an interrupted run; they may hold original values: delete them"
    )


@contextmanager
def staged(path: Path, data: bytes | None) -> Iterator[Path]:
    """A staging file beside path holding data, or a copy of path if None."""
    temp = None
    try:
        with NamedTemporaryFile(
            dir=path.parent, prefix=STAGING_PREFIX, delete=False
        ) as stream:
            temp = Path(stream.name)
            if data is None:
                with path.open("rb") as source:
                    copyfileobj(source, stream)
            else:
                stream.write(data)
        try:
            yield temp
        except RecoveryError:
            if data is None:
                temp = None
            raise
    finally:
        if temp is not None:
            with suppress(OSError):
                temp.unlink(missing_ok=True)


def publish(target: Path, data: bytes) -> None:
    """Write data to target through a staging file beside it."""
    with staged(target, data) as temp:
        temp.replace(target)


def publish_pair(
    out: Path, map_path: Path, text: str, map_data: bytes, *, force: bool
) -> None:
    """Write the output and its map together, or neither.

    With force, an existing map is kept in a staging copy until the output
    is in place. Without it, a map that appears meanwhile raises MapExists.
    """
    with (
        staged(out, text.encode("utf-8")) as staged_out,
        staged(map_path, map_data) as staged_map,
    ):
        if force and map_path.exists():
            with staged(map_path, None) as backup:
                try:
                    staged_map.replace(map_path)
                    staged_out.replace(out)
                except (OSError, KeyboardInterrupt):
                    # An interrupt may arrive just after a successful rename.
                    # Only undo the map if the output has not moved yet.
                    try:
                        if staged_out.exists() and not staged_map.exists():
                            backup.replace(map_path)
                    except (OSError, KeyboardInterrupt):
                        raise RecoveryError(
                            "output failed; find the previous map in a .caesura- file "
                            "next to the map"
                        ) from None
                    raise
        else:
            try:
                if os.name == "nt":
                    staged_map.rename(map_path)
                else:
                    map_path.hardlink_to(staged_map)
            except FileExistsError:
                raise MapExists("map file already exists") from None
            try:
                staged_out.replace(out)
            except (OSError, KeyboardInterrupt):
                if staged_out.exists():
                    map_path.unlink()
                raise
