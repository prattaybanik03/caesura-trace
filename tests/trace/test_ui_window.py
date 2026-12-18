"""SYNTHETIC: the real window on the seeded sample, with stand-in dialogs.

Skipped where tkinter is missing or no display can be opened.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from caesura_trace.adapters.demo import demo_text
from caesura_trace.ui.presenter import MAX_TEXT_BYTES, RECEIPT_NAME, Presenter
from tests.trace.test_recognizers import written_forms

tkinter = pytest.importorskip("tkinter")
SAMPLE_KINDS = ("AU_TFN", "AU_ABN", "AU_ACN", "AU_MEDICARE", "AU_IHI", "EMAIL")


class FakeDialogs:
    """Answers from lists, and a record of every dialog shown."""

    def __init__(self, paths: list[Path], answers: list[bool]) -> None:
        self.paths, self.answers = paths, answers
        self.shown: list[str] = []

    def open_path(self, title: str) -> Path | None:
        self.shown.append(title)
        return self.paths.pop(0) if self.paths else None

    def folder_path(self, title: str) -> Path | None:
        return self.open_path(title)

    def save_path(self, title: str, initial: str) -> Path | None:
        return self.open_path(title)

    def ask(self, question: str) -> bool:
        self.shown.append(question)
        return self.answers.pop(0)

    def error(self, message: str) -> None:
        self.shown.append(message)


class FakeClipboard:
    """Stands in for the system clipboard, so a test never touches it."""

    def __init__(self, text: str = "") -> None:
        self.text = text

    def get(self) -> str:
        return self.text

    def put(self, text: str) -> None:
        self.text = text


@pytest.fixture(scope="module")
def tk_root() -> Iterator[Any]:
    # One Tk interpreter per module: on Windows a second one in the same
    # process can fail to find its own library.
    from caesura_trace.ui.app import Root

    try:
        window_root = Root()
    except tkinter.TclError:
        pytest.skip("no display")
    window_root.withdraw()
    yield window_root
    window_root.destroy()


@pytest.fixture
def root(tk_root: Any) -> Iterator[Any]:
    top = tkinter.Toplevel(tk_root)
    top.withdraw()
    yield top
    top.destroy()


def window(
    root: Any, dialogs: FakeDialogs, clipboard: FakeClipboard | None = None
) -> Any:
    from caesura_trace.ui.app import Window

    board = FakeClipboard() if clipboard is None else clipboard
    return Window(root, Presenter(log=lambda line: None), dialogs, board)


def shown(text: Any) -> str:
    return str(text.get("1.0", "end-1c"))


@pytest.mark.parametrize("fixed_limit", [12, 16])
def test_small_fixed_font_uses_a_readable_alternative(
    root: Any, monkeypatch: pytest.MonkeyPatch, fixed_limit: int
) -> None:
    from tkinter import font as tkfont

    actual = tkfont.Font.actual

    def small_fixed(font: Any, option: Any = None) -> Any:
        if (
            option == "size"
            and font.cget("family") != "monospace"
            and font.cget("size") <= fixed_limit
        ):
            return 9
        return actual(font, option)

    monkeypatch.setattr(tkfont.Font, "actual", small_fixed)
    view = window(root, FakeDialogs([], []))
    assert view.text_font.actual("size") >= 11


def test_the_window_opens_on_the_sample_and_redacts(root: Any) -> None:
    view = window(root, FakeDialogs([], []))
    root.update_idletasks()
    assert root.title() == "Caesura Trace"
    original = shown(view.original)
    assert original.startswith("SYNTHETIC")
    assert all(f"‹{kind}›" in original for kind in SAMPLE_KINDS)
    assert len(view.original.tag_ranges("finding")) == 2 * len(SAMPLE_KINDS)
    assert str(view.original.cget("font")) == view.text_font.name
    assert view.text_font.actual("size") >= 11
    view.redact()
    assert "[AU_TFN_1_" in shown(view.result)
    assert "redacted" in view.status.get().lower()


def test_the_window_saves_and_restores_through_its_dialogs(
    root: Any, tmp_path: Path
) -> None:
    out, mapping = tmp_path / "redacted.txt", tmp_path / "local-map.json"
    back = tmp_path / "restored.txt"
    dialogs = FakeDialogs([out, mapping], [True])
    view = window(root, dialogs)
    view.redact()
    view.save()
    assert any("original values" in item for item in dialogs.shown)
    assert str(tmp_path / RECEIPT_NAME) in view.status.get()
    dialogs.paths, dialogs.answers = [out, mapping, back], [True]
    view.restore()
    assert shown(view.result) == demo_text(1)
    assert back.read_text(encoding="utf-8") == demo_text(1)


def test_shortcuts_ignore_caps_lock_and_use_shift_for_restore(root: Any) -> None:
    dialogs = FakeDialogs([], [])
    view = window(root, dialogs)
    view.on_key(SimpleNamespace(keysym="R", state=0x2 | 0x4))
    assert view.presenter.result_kind == "redacted"
    view.on_key(SimpleNamespace(keysym="R", state=0x1 | 0x4))
    assert dialogs.shown == ["Open a redacted file to restore"]


class FakeRoot:
    """Stands in for the Tk root: records the Tcl calls made on it."""

    def __init__(self, system: str) -> None:
        self._windowingsystem = system
        self.calls: list[tuple[str, ...]] = []
        self.tk = SimpleNamespace(call=lambda *args: self.calls.append(args))

    def mainloop(self) -> None:
        self.calls.append(("mainloop",))


@pytest.mark.parametrize(
    ("system", "removed"), [("x11", True), ("win32", False), ("aqua", False)]
)
def test_the_window_removes_send_on_x11_only(
    monkeypatch: pytest.MonkeyPatch, system: str, removed: bool
) -> None:
    from caesura_trace.ui import app

    made: list[FakeRoot] = []

    def fake_root() -> FakeRoot:
        made.append(FakeRoot(system))
        return made[-1]

    monkeypatch.setattr(app, "Root", fake_root)
    monkeypatch.setattr(app, "Window", lambda *args: None)
    monkeypatch.setattr(app, "TkDialogs", lambda root: None)
    assert app.open_window() == 0
    expected = [("rename", "send", "")] if removed else []
    assert made[0].calls == [*expected, ("mainloop",)]


def in_a_fresh_thread(check: Callable[[], None]) -> None:
    """Run check in a thread of its own, wait for it, and raise what it raised.

    A failed assertion in the thread fails the test that called this.
    """
    with ThreadPoolExecutor(max_workers=1) as worker:
        worker.submit(check).result(timeout=60)


def test_a_failure_in_the_fresh_thread_fails_the_caller() -> None:
    ran_in: list[int] = []

    def failing() -> None:
        ran_in.append(threading.get_ident())
        raise AssertionError("raised in the thread")

    with pytest.raises(AssertionError, match="raised in the thread"):
        in_a_fresh_thread(failing)
    assert len(ran_in) == 1
    assert ran_in[0] != threading.get_ident()


def send_is_removed() -> None:
    """Define send in a bare interpreter, remove it, and check it is gone."""
    from caesura_trace.ui.app import remove_send

    interpreter = tkinter.Tcl()
    interpreter.tk.call("proc", "send", "args", "")
    commands = interpreter.tk.splitlist
    assert commands(interpreter.tk.call("info", "commands", "send")) == ("send",)
    root: Any = SimpleNamespace(_windowingsystem="x11", tk=interpreter.tk)
    remove_send(root)
    assert commands(interpreter.tk.call("info", "commands", "send")) == ()


def test_removing_send_unregisters_the_command() -> None:
    # Tcl keeps each thread's open channels by OS handle, its standard
    # channels among them. pytest swaps the handles behind stdout and stderr
    # between tests, so the main thread's Tcl, which opened this module's
    # window, can hold a closed handle that Windows then reuses for the next
    # file opened. A new interpreter there could take its init.tcl for that
    # channel and fail to read it. A fresh thread starts with no channels.
    in_a_fresh_thread(send_is_removed)


CANCELLED = "Cancelled; nothing was saved."


@pytest.mark.parametrize(
    ("paths", "answers"),
    [(0, []), (1, [False]), (1, [True])],
    ids=["no-output", "declined-map-warning", "no-map"],
)
def test_a_cancelled_save_says_nothing_was_saved(
    root: Any, tmp_path: Path, paths: int, answers: list[bool]
) -> None:
    chosen = [tmp_path / "redacted.txt"][:paths]
    view = window(root, FakeDialogs(chosen, answers))
    view.redact()
    view.save()
    assert view.status.get() == CANCELLED
    assert list(tmp_path.iterdir()) == []


def test_a_cancelled_open_dialog_says_so(root: Any) -> None:
    dialogs = FakeDialogs([], [])
    view = window(root, dialogs)
    view.status.set("")
    view.open_file()
    assert dialogs.shown == ["Open a UTF-8 text file"]
    assert view.status.get() == CANCELLED
    assert view.presenter.source_label == "Built-in sample (SYNTHETIC)"


@pytest.mark.parametrize("chosen", [0, 1], ids=["redacted-file", "map"])
def test_a_cancelled_restore_dialog_says_so(
    root: Any, tmp_path: Path, chosen: int
) -> None:
    dialogs = FakeDialogs([tmp_path / "redacted.txt"][:chosen], [])
    view = window(root, dialogs)
    view.status.set("")
    view.restore()
    assert len(dialogs.shown) == chosen + 1
    assert view.status.get() == CANCELLED
    assert view.presenter.result_kind == "none"


def test_a_cancelled_restore_reply_map_dialog_says_so(root: Any) -> None:
    dialogs = FakeDialogs([], [])
    view = window(root, dialogs)
    view.reply.insert("1.0", "A reply.")
    view.status.set("")
    view.restore_reply()
    assert dialogs.shown == ["Open the map saved with the redaction"]
    assert view.status.get() == CANCELLED
    assert shown(view.restored) == ""


def saved_redaction(folder: Path) -> tuple[Path, Path]:
    out, mapping = folder / "redacted.txt", folder / "local-map.json"
    presenter = Presenter(log=lambda line: None)
    presenter.load_sample()
    presenter.redact()
    assert presenter.save_redacted(out, mapping, lambda question: False).written
    return out, mapping


def test_after_a_restore_the_status_and_title_name_what_was_done(
    root: Any, tmp_path: Path
) -> None:
    out, mapping = saved_redaction(tmp_path)
    view = window(root, FakeDialogs([out, mapping], [False]))
    view.restore()
    assert view.status.get() == "restored 6 tokens"
    assert view.source_title.get() == "Redacted file: redacted.txt"
    assert view.result_title.get() == "Restored text"


def test_a_cancelled_save_after_a_restore_says_nothing_was_saved(
    root: Any, tmp_path: Path
) -> None:
    out, mapping = saved_redaction(tmp_path)
    view = window(root, FakeDialogs([out, mapping], [True]))
    view.restore()
    assert view.status.get() == CANCELLED
    assert not (tmp_path / "restored.txt").exists()


def test_paste_redact_copy_and_restore_a_reply_writes_nothing(
    root: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    clipboard = FakeClipboard(demo_text(1))
    view = window(root, FakeDialogs([], []), clipboard)
    labels = [str(button.cget("text")) for button in view.buttons]
    assert {"Paste", "Copy redacted", "Restore reply", "Copy restored"} <= set(labels)
    assert view.save_label.get() == "Save redacted… (Ctrl+S)"
    clipboard.text = f"Pasted.\n{demo_text(1)}"
    view.paste()
    assert view.presenter.source_text == clipboard.text
    assert len(view.original.tag_ranges("finding")) == 2 * len(SAMPLE_KINDS)
    view.redact()
    assert "nothing was saved" in view.status.get()
    view.copy_redacted()
    assert clipboard.text == shown(view.result)
    assert "[AU_TFN_1_" in clipboard.text
    assert "nothing was saved" in view.status.get()
    view.reply.insert("1.0", f"Answer:\n{clipboard.text}")
    view.restore_reply()
    assert shown(view.restored) == f"Answer:\nPasted.\n{demo_text(1)}"
    assert view.status.get() == "restored 6 tokens; nothing was saved"
    view.copy_restored()
    assert clipboard.text == shown(view.restored)
    assert list(tmp_path.iterdir()) == []


def wait_for_ui(root: Any, ready: Callable[[], bool]) -> None:
    # On macOS the window system can keep adding events, so update() may
    # never return. Check the condition and deadline between single events.
    deadline = time.monotonic() + 30
    while not ready():
        if time.monotonic() >= deadline:
            pytest.fail("timed out waiting for the window")
        if not root.tk.dooneevent(tkinter._tkinter.DONT_WAIT):
            time.sleep(0.001)


def test_wait_stops_even_when_more_events_are_queued(root: Any) -> None:
    calls: list[int] = []

    def first() -> None:
        calls.append(1)
        root.after(0, calls.append, 2)

    root.after(0, first)
    wait_for_ui(root, lambda: bool(calls))
    assert calls == [1]
    wait_for_ui(root, lambda: len(calls) == 2)
    assert calls == [1, 2]


def test_a_reply_is_restored_with_a_chosen_map_when_none_is_in_memory(
    root: Any, tmp_path: Path
) -> None:
    out, mapping = saved_redaction(tmp_path)
    dialogs = FakeDialogs([mapping], [])
    view = window(root, dialogs)
    view.reply.insert("1.0", out.read_text(encoding="utf-8"))
    view.restore_reply()
    assert dialogs.shown == ["Open the map saved with the redaction"]
    assert shown(view.restored) == demo_text(1)
    view.reply.insert("end", "More.")
    wait_for_ui(root, lambda: shown(view.restored) == "")
    assert shown(view.restored) == ""


def test_typing_clears_the_redaction_then_scans_again(root: Any) -> None:
    view = window(root, FakeDialogs([], []))
    view.redact()
    view.original.mark_set("insert", "1.0")
    view.original.insert("insert", "Note ")
    wait_for_ui(root, lambda: shown(view.result) == "")
    assert shown(view.result) == ""
    assert "earlier result was cleared" in view.status.get()
    view.sync()
    assert view.presenter.source_text == f"Note {demo_text(1)}"
    assert view.original.index("insert") == "1.5"
    assert len(view.original.tag_ranges("finding")) == 2 * len(SAMPLE_KINDS)
    view.original.mark_set("insert", "end-1c")
    view.original.insert("insert", "More.")
    view.redact()
    assert view.presenter.source_text == f"Note {demo_text(1)}More."
    assert view.original.compare("insert", "==", "end-1c")
    assert shown(view.result).endswith("More.")


def test_ctrl_v_pastes_at_the_cursor_and_refuses_over_16_mib(root: Any) -> None:
    clipboard = FakeClipboard("Pasted. ")
    dialogs = FakeDialogs([], [])
    view = window(root, dialogs, clipboard)
    view.original.mark_set("insert", "1.0")
    view.original.event_generate("<<Paste>>")
    view.sync()
    assert view.presenter.source_text == f"Pasted. {demo_text(1)}"
    clipboard.text = "a" * (MAX_TEXT_BYTES + 1)
    view.original.event_generate("<<Paste>>")
    view.paste()
    assert view.presenter.source_text == f"Pasted. {demo_text(1)}"
    assert "over 16 MiB" in view.status.get()
    assert len(dialogs.shown) == 2
    assert all("over 16 MiB" in message for message in dialogs.shown)


def test_closing_asks_only_while_a_map_exists_only_in_memory(tk_root: Any) -> None:
    plain, kept = tkinter.Toplevel(tk_root), tkinter.Toplevel(tk_root)
    window(plain, FakeDialogs([], [])).close()
    assert not plain.winfo_exists()
    dialogs = FakeDialogs([], [False, True])
    view = window(kept, dialogs)
    view.redact()
    view.close()
    assert kept.winfo_exists()
    assert "cannot be restored" in dialogs.shown[0]
    view.close()
    assert not kept.winfo_exists()


FORMS = written_forms(41)
EMAIL = FORMS["EMAIL"][0][1]
TFN = FORMS["AU_TFN"][2][1]


def scanned_folder(folder: Path) -> Path:
    folder.mkdir()
    (folder / f"{TFN}.txt").write_text(EMAIL, encoding="utf-8")
    (folder / "notes.txt").write_text(demo_text(1), encoding="utf-8")
    (folder / "plain.txt").write_text("nothing here", encoding="utf-8")
    (folder / "data.bin").write_bytes(b"\0")
    return folder


def test_scan_folder_lists_masked_names_and_opens_one(
    root: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = scanned_folder(tmp_path / "folder")
    before = sorted(path.name for path in folder.iterdir())
    monkeypatch.chdir(tmp_path)
    dialogs = FakeDialogs([folder], [])
    view = window(root, dialogs)
    labels = [str(button.cget("text")) for button in view.buttons]
    assert "Scan folder…" in labels
    view.scan_folder()
    assert dialogs.shown == ["Choose a folder to scan"]
    assert str(view.cancel_button.cget("state")) == "normal"
    wait_for_ui(root, lambda: not view.presenter.folder_running)
    assert str(view.cancel_button.cget("state")) == "disabled"
    items = view.folder_list.get_children()
    names = [str(view.folder_list.item(item, "text")) for item in items]
    found = [str(view.folder_list.set(item, "found")) for item in items]
    assert names == ["file 1 (its name holds an AU_TFN)", "notes.txt"]
    assert found[0] == "EMAIL 1"
    assert view.status.get() == (
        "3 files scanned, 2 with findings, 1 skipped (not UTF-8 text: 1); "
        "nothing was written (no receipt)"
    )
    assert view.folder_heading.get() == view.status.get()
    for text in [*names, *found, view.status.get(), root.title()]:
        assert TFN not in text
        assert EMAIL not in text
    view.folder_list.selection_set(items[0])
    wait_for_ui(root, lambda: shown(view.original).startswith(EMAIL))
    assert view.source_title.get() == "Original: file 1 (its name holds an AU_TFN)"
    assert shown(view.original).startswith(EMAIL)
    assert TFN not in view.source_title.get()
    assert sorted(path.name for path in folder.iterdir()) == before
    assert sorted(path.name for path in tmp_path.iterdir()) == ["folder"]


def test_a_folder_scan_can_be_cancelled_and_a_cancelled_choice_scans_nothing(
    root: Any, tmp_path: Path
) -> None:
    folder = scanned_folder(tmp_path / "folder")
    dialogs = FakeDialogs([], [])
    view = window(root, dialogs)
    view.scan_folder()
    assert view.status.get() == "Cancelled; nothing was scanned."
    dialogs.paths = [folder]
    view.scan_folder()
    assert view.presenter.folder_running
    view.cancel_scan()
    # Let the cancelled scan's scheduled tick come due before checking.
    tick = tkinter.BooleanVar(root)
    root.after(2, tick.set, True)
    wait_for_ui(root, tick.get)
    assert view.status.get() == "Folder scan cancelled; nothing was written."
    assert not view.presenter.folder_running
    assert view.folder_list.get_children() == ()
    assert str(view.cancel_button.cget("state")) == "disabled"
    assert not (folder / RECEIPT_NAME).exists()
