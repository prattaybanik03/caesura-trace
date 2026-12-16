"""The packaged app's entry point: the window by default, the CLI with arguments."""

from __future__ import annotations

import io
import sys
from collections.abc import Callable

import pytest

from caesura_trace import __version__, app


def _recorder(seen: list[list[str]]) -> Callable[[list[str]], int]:
    def record(argv: list[str]) -> int:
        seen.append(argv)
        return 0

    return record


def test_no_arguments_open_the_window(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []
    monkeypatch.setattr(app, "cli_main", _recorder(seen))
    assert app.main([]) == 0
    assert seen == [["ui"]]


def test_arguments_run_the_command_line(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []
    monkeypatch.setattr(app, "cli_main", _recorder(seen))
    assert app.main(["scan", "-"]) == 0
    assert seen == [["scan", "-"]]


def test_the_process_arguments_are_used_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[list[str]] = []
    monkeypatch.setattr(app, "cli_main", _recorder(seen))
    monkeypatch.setattr(sys, "argv", ["caesura-trace-app", "demo"])
    assert app.main() == 0
    assert seen == [["demo"]]


def test_a_finder_process_number_still_opens_the_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[list[str]] = []
    monkeypatch.setattr(app, "cli_main", _recorder(seen))
    monkeypatch.setattr(sys, "argv", ["caesura-trace-app", "-psn_0_12345"])
    assert app.main() == 0
    assert seen == [["ui"]]


def test_a_windowed_start_without_streams_still_runs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    assert app.main(["--version"]) == 0
    assert sys.stdout is not None
    assert sys.stderr is not None
    assert sys.stdout.write("dropped") == len("dropped")


def test_existing_streams_are_kept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    assert app.main(["--version"]) == 0
    assert sys.stdout is out
    assert out.getvalue().strip() == __version__
