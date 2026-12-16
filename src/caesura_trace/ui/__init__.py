"""The desktop window, opened by "caesura-trace ui" and by nothing else.

This file loads no window toolkit, so the command line can import it
without Tk; run() loads the view only when it is called.
"""

from __future__ import annotations

from caesura_trace.adapters.files import SafeError

NO_TK = (
    "the desktop window needs Tk, which this Python does not have; install it "
    "(on Linux, the system package such as python3-tk) and try again"
)


def run() -> int:
    """Open the window and return 0 once it closes."""
    try:
        from caesura_trace.ui.app import open_window
    except ImportError as error:
        if error.name not in ("tkinter", "_tkinter"):
            raise
        raise SafeError(NO_TK) from None
    return open_window()
