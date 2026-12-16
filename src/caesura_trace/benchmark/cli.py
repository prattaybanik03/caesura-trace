"""Run the local benchmark from the source checkout and save aggregate scores."""

import argparse
import os
import sys
from contextlib import suppress
from pathlib import Path
from sysconfig import get_platform
from tempfile import NamedTemporaryFile
from typing import Literal, Never

from pydantic import Field, ValidationError

from caesura_trace.adapters.clock import SystemClock
from caesura_trace.benchmark import runner
from caesura_trace.benchmark._git_provenance import ProvenanceError, read_provenance
from caesura_trace.benchmark.models import BenchResult
from caesura_trace.core.models import Frozen
from caesura_trace.core.packs import policy_version
from caesura_trace.packs import DEFAULT_PACKS

_DATA = "bench/data/cases.jsonl"
_RESULT = "bench/results/latest.json"
_DEFAULT_REPEAT = 3


class BenchError(ValueError):
    """A diagnostic containing only fixed text."""


class Options(Frozen):
    data: Path
    out: Path
    baseline: Literal["naive", "presidio", "all"]
    repeat: int = Field(gt=0)
    allow_dirty: bool


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        raise BenchError("invalid benchmark arguments; use bench --help")


def add_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--data",
        action="append",
        required=True,
        metavar="PATH",
        help="the labelled synthetic cases (JSON Lines)",
    )
    parser.add_argument(
        "--out",
        action="append",
        required=True,
        metavar="PATH",
        help="file for the result (JSON)",
    )
    parser.add_argument(
        "--baseline",
        choices=("naive", "presidio", "all"),
        default="naive",
        help="systems to compare with (default naive)",
    )
    parser.add_argument(
        "--repeat",
        default=_DEFAULT_REPEAT,
        type=int,
        help=f"timed passes over the cases (default {_DEFAULT_REPEAT})",
    )
    parser.add_argument(
        "--allow-dirty",
        action="store_true",
        help="run with uncommitted changes, and record that in the result",
    )


def _options(args: argparse.Namespace) -> Options:
    if any(path.replace("\\", "/").startswith("//") for path in args.data + args.out):
        raise BenchError("network and device paths are refused")
    return Options(
        data=args.data[-1],
        out=args.out[-1],
        baseline=args.baseline,
        repeat=args.repeat,
        allow_dirty=args.allow_dirty,
    )


def _provenance() -> tuple[Path, str, bool]:
    return read_provenance()


def _label(path: Path, root: Path, standard: str, fallback: str) -> str:
    return standard if path.resolve() == root / standard else fallback


def _write_result(path: Path, result: BenchResult) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp: Path | None = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
            temp = Path(handle.name)
            handle.write((result.model_dump_json(indent=2) + "\n").encode())
        os.replace(temp, path)
    finally:
        if temp is not None:
            with suppress(OSError):
                temp.unlink(missing_ok=True)


def _run(options: Options) -> None:
    root, commit, dirty = _provenance()
    if dirty and not options.allow_dirty:
        raise BenchError("benchmark requires a clean checkout or --allow-dirty")
    same_file = options.data.resolve() == options.out.resolve()
    with suppress(FileNotFoundError):
        same_file |= options.data.samefile(options.out)
    if same_file:
        raise BenchError("benchmark data and output must be different files")
    data_name = _label(options.data, root, _DATA, "<dataset>")
    out_name = _label(options.out, root, _RESULT, "<output>")
    if out_name == _RESULT and data_name != _DATA:
        raise BenchError("the canonical result requires the repository dataset")
    cases, dataset = runner.read_cases(options.data, data_name)
    command = (
        f"caesura-trace bench --data {data_name} --out {out_name}"
        f" --baseline {options.baseline} --repeat {options.repeat}"
    )
    if options.allow_dirty:
        command += " --allow-dirty"
    clock = SystemClock()
    systems = {"caesura_trace": runner.TRACE}
    environment = {
        "python": sys.version.split()[0],
        "platform": get_platform(),
        "presidio": "not run",
        "spacy": "not run",
        "model": "not run",
    }
    if options.baseline in ("naive", "all"):
        systems["naive_regex"] = runner.NAIVE
    if options.baseline in ("presidio", "all"):
        from caesura_trace.benchmark.presidio_baseline import BaselineUnavailable, load

        try:
            systems["presidio"], versions = load()
        except BaselineUnavailable as error:
            raise BenchError(str(error)) from None
        environment.update(versions)
    base = BenchResult(
        command=command,
        commit=commit,
        dirty=dirty,
        generated_at=clock.now().isoformat().replace("+00:00", "Z"),
        policy_version=policy_version(DEFAULT_PACKS),
        repeat=options.repeat,
        dataset=dataset,
        environment=environment,
        systems={"presidio": "not run", "naive_regex": "not run"},
    )
    result = runner.run(base, cases, systems, clock)
    _write_result(options.out, result)


def run_options(args: argparse.Namespace) -> int:
    try:
        _run(_options(args))
    except (BenchError, ProvenanceError, runner.DatasetError) as error:
        print(str(error), file=sys.stderr)
    except ValidationError:
        print("invalid benchmark options or result", file=sys.stderr)
    except (Exception, KeyboardInterrupt) as error:
        print(f"{type(error).__name__}: benchmark data or output", file=sys.stderr)
    else:
        return 0
    return 2


def main(argv: list[str], parser_type: type[argparse.ArgumentParser] = Parser) -> int:
    parser = parser_type(
        prog="caesura-trace bench",
        allow_abbrev=False,
        description=(
            "Score Caesura Trace and a simple regex baseline on the synthetic "
            "cases. Run it from a source checkout: it reads bench/data and "
            "records the checkout's commit."
        ),
    )
    add_options(parser)
    try:
        return run_options(parser.parse_args(argv))
    except BenchError as error:
        print(str(error), file=sys.stderr)
        return 2
    except SystemExit as error:
        return 0 if error.code == 0 else 2
