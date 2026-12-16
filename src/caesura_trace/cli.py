"""The offline command line for text files and local receipts."""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import stat
import sys
import unicodedata
import uuid
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager, suppress
from itertools import combinations
from pathlib import Path
from shutil import copyfileobj
from tempfile import NamedTemporaryFile
from typing import Literal, NoReturn, TextIO

from pydantic import ValidationError

from caesura_trace import __version__
from caesura_trace.adapters.audit_jsonl import JsonlAuditSink
from caesura_trace.adapters.clock import SystemClock
from caesura_trace.adapters.demo import demo_text
from caesura_trace.adapters.null_ner import NullNer
from caesura_trace.core.errors import safe_errors
from caesura_trace.core.models import (
    TOKEN_BODY,
    TOKEN_MAX_LENGTH,
    Finding,
    Frozen,
    TokenMap,
    token_parts,
)
from caesura_trace.core.names import NAME_KIND
from caesura_trace.core.packs import kind_order, policy_version
from caesura_trace.core.receipt import next_entry, verify_lines
from caesura_trace.core.redact import (
    TokenCollision,
    TokenMismatch,
    redact,
    rehydrate,
)
from caesura_trace.core.scan import scan
from caesura_trace.packs import DEFAULT_PACKS

MAX_RESTORED_BYTES = 16 * 1024 * 1024
# Tokens can be longer than the values they replace, so a redacted file may be
# larger than the text it restores to.
_READ_LIMITS = {"rehydrate input": 64 * 1024 * 1024}
_MAP_FORMAT = "caesura-trace-map/2"
_MAP_TOKEN = re.compile(TOKEN_BODY)
_COLLISION = re.compile(r"Token collision on line [1-9][0-9]*")
DEFAULT_RECEIPT = "caesura_audit.jsonl"
LOCAL_FILES = "Use ordinary files in user-controlled local directories."


class UsageError(Exception):
    """A CLI diagnostic whose message is set by this module."""


class RecoveryError(UsageError):
    """A staged recovery map must be retained."""


class OutputError(Exception):
    """A safe error type name and the stream that could not be written."""

    def __init__(self, stream: TextIO, kind: str) -> None:
        super().__init__(kind)
        self.stream = stream


class LocalParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        # Argparse's diagnostic can repeat arbitrary argument strings.
        raise UsageError("invalid arguments; use --help")

    def exit(self, status: int = 0, message: str | None = None) -> NoReturn:
        # Help and version can leave text buffered in stdout.
        _print_output("", end="")
        super().exit(status, message)


class VerifyArgs(Frozen):
    path: str


class ScanOptions(Frozen):
    format: Literal["json", "text"]
    receipt: str | None


class ScanArgs(ScanOptions):
    path: str


class DemoArgs(ScanOptions):
    seed: int
    out: str | None


class TransformArgs(Frozen):
    path: str
    out: str
    map_file: str
    receipt: str | None
    force: bool = False


class MapFile(TokenMap):
    format: Literal["caesura-trace-map/2"]


def _new_tag() -> str:
    """Six base32 characters, drawn fresh for each redaction."""
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
    return "".join(secrets.choice(alphabet) for _ in range(6))


_INPUT_HELP = "input text file, or - to read standard input"


def _add_receipt_options(command: argparse.ArgumentParser) -> None:
    receipt = command.add_mutually_exclusive_group()
    receipt.add_argument(
        "--receipt",
        action="append",
        default=[],
        metavar="PATH",
        help="add a record of the run to this file (default: caesura_audit.jsonl here)",
    )
    receipt.add_argument(
        "--no-receipt",
        dest="receipt",
        action="store_const",
        const=None,
        help="do not record the run",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = LocalParser(
        prog="caesura-trace",
        description=(
            "Find Australian identifiers in text files, replace them with "
            "reversible tokens and verify local receipts."
        ),
        epilog=LOCAL_FILES,
        allow_abbrev=False,
    )
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command")
    scan_parser = commands.add_parser(
        "scan",
        allow_abbrev=False,
        help="report where identifiers are, by kind, without their values",
        description=f"{LOCAL_FILES} Use one writer per receipt file.",
    )
    scan_parser.add_argument("path", metavar="PATH|-", help=_INPUT_HELP)
    demo_parser = commands.add_parser(
        "demo",
        allow_abbrev=False,
        help="scan a seeded synthetic sample offline",
        description=f"{LOCAL_FILES} Use one writer per receipt file.",
    )
    demo_parser.add_argument(
        "--seed", type=int, default=1, help="sample seed (default 1)"
    )
    demo_parser.add_argument(
        "--out",
        action="append",
        metavar="PATH",
        help="save to a new file, which may remain after a failure",
    )
    for command in (scan_parser, demo_parser):
        command.add_argument(
            "--format",
            choices=("json", "text"),
            default="text",
            help="output format (default text)",
        )
        _add_receipt_options(command)
    for name in ("redact", "rehydrate"):
        redacting = name == "redact"
        transform = commands.add_parser(
            name,
            allow_abbrev=False,
            help=(
                "replace identifiers with tokens and save the originals in a map"
                if redacting
                else "put the original values back, using the map from redact"
            ),
            description=LOCAL_FILES,
        )
        transform.add_argument("path", metavar="PATH|-", help=_INPUT_HELP)
        transform.add_argument(
            "--out",
            required=True,
            action="append",
            metavar="PATH",
            help="file for the redacted text"
            if redacting
            else "file for the restored text",
        )
        transform.add_argument(
            "--map",
            required=True,
            action="append",
            metavar="PATH",
            help=(
                "new map file; it holds the original values"
                if redacting
                else "the map file that redact wrote for this text"
            ),
        )
        transform.add_argument(
            "--force",
            action="store_true",
            help=(
                "replace an existing output file and map"
                if redacting
                else "replace an existing output file"
            ),
        )
        _add_receipt_options(transform)
    commands.add_parser("bench", help="score the synthetic benchmark")
    verify_parser = commands.add_parser(
        "verify-receipt",
        allow_abbrev=False,
        help="check a receipt file's hash chain",
        description=LOCAL_FILES,
    )
    verify_parser.add_argument("path", metavar="PATH", help="the receipt file")
    return parser


def _check_local_paths(*paths: str | None) -> None:
    if any(
        path is not None and path.replace("\\", "/").startswith("//") for path in paths
    ):
        raise UsageError("network and device paths are refused")


def _selected_path(paths: list[str] | None, default: str | None = None) -> str | None:
    # Validate repeated options before applying argparse's usual last-value rule.
    if paths is None:
        return None
    _check_local_paths(*paths)
    return paths[-1] if paths else default


def _print_output(text: str, *, file: TextIO | None = None, end: str = "\n") -> None:
    stream = sys.stdout if file is None else file
    try:
        print(text, end=end, file=stream, flush=True)
    except (Exception, KeyboardInterrupt) as error:
        raise OutputError(stream, type(error).__name__) from None


def _discard_output(stream: TextIO) -> None:
    # Keep interpreter shutdown from retrying a failed buffered write.
    with suppress(Exception), open(os.devnull, "wb") as discard:
        os.dup2(discard.fileno(), stream.fileno())


def _print_findings(text: str, findings: tuple[Finding, ...]) -> None:
    line = 1
    cursor = 0
    line_start = 0
    for item in findings:
        line += text.count("\n", cursor, item.start)
        newline = text.rfind("\n", cursor, item.start)
        if newline >= 0:
            line_start = newline + 1
        _print_output(f"{line}:{item.start - line_start + 1} {item.kind}")
        cursor = item.start


def _receipt(
    path: str | None, run_id: str, policy: str, counts: dict[str, int], command: str
) -> None:
    if path is None:
        _print_output("receipt: none (--no-receipt)", file=sys.stderr)
        return
    target = Path(path)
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
        raise UsageError("\n".join(safe_errors(error))) from None
    except (OSError, ValueError, KeyboardInterrupt) as error:
        if guidance == "receipt preparation failed":
            if isinstance(error, ValueError):
                # Ask the verifier for the location without rendering sink error text.
                with suppress(Exception, KeyboardInterrupt):
                    reason = verify_lines(target.read_bytes(), known_kinds=()).reason
                    if reason is not None:
                        guidance = f"{guidance}; {reason}"
            guidance += "; use verify-receipt to check the file"
        raise UsageError(f"{type(error).__name__}: receipt file; {guidance}") from None
    location = (
        f"{DEFAULT_RECEIPT} (current directory)"
        if path == DEFAULT_RECEIPT
        else "file selected by --receipt"
    )
    _print_output(
        f"receipt: {location}; use verify-receipt with this file", file=sys.stderr
    )


def _warn_leftovers(*paths: Path) -> None:
    """Report staging files an interrupted run left behind, by count only."""
    folders = {path.resolve().parent for path in paths}
    count = 0
    for folder in folders:
        with suppress(OSError):
            count += sum(1 for item in folder.glob(".caesura-*") if item.is_file())
    if count:
        noun = "file" if count == 1 else "files"
        _print_output(
            f"found {count} leftover .caesura- {noun} next to the output or map "
            "from an interrupted run; they may hold original values: "
            "delete them",
            file=sys.stderr,
        )


def _check_receipt(path: str | None) -> None:
    """Refuse an unusable receipt before a transform writes any file."""
    if path is None:
        return
    target = Path(path)
    if not target.parent.is_dir():
        raise UsageError("receipt file: folder not found; nothing was written")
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
        raise UsageError(
            f"{type(error).__name__}: receipt file{detail}; "
            "use verify-receipt to check the file; nothing was written"
        ) from None


def _tokens(count: int) -> str:
    return f"{count} token" if count == 1 else f"{count} tokens"


def _read_input(args: ScanArgs | TransformArgs, role: str = "scan input") -> str:
    _check_local_paths(args.path)
    path = Path(args.path)
    limit = _READ_LIMITS.get(role, MAX_RESTORED_BYTES)
    if args.path == "-":
        data = sys.stdin.buffer.read(limit + 1)
    else:
        if path.is_dir():
            raise UsageError(
                "scan takes one file; folders arrive in v0.2"
                if role == "scan input"
                else "input must be an ordinary file"
            )
        try:
            same_file = args.receipt is not None and path.samefile(args.receipt)
        except FileNotFoundError:
            same_file = False
        except OSError as error:
            raise UsageError(
                f"{type(error).__name__}: scan input or receipt file; "
                "could not check that the files are different"
            ) from None
        if same_file:
            raise UsageError("scan input and receipt must be different files")
        with path.open("rb") as stream:
            data = stream.read(limit + 1)
    if len(data) > limit:
        if role == "redact input":
            raise UsageError(
                "input exceeds 16 MiB, the most rehydrate can restore; "
                "nothing was written"
            )
        size = f"{limit // (1024 * 1024)} MiB"
        raise UsageError(f"{role} exceeds {size}; split it into smaller files")
    try:
        return data.decode("utf-8", errors="strict")
    except UnicodeDecodeError as error:
        line = data.count(b"\n", 0, error.start) + 1
        raise UsageError(
            f"UnicodeDecodeError: {role}, line {line}; save the file as UTF-8 text"
        ) from None


def _check_sample_path(path: Path, receipt: str | None, *, created: bool) -> None:
    if receipt is None:
        return
    try:
        if created:
            # Some aliases only resolve after the new file exists.
            try:
                same = path.samefile(receipt)
            except FileNotFoundError:
                return
        else:
            same = path.resolve() == Path(receipt).resolve()
    except (OSError, ValueError, RuntimeError) as error:
        raise UsageError(
            f"{type(error).__name__}: demo output or receipt file; "
            "could not check that the files are different"
        ) from None
    if same:
        raise UsageError("demo output and receipt must be different files")


def _save_sample(out: str, receipt: str | None, text: str) -> None:
    path = Path(out)
    _check_sample_path(path, receipt, created=False)
    with path.open("xb") as sample:
        if not stat.S_ISREG(os.fstat(sample.fileno()).st_mode):
            raise UsageError("demo output must be an ordinary file")
        _check_sample_path(path, receipt, created=True)
        sample.write(text.encode("utf-8"))


NAMES_NOTE = (
    "note: names are found only where the text labels them: after a name label, "
    "Dear or a title, in a name column, or where a labelled full name repeats"
)


def _scan(
    args: ScanArgs | DemoArgs, run_id: str, policy: str, counts: dict[str, int]
) -> None:
    if isinstance(args, DemoArgs):
        text = demo_text(args.seed)
        command = "demo"
    else:
        text = _read_input(args)
        command = "scan"
    result = scan(text, packs=DEFAULT_PACKS, ner=NullNer())
    counts.update(result.counts)
    if isinstance(args, DemoArgs) and args.out is not None:
        _save_sample(args.out, args.receipt, text)
    _receipt(args.receipt, run_id, policy, counts, command)
    if args.format == "json":
        _print_output(
            json.dumps({**result.model_dump(mode="json"), "policy_version": policy})
        )
    else:
        _print_findings(text, result.findings)
    if result.counts.get(NAME_KIND):
        _print_output(NAMES_NOTE, file=sys.stderr)


def _check_distinct(args: TransformArgs) -> None:
    paths = [Path(value) for value in (args.out, args.map_file)]
    if args.receipt is not None:
        paths.append(Path(args.receipt))
    if args.path != "-":
        paths.append(Path(args.path))
    if os.name == "nt" and any(
        part != ".." and (part.endswith((" ", ".")) or ":" in part)
        for path in paths
        for part in path.parts
        if part != path.anchor
    ):
        raise UsageError("use ordinary file names without trailing spaces or dots")
    if args.path == "-":
        try:
            source = os.fstat(sys.stdin.fileno())
        except OSError:
            source = None
        if source is not None and stat.S_ISREG(source.st_mode):
            for path in paths:
                with suppress(FileNotFoundError):
                    if os.path.samestat(source, path.stat()):
                        raise UsageError(
                            "stdin and its destination must be different files"
                        )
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
            raise UsageError("input, output, map and receipt must be different files")


def _check_new_paths(args: TransformArgs, *, redact: bool) -> None:
    # Some aliases (such as short names) only exist once the filesystem has
    # assigned a name. Probe with empty files before publishing any values.
    paths = [Path(args.map_file)] if redact else []
    paths.append(Path(args.out))
    with ExitStack() as cleanup:
        for path in paths:
            try:
                probe = path.open("xb")
            except FileExistsError:
                continue
            cleanup.callback(path.unlink)
            probe.close()
        _check_distinct(args)


def _fit_restored_output(text: str, mapping: TokenMap, counts: dict[str, int]) -> None:
    """Count UTF-8 bytes before assembling the restored text."""
    remaining = MAX_RESTORED_BYTES
    cursor = 0
    encoded_sizes: dict[str, int] = {}
    known_kinds = set(kind_order(DEFAULT_PACKS))
    for match in _MAP_TOKEN.finditer(text):
        token = match[0]
        if len(token) > TOKEN_MAX_LENGTH:
            continue
        kind, number, _ = token_parts(token)
        if number == 0:
            continue
        original = mapping.tokens.get(token)
        if original is None:
            continue
        if match.start() - cursor > remaining:
            raise UsageError("restored output exceeds 16 MiB")
        remaining -= len(text[cursor : match.start()].encode("utf-8"))
        if len(original) > remaining:
            raise UsageError("restored output exceeds 16 MiB")
        if token not in encoded_sizes:
            encoded_sizes[token] = len(original.encode("utf-8"))
        remaining -= encoded_sizes[token]
        if remaining < 0:
            raise UsageError("restored output exceeds 16 MiB")
        if kind in known_kinds:
            counts[kind] = counts.get(kind, 0) + 1
        cursor = match.end()
    if len(text[cursor:]) > remaining or len(text[cursor:].encode("utf-8")) > remaining:
        raise UsageError("restored output exceeds 16 MiB")


@contextmanager
def _staged(path: Path, data: bytes | None) -> Iterator[Path]:
    temp = None
    try:
        with NamedTemporaryFile(
            dir=path.parent, prefix=".caesura-", delete=False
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


def _publish_pair(args: TransformArgs, mapping: MapFile, text: str) -> None:
    target, map_path = Path(args.out), Path(args.map_file)
    with (
        _staged(target, text.encode("utf-8")) as out,
        _staged(map_path, mapping.model_dump_json().encode()) as staged,
    ):
        if args.force and map_path.exists():
            with _staged(map_path, None) as backup:
                try:
                    staged.replace(map_path)
                    out.replace(target)
                except (OSError, KeyboardInterrupt):
                    # An interrupt may arrive just after a successful rename.
                    # Only undo the map if the output has not moved yet.
                    try:
                        if out.exists() and not staged.exists():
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
                    staged.rename(map_path)
                else:
                    map_path.hardlink_to(staged)
            except FileExistsError:
                raise UsageError(
                    "map file already exists; use --force to overwrite it"
                ) from None
            try:
                out.replace(target)
            except (OSError, KeyboardInterrupt):
                if out.exists():
                    map_path.unlink()
                raise


def _transform(
    args: TransformArgs, command: str, run_id: str, policy: str, counts: dict[str, int]
) -> None:
    _check_distinct(args)
    if Path(args.out).exists() and not args.force:
        raise UsageError(
            "output file already exists; use --force to replace it; nothing was written"
        )
    _warn_leftovers(Path(args.out), Path(args.map_file))
    text = _read_input(args, f"{command} input")
    _check_receipt(args.receipt)
    if command == "redact":
        if len(text.encode("utf-8")) > MAX_RESTORED_BYTES:
            raise UsageError(
                "input exceeds 16 MiB, the most rehydrate can restore; "
                "nothing was written"
            )
        scan_result = scan(text, packs=DEFAULT_PACKS, ner=NullNer())
        try:
            result = redact(text, scan_result.findings, _new_tag())
        except TokenCollision as error:
            detail = str(error)
            if _COLLISION.fullmatch(detail):
                raise UsageError(detail) from None
            raise UsageError("token collision") from None
        counts.update(scan_result.counts)
        mapping = MapFile(
            format=_MAP_FORMAT,
            tag=result.token_map.tag,
            tokens=result.token_map.tokens,
        )
        _check_new_paths(args, redact=True)
        _publish_pair(args, mapping, result.text)
        if not scan_result.findings:
            _print_output(
                "no identifiers found; the output is the same as the input",
                file=sys.stderr,
            )
        _print_output(
            "the map file holds the original values: keep it on this machine "
            "and delete it when done. Use a private directory.",
            file=sys.stderr,
        )
    else:
        try:
            mapping = MapFile.model_validate_json(Path(args.map_file).read_bytes())
        except OSError as error:
            raise UsageError(f"{type(error).__name__}: map file") from None
        restored_counts: dict[str, int] = {}
        _fit_restored_output(text, mapping, restored_counts)
        try:
            restored = rehydrate(text, mapping)
        except TokenMismatch as error:
            raise UsageError(
                f"{error}: this map belongs to a different redaction; "
                "nothing was written"
            ) from None
        counts.update(restored_counts)
        _check_new_paths(args, redact=False)
        target = Path(args.out)
        with _staged(target, restored.text.encode("utf-8")) as staged:
            staged.replace(target)
        message = f"restored {_tokens(restored.restored)}"
        if left := len(restored.unknown_tokens):
            verb = "was" if left == 1 else "were"
            message += f"; {_tokens(left)} {verb} not in the map, left as written"
        _print_output(message, file=sys.stderr)
    try:
        _receipt(args.receipt, run_id, policy, counts, command)
    except UsageError as error:
        raise UsageError(
            f"{error}; the output files were written; this run may not be recorded"
        ) from None


def _verify(args: VerifyArgs) -> int:
    _check_local_paths(args.path)
    data = Path(args.path).read_bytes()
    result = verify_lines(data, known_kinds=kind_order(DEFAULT_PACKS))
    if not result.ok:
        _print_output(f"receipt file: {result.reason}", file=sys.stderr)
        return 1
    _print_output(f"intact: {result.entries} entries")
    if result.entries:
        # The chain verified, so its last line is a canonical JSON entry.
        last = json.loads(data[:-1].rsplit(b"\n", 1)[-1])["entry_hash"]
        _print_output(f"last entry hash: {last}")
    if result.unknown:
        _print_output(f"unknown to this build: {len(result.unknown)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Parse arguments and return an exit code without exposing exception data."""
    where = ""
    try:
        parser = build_parser()
        arguments = sys.argv[1:] if argv is None else argv
        bench = arguments[:1] == ["bench"]
        if bench and {"-h", "--help"} & set(arguments[1:]):
            from caesura_trace.benchmark.cli import main as benchmark

            return benchmark(arguments[1:], LocalParser)
        args = parser.parse_args(arguments[:1] if bench else arguments)
        if args.command is None:
            _print_output(parser.format_help(), end="")
            return 0
        where = {
            "scan": ": scan input",
            "demo": ": demo output",
            "bench": ": benchmark",
            "verify-receipt": ": receipt file",
            "redact": ": redact input or output",
            "rehydrate": ": rehydrate input or output",
        }[args.command]
        start: int | None = None
        counts: dict[str, int] = {}
        log: dict[str, object] = {
            "run_id": None,
            "command": args.command,
            "counts": counts,
            "policy_version": None,
            "elapsed_ms": None,
        }
        try:
            clock = SystemClock()
            start = clock.monotonic_ns()
            policy = policy_version(DEFAULT_PACKS)
            log["policy_version"] = policy
            run_id = uuid.uuid4().hex
            log["run_id"] = run_id
            if args.command == "bench":
                from caesura_trace.benchmark.cli import main as benchmark

                return benchmark(arguments[1:], LocalParser)
            if args.command == "verify-receipt":
                return _verify(VerifyArgs(path=args.path))
            options: ScanArgs | DemoArgs
            receipt = _selected_path(args.receipt, DEFAULT_RECEIPT)
            if args.command in ("redact", "rehydrate"):
                transform = TransformArgs.model_validate(
                    dict(
                        path=args.path,
                        out=_selected_path(args.out),
                        map_file=_selected_path(args.map),
                        force=getattr(args, "force", False),
                        receipt=receipt,
                    )
                )
                _check_local_paths(transform.path)
                _transform(transform, args.command, run_id, policy, counts)
                return 0
            if args.command == "demo":
                options = DemoArgs(
                    seed=args.seed,
                    out=_selected_path(args.out),
                    format=args.format,
                    receipt=receipt,
                )
            else:
                options = ScanArgs(path=args.path, format=args.format, receipt=receipt)
            _scan(options, run_id, policy, counts)
            return 0
        except OutputError as error:
            # The log write can also fail. Close off the original stream first.
            if argv is None:
                _discard_output(error.stream)
            raise
        finally:
            if start is not None:
                with suppress(Exception, KeyboardInterrupt):
                    log["elapsed_ms"] = (clock.monotonic_ns() - start) // 1_000_000
            _print_output(json.dumps(log), file=sys.stderr)
    except SystemExit as error:
        return error.code if isinstance(error.code, int) else 2
    except ValidationError as error:
        diagnostic = "\n".join(safe_errors(error))
    except UsageError as error:
        diagnostic = str(error)
    except OutputError as error:
        if argv is None:
            _discard_output(error.stream)
        if error.stream is sys.stderr:
            return 2
        diagnostic = f"{error}: stdout"
    except (Exception, KeyboardInterrupt) as error:
        diagnostic = f"{type(error).__name__}{where}"
    try:
        _print_output(diagnostic, file=sys.stderr)
    except OutputError:
        if argv is None:
            _discard_output(sys.stderr)
    return 2
