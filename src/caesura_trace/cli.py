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
from caesura_trace.adapters.audit_jsonl import JsonlAuditSink
from caesura_trace.adapters.clock import SystemClock
from caesura_trace.adapters.demo import demo_text
from caesura_trace.adapters.null_ner import NullNer
from caesura_trace.core.errors import safe_errors
from caesura_trace.core.models import Finding, Frozen
from caesura_trace.core.packs import kind_order, policy_version
from caesura_trace.core.receipt import next_entry, verify_lines
from caesura_trace.core.scan import scan
from caesura_trace.packs import DEFAULT_PACKS

DEFAULT_RECEIPT = "caesura_audit.jsonl"
LOCAL_FILES = "Use ordinary files in user-controlled local directories."


class UsageError(Exception):
    """A CLI diagnostic whose message is set by this module."""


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


def build_parser() -> argparse.ArgumentParser:
    parser = LocalParser(
        prog="caesura-trace",
        description="Find identifiers in text files and verify local receipts.",
        epilog=LOCAL_FILES,
        allow_abbrev=False,
    )
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command")
    scan_parser = commands.add_parser(
        "scan",
        allow_abbrev=False,
        description=f"{LOCAL_FILES} Use one writer per receipt file.",
    )
    scan_parser.add_argument("path", metavar="PATH|-")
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
        command.add_argument("--format", choices=("json", "text"), default="text")
        receipt = command.add_mutually_exclusive_group()
        receipt.add_argument("--receipt", action="append", default=[], metavar="PATH")
        receipt.add_argument(
            "--no-receipt", dest="receipt", action="store_const", const=None
        )
    verify_parser = commands.add_parser(
        "verify-receipt", allow_abbrev=False, description=LOCAL_FILES
    )
    verify_parser.add_argument("path", metavar="PATH")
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


def _read_input(args: ScanArgs) -> str:
    _check_local_paths(args.path)
    path = Path(args.path)
    if args.path == "-":
        data = sys.stdin.buffer.read()
    else:
        if path.is_dir():
            raise UsageError("scan takes one file; folders arrive in v0.2")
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
        data = path.read_bytes()
    try:
        return data.decode("utf-8", errors="strict")
    except UnicodeDecodeError as error:
        line = data.count(b"\n", 0, error.start) + 1
        raise UsageError(f"UnicodeDecodeError: scan input, line {line}") from None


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


def _verify(args: VerifyArgs) -> int:
    _check_local_paths(args.path)
    result = verify_lines(
        Path(args.path).read_bytes(), known_kinds=kind_order(DEFAULT_PACKS)
    )
    if not result.ok:
        _print_output(f"receipt file: {result.reason}", file=sys.stderr)
        return 1
    _print_output(f"intact: {result.entries} entries")
    if result.unknown:
        _print_output(f"unknown to this build: {len(result.unknown)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Parse arguments and return an exit code without exposing exception data."""
    where = ""
    try:
        parser = build_parser()
        args = parser.parse_args(argv)
        if args.command is None:
            _print_output(parser.format_help(), end="")
            return 0
        where = {
            "scan": ": scan input",
            "demo": ": demo output",
            "verify-receipt": ": receipt file",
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
            if args.command == "verify-receipt":
                return _verify(VerifyArgs(path=args.path))
            options: ScanArgs | DemoArgs
            receipt = _selected_path(args.receipt, DEFAULT_RECEIPT)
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
