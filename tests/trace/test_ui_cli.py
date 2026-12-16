"""The ui command: how it starts, and what it says when it cannot."""

from __future__ import annotations

import json
import sys

import pytest

from caesura_trace.cli import main


def last_log(err: str) -> dict[str, object]:
    lines = [line for line in err.splitlines() if line.startswith("{")]
    record: dict[str, object] = json.loads(lines[-1])
    return record


def test_ui_without_tk_says_how_to_install_it(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(sys.modules, "tkinter", None)
    monkeypatch.delitem(sys.modules, "caesura_trace.ui.app", raising=False)
    assert main(["ui"]) == 2
    err = capsys.readouterr().err
    assert "python3-tk" in err
    assert last_log(err)["command"] == "ui"


def test_ui_opens_the_window_and_logs_the_run(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("tkinter")
    opened: list[bool] = []

    def open_window() -> int:
        opened.append(True)
        return 0

    monkeypatch.setattr("caesura_trace.ui.app.open_window", open_window)
    assert main(["ui"]) == 0
    assert opened == [True]
    assert last_log(capsys.readouterr().err)["command"] == "ui"
    assert main(["--help"]) == 0
    assert "desktop window" in capsys.readouterr().out


def test_ui_without_a_display_exits_with_a_message(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    tkinter = pytest.importorskip("tkinter")

    def no_display() -> None:
        raise tkinter.TclError("synthetic: no display")

    monkeypatch.setattr("caesura_trace.ui.app.Root", no_display)
    assert main(["ui"]) == 2
    err = capsys.readouterr().err
    assert "no display was found" in err
    assert "synthetic" not in err
