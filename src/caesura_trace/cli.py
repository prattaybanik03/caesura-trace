"""The offline command line for text files and local receipts."""

from __future__ import annotations

import argparse
import json
import os
import stat
import sys
import uuid
from contextlib import suppress
from pathlib import Path
from typing import Literal, NoReturn, TextIO

from pydantic import ValidationError

from caesura_trace import __version__
from caesura_trace.adapters.audit_jsonl import verify_receipt_file
from caesura_trace.adapters.clock import SystemClock
from caesura_trace.adapters.demo import demo_text
from caesura_trace.adapters.files import (
    DEFAULT_RECEIPT,
    MAX_RESTORED_BYTES,
    MapExists,
    append_receipt,
    check_distinct,
    check_local_paths,
    check_map_folder,
    check_new_paths,
    check_receipt,
    collision_message,
    decode_input,
    fit_restored_output,
    leftover_warning,
    map_data,
    new_tag,
    publish,
    publish_pair,
    read_input_file,
    read_limit,
    read_map,
    restore_summary,
)
from caesura_trace.adapters.files import SafeError as UsageError
from caesura_trace.adapters.folders import (
    FileReport,
    folder_summary,
    line_columns,
    scan_folder,
)
from caesura_trace.adapters.null_ner import NullNer
from caesura_trace.core.errors import safe_errors
from caesura_trace.core.models import (
    Finding,
    Frozen,
)
from caesura_trace.core.names import NAME_KIND
from caesura_trace.core.packs import kind_order, policy_version
from caesura_trace.core.redact import (
    TokenCollision,
    TokenMismatch,
    redact,
    rehydrate,
)
from caesura_trace.core.scan import scan
from caesura_trace.packs import DEFAULT_PACKS

LOCAL_FILES = "Use ordinary files in user-controlled local directories."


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
    scan_parser.add_argument(
        "path",
        metavar="PATH|-",
        help="input text file or folder, or - to read standard input",
    )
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
    commands.add_parser(
        "ui",
        allow_abbrev=False,
        help="open a desktop window for the same steps (needs Tk)",
        description=LOCAL_FILES,
    )
    verify_parser = commands.add_parser(
        "verify-receipt",
        allow_abbrev=False,
        help="check a receipt file's hash chain",
        description=LOCAL_FILES,
    )
    verify_parser.add_argument("path", metavar="PATH", help="the receipt file")
    return parser


def _selected_path(paths: list[str] | None, default: str | None = None) -> str | None:
    # Validate repeated options before applying argparse's usual last-value rule.
    if paths is None:
        return None
    check_local_paths(*paths)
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
    for line, column, item in line_columns(text, findings):
        _print_output(f"{line}:{column} {item.kind}")


def _receipt(
    path: str | None, run_id: str, policy: str, counts: dict[str, int], command: str
) -> None:
    if path is None:
        _print_output("receipt: none (--no-receipt)", file=sys.stderr)
        return
    append_receipt(Path(path), run_id, policy, counts, command)
    location = (
        f"{DEFAULT_RECEIPT} (current directory)"
        if path == DEFAULT_RECEIPT
        else "file selected by --receipt"
    )
    _print_output(
        f"receipt: {location}; use verify-receipt with this file", file=sys.stderr
    )


def _warn_leftovers(*paths: Path) -> None:
    warning = leftover_warning(*paths)
    if warning is not None:
        _print_output(warning, file=sys.stderr)


def _read_input(args: ScanArgs | TransformArgs, role: str = "scan input") -> str:
    check_local_paths(args.path)
    if args.path == "-":
        return decode_input(sys.stdin.buffer.read(read_limit(role) + 1), role)
    return read_input_file(Path(args.path), role, args.receipt)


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


def _scan_folder(
    args: ScanArgs, run_id: str, policy: str, counts: dict[str, int]
) -> None:
    """Print each file's findings as it is scanned, then record the totals.

    Findings are not kept once printed, so memory does not grow with the
    folder. The JSON document is written piece by piece and is the same as
    json.dumps of the whole report would give.
    """
    check_receipt(args.receipt)
    receipt = None if args.receipt is None else Path(args.receipt)
    as_json = args.format == "json"
    opening = '{"files": ['

    def show(item: FileReport) -> None:
        nonlocal opening
        if as_json:
            _print_output(opening + json.dumps(item.model_dump(mode="json")), end="")
            opening = ", "
            return
        for found in item.findings:
            _print_output(f"{item.path}:{found.line}:{found.column} {found.kind}")

    report = scan_folder(Path(args.path), receipt=receipt, on_file=show)
    if as_json:
        dumped = report.model_dump(mode="json")
        rest = {"skipped": dumped["skipped"], "counts": dumped["counts"]}
        rest["policy_version"] = policy
        # opening is ", " once a file was written, and the list then ends.
        closing = "]" if opening == ", " else '{"files": []'
        _print_output(f"{closing}, {json.dumps(rest)[1:]}")
    counts.update(report.counts)
    _receipt(args.receipt, run_id, policy, counts, "scan")
    _print_output(folder_summary(report), file=sys.stderr)
    if report.counts.get(NAME_KIND):
        _print_output(NAMES_NOTE, file=sys.stderr)


def _scan(
    args: ScanArgs | DemoArgs, run_id: str, policy: str, counts: dict[str, int]
) -> None:
    if isinstance(args, ScanArgs):
        check_local_paths(args.path)
        if args.path != "-" and Path(args.path).is_dir():
            _scan_folder(args, run_id, policy, counts)
            return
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
    source = None
    if args.path == "-":
        with suppress(OSError):
            source = os.fstat(sys.stdin.fileno())
    else:
        paths.append(Path(args.path))
    if source is not None and not stat.S_ISREG(source.st_mode):
        source = None
    check_distinct(paths, source)


def _check_new_paths(args: TransformArgs, *, redact: bool) -> None:
    paths = [Path(args.map_file)] if redact else []
    paths.append(Path(args.out))
    check_new_paths(paths, lambda: _check_distinct(args))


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
    check_receipt(args.receipt)
    if command == "redact":
        check_map_folder(Path(args.map_file))
        if len(text.encode("utf-8")) > MAX_RESTORED_BYTES:
            raise UsageError(
                "input exceeds 16 MiB, the most rehydrate can restore; "
                "nothing was written"
            )
        scan_result = scan(text, packs=DEFAULT_PACKS, ner=NullNer())
        try:
            result = redact(
                text, scan_result.findings, new_tag(), kind_order(DEFAULT_PACKS)
            )
        except TokenCollision as error:
            raise UsageError(collision_message(error)) from None
        counts.update(scan_result.counts)
        mapping_data = map_data(result.token_map)
        _check_new_paths(args, redact=True)
        try:
            publish_pair(
                Path(args.out),
                Path(args.map_file),
                result.text,
                mapping_data,
                force=args.force,
            )
        except MapExists:
            raise UsageError(
                "map file already exists; use --force to overwrite it"
            ) from None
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
        mapping = read_map(Path(args.map_file))
        restored_counts: dict[str, int] = {}
        fit_restored_output(text, mapping, restored_counts)
        try:
            restored = rehydrate(text, mapping, kind_order(DEFAULT_PACKS))
        except TokenMismatch as error:
            raise UsageError(
                f"{error}: this map belongs to a different redaction; "
                "nothing was written"
            ) from None
        counts.update(restored_counts)
        _check_new_paths(args, redact=False)
        publish(Path(args.out), restored.text.encode("utf-8"))
        _print_output(restore_summary(restored), file=sys.stderr)
    try:
        _receipt(args.receipt, run_id, policy, counts, command)
    except UsageError as error:
        raise UsageError(
            f"{error}; the output files were written; this run may not be recorded"
        ) from None


def _verify(args: VerifyArgs) -> int:
    check_local_paths(args.path)
    result, tail = verify_receipt_file(Path(args.path), kind_order(DEFAULT_PACKS))
    if not result.ok:
        _print_output(f"receipt file: {result.reason}", file=sys.stderr)
        return 1
    _print_output(f"intact: {result.entries} entries")
    if tail is not None:
        # The chain verified, so its last line is a canonical JSON entry.
        last = json.loads(tail)["entry_hash"]
        _print_output(f"last entry hash: {last}")
    if result.unknown:
        more = result.unknown_more
        _print_output(
            f"unknown to this build: {len(result.unknown)}"
            + (
                f", and {more} more seen after the list was full (repeats included)"
                if more
                else ""
            )
        )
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
            "ui": ": desktop window",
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
            if args.command == "ui":
                # Only this command loads the window and its toolkit.
                from caesura_trace.ui import run as open_window

                return open_window()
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
                check_local_paths(transform.path)
                if transform.path != "-" and Path(transform.path).is_dir():
                    raise UsageError(
                        f"{args.command} takes one file, not a folder; "
                        "nothing was written"
                    )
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
