"""The desktop window: a thin Tk view over the presenter.

It uses tkinter's widgets and standard dialogs only, and hands one command
to the Tcl interpreter itself: on X11 it removes Tk's send command. The
title, dialogs and status line show messages the presenter wrote; values
appear only inside the texts.
"""

from __future__ import annotations

import sys
import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont
from types import TracebackType
from typing import Protocol

from caesura_trace.adapters.files import SafeError
from caesura_trace.ui.presenter import MAP_WARNING, Presenter, attempt

TITLE = "Caesura Trace"
TEXT_SIZE = 12
LABEL_SIZE = 11
# Control plus a key, and whether Shift is held. Caps Lock is ignored.
SHORTCUTS = {
    ("o", False): "open_file",
    ("r", False): "redact",
    ("s", False): "save",
    ("r", True): "restore",
}
SHIFT, CONTROL = 0x1, 0x4
CANCELLED = "Cancelled; nothing was saved."


class Dialogs(Protocol):
    def open_path(self, title: str) -> Path | None: ...
    def save_path(self, title: str, initial: str) -> Path | None: ...
    def ask(self, question: str) -> bool: ...
    def error(self, message: str) -> None: ...


class Root(tk.Tk):
    def report_callback_exception(
        self,
        exc: type[BaseException],
        val: BaseException,
        tb: TracebackType | None,
    ) -> None:
        # Tk would print the error and its traceback, which may hold a value.
        if sys.stderr is not None:
            print(f"{exc.__name__}: a window action failed", file=sys.stderr)


def remove_send(root: tk.Misc) -> None:
    """On X11, remove Tk's send command; elsewhere Tk has none to remove.

    With send, any client of the same X display could run Tcl in this window.
    Tk's manual says an application whose send command is removed answers no
    send request and makes none.
    """
    if root._windowingsystem == "x11":
        root.tk.call("rename", "send", "")


class TkDialogs:
    """The platform's own file and message dialogs."""

    def __init__(self, root: tk.Misc) -> None:
        self._root = root

    def open_path(self, title: str) -> Path | None:
        name = filedialog.askopenfilename(parent=self._root, title=title)
        return Path(name) if name else None

    def save_path(self, title: str, initial: str) -> Path | None:
        # The presenter asks before replacing, so the dialog does not.
        name = filedialog.asksaveasfilename(
            parent=self._root, title=title, initialfile=initial, confirmoverwrite=False
        )
        return Path(name) if name else None

    def ask(self, question: str) -> bool:
        return messagebox.askyesno(TITLE, question, parent=self._root, default="no")

    def error(self, message: str) -> None:
        messagebox.showerror(TITLE, message, parent=self._root)


class Window:
    """The window's widgets, on a Tk root or on a Toplevel of one."""

    def __init__(
        self, root: tk.Tk | tk.Toplevel, presenter: Presenter, dialogs: Dialogs
    ) -> None:
        self.root, self.presenter, self.dialogs = root, presenter, dialogs
        root.title(TITLE)
        root.minsize(720, 420)
        for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont"):
            tkfont.nametofont(name, root=root).configure(size=LABEL_SIZE)
        # Kept on the window: Tk deletes a font once its Python object goes.
        self.text_font = tkfont.nametofont("TkFixedFont", root=root).copy()
        self.text_font.configure(size=TEXT_SIZE)
        bar = ttk.Frame(root, padding=6)
        bar.pack(side="top", fill="x")
        for label, command in (
            ("Open file… (Ctrl+O)", self.open_file),
            ("Show sample", self.show_sample),
            ("Redact (Ctrl+R)", self.redact),
            ("Save… (Ctrl+S)", self.save),
            ("Restore… (Ctrl+Shift+R)", self.restore),
        ):
            ttk.Button(bar, text=label, command=command).pack(side="left", padx=3)
        self.summary = tk.StringVar(root)
        ttk.Label(root, textvariable=self.summary, padding=(9, 0)).pack(fill="x")
        panes = ttk.PanedWindow(root, orient="horizontal")
        panes.pack(fill="both", expand=True, padx=6, pady=6)
        self.source_title = tk.StringVar(root)
        self.result_title = tk.StringVar(root)
        self.original = self._pane(panes, self.source_title, self.text_font)
        self.result = self._pane(panes, self.result_title, self.text_font)
        self.original.tag_configure("finding", background="#ffe98a", underline=True)
        self.original.tag_configure("label", foreground="#173f73", background="#dce8f7")
        self.status = tk.StringVar(root)
        ttk.Label(root, textvariable=self.status, padding=6, relief="sunken").pack(
            side="bottom", fill="x"
        )
        root.bind("<Control-KeyPress>", self.on_key)
        self.show_sample()

    def _pane(
        self, panes: ttk.PanedWindow, title: tk.StringVar, face: tkfont.Font
    ) -> tk.Text:
        frame = ttk.Frame(panes)
        panes.add(frame, weight=1)
        ttk.Label(frame, textvariable=title).pack(side="top", anchor="w")
        scroll = ttk.Scrollbar(frame, orient="vertical")
        text = tk.Text(
            frame, wrap="word", font=face, yscrollcommand=scroll.set, state="disabled"
        )
        scroll.configure(command=text.yview)
        scroll.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True)
        return text

    def _run(self, action: Callable[[], str | None]) -> str | None:
        """Run action and show its message; None means the user cancelled."""
        self.status.set("Working…")
        self.root.update_idletasks()
        message, failure = attempt(action)
        self.refresh()
        if failure is not None:
            self.status.set(failure)
            self.dialogs.error(failure)
        else:
            self.status.set(CANCELLED if message is None else message)
        return message

    @staticmethod
    def _fill(text: tk.Text, parts: list[tuple[str, tuple[str, ...]]]) -> None:
        text.configure(state="normal")
        text.delete("1.0", "end")
        for chunk, tags in parts:
            text.insert("end", chunk, tags)
        text.configure(state="disabled")

    def refresh(self) -> None:
        presenter = self.presenter
        self.summary.set(presenter.summary() if presenter.can_redact else "")
        restored = presenter.result_kind == "restored"
        self.source_title.set(
            f"{'Redacted file' if restored else 'Original'}: {presenter.source_label}"
        )
        self._fill(
            self.original,
            [
                (part.text, () if part.role == "plain" else (part.role,))
                for part in presenter.segments()
            ],
        )
        self.result_title.set(
            {
                "none": "Result: press Redact to see the redacted text",
                "redacted": "Redacted text (not saved yet)",
                "restored": "Restored text",
            }[presenter.result_kind]
        )
        self._fill(self.result, [(presenter.result_text, ())])

    def on_key(self, event: object) -> None:
        keysym = str(getattr(event, "keysym", "")).lower()
        state = int(getattr(event, "state", 0))
        name = SHORTCUTS.get((keysym, bool(state & SHIFT)))
        if name is not None:
            getattr(self, name)()

    def show_sample(self) -> None:
        self._run(self.presenter.load_sample)

    def open_file(self) -> None:
        path = self.dialogs.open_path("Open a UTF-8 text file")
        if path is not None:
            self._run(lambda: self.presenter.open_file(path))

    def redact(self) -> None:
        self._run(self.presenter.redact)

    def save(self) -> None:
        kind = self.presenter.result_kind
        if kind == "none":
            self.status.set("Nothing to save yet: redact or restore first.")
        else:
            self._run(
                self._save_redacted if kind == "redacted" else self._save_restored
            )

    def _save_redacted(self) -> str | None:
        out = self.dialogs.save_path("Save the redacted text", "redacted.txt")
        if out is None or not self.dialogs.ask(
            f"{MAP_WARNING}\n\nChoose where to save the map next?"
        ):
            return None
        map_path = self.dialogs.save_path(
            "Save the map (it holds the original values)", f"{out.stem}-map.json"
        )
        if map_path is None:
            return None
        return self.presenter.save_redacted(out, map_path, self.dialogs.ask).message

    def _save_restored(self) -> str | None:
        out = self.dialogs.save_path("Save the restored text", "restored.txt")
        if out is None:
            return None
        return self.presenter.save_restored(out, self.dialogs.ask).message

    def restore(self) -> None:
        redacted = self.dialogs.open_path("Open a redacted file to restore")
        if redacted is None:
            return
        map_path = self.dialogs.open_path("Open the map saved with that file")
        if map_path is None:
            return
        summary = self._run(lambda: self.presenter.restore(redacted, map_path))
        if summary is not None and self.dialogs.ask(
            f"{summary}. Save the restored text?"
        ):
            self._run(self._save_restored)


def open_window() -> int:
    """Open the window on the sample and return 0 once it closes."""
    try:
        root = Root()
    except tk.TclError:
        raise SafeError("could not open a window: no display was found") from None
    remove_send(root)
    Window(root, Presenter(), TkDialogs(root))
    root.mainloop()
    return 0
