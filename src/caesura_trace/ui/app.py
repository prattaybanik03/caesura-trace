"""The desktop window: a thin Tk view over the presenter.

It uses tkinter's widgets, standard dialogs and the clipboard methods of a
widget only, and hands one command to the Tcl interpreter itself: on X11 it
removes Tk's send command. The title, dialogs and status line show messages
the presenter wrote; values appear only inside the texts.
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
from caesura_trace.ui.presenter import MAP_WARNING, Copied, Presenter, attempt

TITLE = "Caesura Trace"
TEXT_SIZE = 12
MIN_TEXT_SIZE = 11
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
# How long typing pauses before the text is scanned again.
DEBOUNCE_MS = 300


class Dialogs(Protocol):
    def open_path(self, title: str) -> Path | None: ...
    def folder_path(self, title: str) -> Path | None: ...
    def save_path(self, title: str, initial: str) -> Path | None: ...
    def ask(self, question: str) -> bool: ...
    def error(self, message: str) -> None: ...


class Clipboard(Protocol):
    def get(self) -> str: ...
    def put(self, text: str) -> None: ...


class TkClipboard:
    """The system clipboard, through a widget's own clipboard methods."""

    def __init__(self, root: tk.Misc) -> None:
        self._root = root

    def get(self) -> str:
        try:
            return str(self._root.clipboard_get())
        except tk.TclError:
            raise SafeError("the clipboard holds no text") from None

    def put(self, text: str) -> None:
        self._root.clipboard_clear()
        self._root.clipboard_append(text)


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

    def folder_path(self, title: str) -> Path | None:
        name = filedialog.askdirectory(parent=self._root, title=title, mustexist=True)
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
        self,
        root: tk.Tk | tk.Toplevel,
        presenter: Presenter,
        dialogs: Dialogs,
        clipboard: Clipboard | None = None,
    ) -> None:
        self.root, self.presenter, self.dialogs = root, presenter, dialogs
        self.clipboard = TkClipboard(root) if clipboard is None else clipboard
        self._pending: str | None = None
        self._folder_job: str | None = None
        self._drawn: dict[str, object] = {}
        root.title(TITLE)
        root.minsize(760, 520)
        for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont"):
            tkfont.nametofont(name, root=root).configure(size=LABEL_SIZE)
        # Kept on the window: Tk deletes a font once its Python object goes.
        self.text_font = tkfont.nametofont("TkFixedFont", root=root).copy()
        # Some displays substitute a smaller bitmap font. Check the size
        # Tk actually selected before trying larger sizes and a fallback.
        for size in (TEXT_SIZE, 14, 16):
            self.text_font.configure(size=size)
            if self.text_font.actual("size") >= MIN_TEXT_SIZE:
                break
        else:
            self.text_font.configure(family="monospace", size=16)
        self.save_label = tk.StringVar(root)
        bar = ttk.Frame(root, padding=6)
        bar.pack(side="top", fill="x")
        self.buttons = [
            self._button(bar, label, command)
            for label, command in (
                ("Open file… (Ctrl+O)", self.open_file),
                ("Scan folder…", self.scan_folder),
                ("Show sample", self.show_sample),
                ("Paste", self.paste),
                ("Redact (Ctrl+R)", self.redact),
                ("Copy redacted", self.copy_redacted),
                (self.save_label, self.save),
                ("Restore… (Ctrl+Shift+R)", self.restore),
            )
        ]
        self.summary = tk.StringVar(root)
        ttk.Label(root, textvariable=self.summary, padding=(9, 0)).pack(fill="x")
        self.status = tk.StringVar(root)
        ttk.Label(root, textvariable=self.status, padding=6, relief="sunken").pack(
            side="bottom", fill="x"
        )
        rows = ttk.PanedWindow(root, orient="vertical")
        rows.pack(fill="both", expand=True, padx=6, pady=6)
        self._rows, self._folder_shown = rows, False
        top = ttk.PanedWindow(rows, orient="horizontal")
        rows.add(top, weight=3)
        lower = ttk.Frame(rows)
        rows.add(lower, weight=2)
        reply_bar = ttk.Frame(lower)
        reply_bar.pack(side="top", fill="x")
        self.buttons += [
            self._button(reply_bar, label, command)
            for label, command in (
                ("Restore reply", self.restore_reply),
                ("Copy restored", self.copy_restored),
            )
        ]
        bottom = ttk.PanedWindow(lower, orient="horizontal")
        bottom.pack(fill="both", expand=True)
        self.source_title = tk.StringVar(root)
        self.result_title = tk.StringVar(root)
        self.original = self._pane(top, self.source_title, editable=True)
        self.result = self._pane(top, self.result_title, editable=False)
        reply_title = "AI reply: paste the answer here, then press Restore reply"
        self.reply = self._pane(bottom, tk.StringVar(root, reply_title), editable=True)
        self.restored = self._pane(
            bottom, tk.StringVar(root, "Restored reply"), editable=False
        )
        self.original.tag_configure("finding", background="#ffe98a", underline=True)
        self.original.tag_configure("label", foreground="#173f73", background="#dce8f7")
        self._editable(self.original, self._original_edited)
        self._editable(self.reply, self._reply_edited)
        self._folder_panel(rows)
        root.bind("<Control-KeyPress>", self.on_key)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.show_sample()

    @staticmethod
    def _button(
        bar: ttk.Frame, label: str | tk.StringVar, command: Callable[[], None]
    ) -> ttk.Button:
        if isinstance(label, tk.StringVar):
            button = ttk.Button(bar, textvariable=label, command=command)
        else:
            button = ttk.Button(bar, text=label, command=command)
        button.pack(side="left", padx=3)
        return button

    def _pane(
        self, panes: ttk.PanedWindow, title: tk.StringVar, editable: bool
    ) -> tk.Text:
        frame = ttk.Frame(panes)
        panes.add(frame, weight=1)
        ttk.Label(frame, textvariable=title).pack(side="top", anchor="w")
        scroll = ttk.Scrollbar(frame, orient="vertical")
        text = tk.Text(
            frame,
            wrap="word",
            font=self.text_font,
            yscrollcommand=scroll.set,
            state="normal" if editable else "disabled",
            undo=False,
        )
        scroll.configure(command=text.yview)
        scroll.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True)
        return text

    def _folder_panel(self, rows: ttk.PanedWindow) -> None:
        """The folder scan's list; added to the window by the first scan."""
        self.folder_frame = frame = ttk.Frame(rows)
        bar = ttk.Frame(frame)
        bar.pack(side="top", fill="x")
        self.folder_heading = tk.StringVar(self.root)
        ttk.Label(bar, textvariable=self.folder_heading).pack(side="left")
        self.cancel_button = ttk.Button(
            bar, text="Cancel scan", command=self.cancel_scan, state="disabled"
        )
        self.cancel_button.pack(side="right", padx=3)
        scroll = ttk.Scrollbar(frame, orient="vertical")
        self.folder_list = ttk.Treeview(
            frame,
            columns=("found",),
            height=6,
            selectmode="browse",
            yscrollcommand=scroll.set,
        )
        self.folder_list.heading("#0", text="File with findings: choose one to open")
        self.folder_list.heading("found", text="Findings by kind")
        scroll.configure(command=self.folder_list.yview)
        scroll.pack(side="right", fill="y")
        self.folder_list.pack(side="left", fill="both", expand=True)
        self.folder_list.bind("<<TreeviewSelect>>", self._folder_chosen)

    def _editable(self, pane: tk.Text, edited: Callable[[], None]) -> None:
        """Route an edit, a paste and Control keys in pane through the window."""

        def modified(event: object) -> None:
            # Tk reports the flag turning on and off; only an edit sets it.
            if pane.edit_modified():
                pane.edit_modified(False)
                edited()

        def key(event: object) -> str | None:
            if str(getattr(event, "keysym", "")).lower() == "v":
                return self._paste_into(pane)
            # Stops the text's own Control bindings, such as Ctrl+O's newline.
            return "break" if self.on_key(event) else None

        pane.bind("<<Modified>>", modified)
        pane.bind("<<Paste>>", lambda event: self._paste_into(pane))
        pane.bind("<Control-KeyPress>", key)

    def _paste_into(self, pane: tk.Text) -> str:
        """Paste the clipboard at the cursor, unless it is too large or a map."""
        text, failure = attempt(self._clipboard_text)
        if text is None:
            self._fail(failure or "the clipboard holds no text")
            return "break"
        if pane.tag_ranges("sel"):
            pane.delete("sel.first", "sel.last")
        # No tags: pasted text is the user's, never a kind label.
        pane.insert("insert", text, ())
        pane.see("insert")
        return "break"

    def _clipboard_text(self) -> str:
        text = self.clipboard.get()
        self.presenter.check_paste(text)
        return text

    def _original_edited(self) -> None:
        message = self.presenter.text_edited()
        self.refresh()
        if message is not None:
            self.status.set(message)
        if self._pending is not None:
            self.root.after_cancel(self._pending)
        self._pending = self.root.after(DEBOUNCE_MS, self._rescan)

    def _reply_edited(self) -> None:
        self.presenter.reply_edited()
        self.refresh()

    def _typed(self) -> tuple[str, int]:
        """The original pane's text without the kind labels, and the cursor in it."""
        pane = self.original
        ranges = [str(index) for index in pane.tag_ranges("label")]
        bounds = [*zip(ranges[::2], ranges[1::2], strict=True), ("end-1c", "end-1c")]
        pieces: list[str] = []
        cursor: int | None = None
        start = "1.0"
        for low, high in bounds:
            if cursor is None and pane.compare("insert", "<=", low):
                cursor = sum(map(len, pieces))
                if pane.compare("insert", ">", start):
                    cursor += len(pane.get(start, "insert"))
            pieces.append(pane.get(start, low))
            start = high
        return "".join(pieces), cursor or 0

    def _rescan(self) -> None:
        self._pending = None
        text, cursor = self._typed()
        self._run(lambda: self.presenter.use_text(text), cursor)

    def sync(self) -> None:
        """Take in an edit not yet scanned, so an action sees the text on screen."""
        for pane, edited in (
            (self.original, self._original_edited),
            (self.reply, self._reply_edited),
        ):
            if pane.edit_modified():
                pane.edit_modified(False)
                edited()
        if self._pending is not None:
            self.root.after_cancel(self._pending)
            self._rescan()

    def _fail(self, message: str) -> None:
        self.status.set(message)
        self.dialogs.error(message)

    def _run(
        self, action: Callable[[], str | None], cursor: int | None = None
    ) -> str | None:
        """Run action and show its message; None means the user cancelled."""
        self.sync()
        self.status.set("Working…")
        self.root.update_idletasks()
        message, failure = attempt(action)
        self.refresh(cursor)
        if failure is not None:
            self._fail(failure)
        else:
            self.status.set(CANCELLED if message is None else message)
        return message

    def _fill(self, text: tk.Text, parts: list[tuple[str, tuple[str, ...]]]) -> None:
        editable = text is self.original
        text.configure(state="normal")
        text.delete("1.0", "end")
        for chunk, tags in parts:
            text.insert("end", chunk, tags)
        if not editable:
            text.configure(state="disabled")
        text.edit_modified(False)

    def refresh(self, cursor: int | None = None) -> None:
        """Redraw what changed; a cursor redraws the original pane and keeps it."""
        presenter = self.presenter
        self.summary.set(presenter.summary() if presenter.can_redact else "")
        restored = presenter.result_kind == "restored"
        self.save_label.set(f"Save {'restored' if restored else 'redacted'}… (Ctrl+S)")
        self.source_title.set(
            f"{'Redacted file' if restored else 'Original'}: {presenter.source_label}"
        )
        source = (presenter.source_text, presenter.findings)
        if cursor is not None or self._drawn.get("source") != source:
            top = self.original.yview()[0]
            self._fill(
                self.original,
                [
                    (part.text, () if part.role == "plain" else (part.role,))
                    for part in presenter.segments()
                ],
            )
            self._drawn["source"] = source
            if cursor is not None:
                shown = presenter.shown_offset(cursor)
                self.original.mark_set("insert", f"1.0 + {shown} chars")
                self.original.yview_moveto(top)
        self.result_title.set(
            {
                "none": "Result: press Redact to see the redacted text",
                "redacted": "Redacted text (not saved yet)",
                "restored": "Restored text",
            }[presenter.result_kind]
        )
        for pane, key, text in (
            (self.result, "result", presenter.result_text),
            (self.restored, "restored", presenter.restored_reply or ""),
        ):
            if self._drawn.get(key) != text:
                self._fill(pane, [(text, ())])
                self._drawn[key] = text

    def on_key(self, event: object) -> bool:
        keysym = str(getattr(event, "keysym", "")).lower()
        state = int(getattr(event, "state", 0))
        name = SHORTCUTS.get((keysym, bool(state & SHIFT)))
        if name is not None:
            getattr(self, name)()
        return name is not None

    def show_sample(self) -> None:
        self._run(self.presenter.load_sample)

    def open_file(self) -> None:
        path = self.dialogs.open_path("Open a UTF-8 text file")
        if path is None:
            self.status.set(CANCELLED)
            return
        self._run(lambda: self.presenter.open_file(path))

    def paste(self) -> None:
        """Replace the text worked on with the clipboard's."""
        self._run(lambda: self.presenter.use_text(self._clipboard_text()))

    def scan_folder(self) -> None:
        """Choose a folder and scan it a few entries at a time; writes nothing."""
        self.sync()
        path = self.dialogs.folder_path("Choose a folder to scan")
        if path is None:
            self.status.set("Cancelled; nothing was scanned.")
            return
        self._stop_folder_job()
        if not self._folder_shown:
            self._rows.add(self.folder_frame, weight=1)
            self._folder_shown = True
        self.folder_list.delete(*self.folder_list.get_children())
        self.folder_heading.set("Folder scan")
        if self._run(lambda: self.presenter.start_folder(path)) is not None:
            self.cancel_button.configure(state="normal")
            self._folder_job = self.root.after(1, self._folder_tick)

    def _folder_tick(self) -> None:
        # One step per callback: Tk handles clicks and redraws in between.
        self._folder_job = None
        message, failure = attempt(self.presenter.folder_step)
        if failure is not None:
            self._folder_ended("Folder scan stopped")
            self._fail(failure)
        elif self.presenter.folder_running:
            self.status.set(message or "")
            self._folder_job = self.root.after(1, self._folder_tick)
        else:
            self.status.set(message or "")
            self._folder_ended(message or "")
            for index, row in enumerate(self.presenter.folder_rows):
                self.folder_list.insert(
                    "", "end", iid=str(index), text=row.name, values=(row.kinds,)
                )

    def _folder_ended(self, heading: str) -> None:
        self.cancel_button.configure(state="disabled")
        self.folder_heading.set(heading)

    def _stop_folder_job(self) -> None:
        if self._folder_job is not None:
            self.root.after_cancel(self._folder_job)
            self._folder_job = None

    def cancel_scan(self) -> None:
        self._stop_folder_job()
        message = self.presenter.cancel_folder()
        self._folder_ended(message)
        self.status.set(message)

    def _folder_chosen(self, event: object) -> None:
        chosen = self.folder_list.selection()
        if chosen:
            index = int(chosen[0])
            self._run(lambda: self.presenter.open_listed(index))

    def redact(self) -> None:
        self._run(self.presenter.redact)

    def _copy(self, take: Callable[[], Copied]) -> str:
        copied = take()
        self.clipboard.put(copied.text)
        return copied.message

    def copy_redacted(self) -> None:
        self._run(lambda: self._copy(self.presenter.copy_redacted))

    def copy_restored(self) -> None:
        self._run(lambda: self._copy(self.presenter.copy_restored))

    def restore_reply(self) -> None:
        """Restore the reply pane with this window's map, or a map file chosen."""
        self.sync()
        reply = self.reply.get("1.0", "end-1c")
        map_path = None
        if not self.presenter.has_session_map:
            map_path = self.dialogs.open_path("Open the map saved with the redaction")
            if map_path is None:
                self.status.set(CANCELLED)
                return
        self._run(lambda: self.presenter.restore_reply(reply, map_path))

    def save(self) -> None:
        self.sync()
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
            self.status.set(CANCELLED)
            return
        map_path = self.dialogs.open_path("Open the map saved with that file")
        if map_path is None:
            self.status.set(CANCELLED)
            return
        summary = self._run(lambda: self.presenter.restore(redacted, map_path))
        if summary is not None and self.dialogs.ask(
            f"{summary}. Save the restored text?"
        ):
            self._run(self._save_restored)

    def close(self) -> None:
        """Close the window, asking first while a map exists only in memory."""
        question = self.presenter.close_question()
        if question is not None and not self.dialogs.ask(question):
            return
        if self._pending is not None:
            self.root.after_cancel(self._pending)
            self._pending = None
        if self.presenter.folder_running:
            self.cancel_scan()
        self.root.destroy()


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
