"""The ``caesura-trace`` command line.

For now it answers ``--version`` only; the commands come later.
"""

from __future__ import annotations

import argparse

from caesura_trace import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="caesura-trace",
        description="Finds identifiers in text files, on your own machine.",
    )
    parser.add_argument(
        "--version", action="store_true", help="print the version and exit"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Parse ``argv`` (default: the process arguments) and return the exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.version:
        print(__version__)
        return 0
    parser.print_help()
    return 0
