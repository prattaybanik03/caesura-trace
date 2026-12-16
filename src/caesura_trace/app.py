"""The entry point of the packaged desktop app.

Started with no arguments, as a double-click does, it opens the window.
With arguments it runs the command line, so the packaged app can be
checked without a display.
"""

from __future__ import annotations

import io
import sys

from caesura_trace.cli import main as cli_main


class _Discard(io.TextIOBase):
    """A text stream that accepts and drops everything written to it."""

    def write(self, text: str) -> int:
        return len(text)


def _ensure_streams() -> None:
    # A windowed app on Windows starts without standard streams. Give it
    # ones that drop what is written, so output goes nowhere instead of
    # failing.
    if sys.stdout is None:
        sys.stdout = _Discard()
    if sys.stderr is None:
        sys.stderr = _Discard()


def main(argv: list[str] | None = None) -> int:
    """Open the window without arguments; otherwise run the command line."""
    _ensure_streams()
    arguments = sys.argv[1:] if argv is None else argv
    # macOS can pass a process serial number to an app opened from Finder.
    arguments = [item for item in arguments if not item.startswith("-psn_")]
    return cli_main(arguments or ["ui"])
