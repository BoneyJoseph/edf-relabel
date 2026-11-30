"""BNEL EDF Relabel window.

Source: one EDF/BDF with the right channel names. Targets: EDFs of the same
session that came out with default names (C1, C2, ...). Copy names writes the
source's labels into each target's header in place, keeping a header backup
next to it until Clear backups.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tkinter as tk
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import APP_NAME, CREDIT, core, settings
from .theme import ERROR, MUTED, SURFACE, WARNING, Theme
from .widgets import ResearchBanner, Tooltip

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
except Exception:   # drag and drop is optional
    DND_FILES = TkinterDnD = None

ASSETS = Path(__file__).resolve().parent / "assets"
OK_GREEN = "#3D6B4C"
EDF_TYPES = [("EDF / BDF files", "*.edf *.bdf *.EDF *.BDF"), ("All files", "*.*")]


def _enable_hidpi() -> None:
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass


def _set_icon(root: tk.Tk) -> None:
    try:
        if sys.platform == "win32":
            import ctypes   # own taskbar group/icon instead of python.exe's
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("BNEL.EDFRelabel")
            root.iconbitmap(default=str(ASSETS / "app-icon.ico"))
        else:
            imgs = [tk.PhotoImage(master=root, file=str(ASSETS / f"app-icon-{n}.png"))
                    for n in (16, 32, 64)]
            root.iconphoto(True, *imgs)
            root._icon_refs = imgs
    except Exception:
        pass   # an icon problem must never stop the app


def _reveal(path: Path) -> None:
    try:
        if sys.platform == "win32" and path.exists():
            subprocess.Popen(["explorer", "/select,", str(path)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path.parent)])
    except Exception:
        pass


def _preview(names: list[str], n: int = 6) -> str:
    shown = ", ".join(x or "(blank)" for x in names[:n])
    return shown + (", …" if len(names) > n else "")


def _rate(h: core.Header) -> str:
    rates = sorted(set(round(x, 3) for x in h.fs()))
    if not rates:
        return "?"
    return f"{rates[0]:g} Hz" if len(rates) == 1 else f"{rates[0]:g}–{rates[-1]:g} Hz"


@dataclass
class Row:
    path: Path
    iid: str
    header: core.Header | None = None
    check: core.Check | None = None
    state: str = ""            # source | ready | matches | held | mismatch | error | done | restored | failed
    include: bool = False
    message: str = ""
    backup: bool = False
    notes: list[str] = field(default_factory=list)


class App(ttk.Frame):
    COLUMNS = (("name", "File", 260, "w"), ("start", "Start", 165, "w"),
               ("chans", "Channels", 74, "e"), ("names", "Current names", 230, "w"),
               ("status", "Status", 300, "w"))

    def __init__(self, root: tk.Tk):
        self.theme = getattr(root, "_bnel_theme", None) or Theme(root)   # once per root
        root._bnel_theme = self.theme
        u = self.theme.u
        super().__init__(root, padding=(u(12), u(10), u(12), u(4)))
        self.root = root
        self.grid(row=0, column=0, sticky="nsew")
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        self.rows: dict[str, Row] = {}
        self.order: list[str] = []
        self._iid = 0
        self.source: core.Header | None = None
        self.source_error = ""
        self.source_auto = False
        self.cfg = settings.load()
        self.last_dir = self.cfg.get("last_dir", "")
        self.v_source = tk.StringVar()
        self.v_recursive = tk.BooleanVar(value=bool(self.cfg.get("recursive", True)))
        self.v_recursive.trace_add("write", lambda *_: self._save_settings())
        self._build()
        self._enable_drop()
        self._refresh()

    # ======================================================================
    # layout
    # ======================================================================
    def _card(self, row: int, pady=(0, 0), weight=0) -> ttk.Frame:
        u = self.theme.u
        card = ttk.Frame(self, style="Card.TFrame", padding=(u(14), u(12), u(14), u(12)))
        card.grid(row=row, column=0, sticky="nsew", pady=pady)
        self.rowconfigure(row, weight=weight)
        return card

    def _build(self) -> None:
        t, u = self.theme, self.theme.u
        self.columnconfigure(0, weight=1, minsize=u(860))

        def icon(kind, normal=""):
            return (t.icon(kind, normal), "disabled", t.icon(kind, "muted"))

        # --- header ---
        head = ttk.Frame(self)
        head.grid(row=0, column=0, sticky="ew", pady=(0, u(10)))
        head.columnconfigure(1, weight=1)
        size = min((24, 32, 48, 64), key=lambda n: abs(n - 28 * t.factor))
        self._title_icon = tk.PhotoImage(master=self.root, file=str(ASSETS / f"app-icon-{size}.png"))
        title = ttk.Frame(head)
        title.grid(row=0, column=0, sticky="w")
        ttk.Label(title, image=self._title_icon).grid(row=0, column=0, padx=(0, u(10)))
        ttk.Label(title, text=APP_NAME, style="Title.TLabel").grid(row=0, column=1)
        self.banner = ResearchBanner(head, scale=t.factor)
        self.banner.grid(row=0, column=2, sticky="e")
        head.bind("<Configure>", lambda e: self.banner.fit(
            e.width - title.winfo_reqwidth() - u(24)))

        # --- source card ---
        c = self.source_card = self._card(1)
        c.columnconfigure(0, weight=1)
        top = ttk.Frame(c, style="Inner.TFrame")
        top.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, u(8)))
        top.columnconfigure(0, weight=1)
        ttk.Label(top, text="Source (right names)", style="CardHeading.TLabel").grid(
            row=0, column=0, sticky="w")
        self.l_src_kind = ttk.Label(top, text="", style="CardMuted.TLabel")
        self.l_src_kind.grid(row=0, column=1, sticky="e")
        self.e_source = ttk.Entry(c, textvariable=self.v_source)
        self.e_source.grid(row=1, column=0, sticky="ew")
        self.e_source.bind("<Return>", lambda e: self._set_source_typed())
        Tooltip(self.e_source, "Drop the EDF with the right channel names here, or type a "
                               "path and press Enter")
        self.b_source = ttk.Button(c, image=icon("open"), style="Icon.TButton",
                                   command=self._browse_source)
        self.b_source.grid(row=1, column=1, padx=(u(8), 0))
        Tooltip(self.b_source, "Choose the source EDF")
        self.l_src = ttk.Label(c, text="", style="CardHint.TLabel")
        self.l_src.grid(row=2, column=0, columnspan=2, sticky="w", pady=(u(6), 0))

        # --- targets card ---
        c = self.target_card = self._card(2, pady=(u(12), 0), weight=1)
        c.columnconfigure(0, weight=1)
        c.rowconfigure(1, weight=1)
        top = ttk.Frame(c, style="Inner.TFrame")
        top.grid(row=0, column=0, sticky="ew", pady=(0, u(8)))
        top.columnconfigure(0, weight=1)
        ttk.Label(top, text="Targets (default names)", style="CardHeading.TLabel").grid(
            row=0, column=0, sticky="w")
        self.l_summary = ttk.Label(top, text="", style="CardMuted.TLabel")
        self.l_summary.grid(row=0, column=1, sticky="e")

        box = tk.Frame(c, background=SURFACE, highlightthickness=1,
                       highlightbackground="#E3E4E1", highlightcolor="#E3E4E1")
        box.grid(row=1, column=0, sticky="nsew")
        box.columnconfigure(0, weight=1)
        box.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(box, columns=[k for k, *_ in self.COLUMNS], show="headings",
                                 selectmode="extended", height=8)
        for key, text, width, anchor in self.COLUMNS:
            self.tree.heading(key, text=text, anchor=anchor)
            self.tree.column(key, width=u(width), minwidth=u(50), anchor=anchor,
                             stretch=key in ("name", "names", "status"))
        self.tree.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(box, orient="vertical", command=self.tree.yview)
        sb.grid(row=0, column=1, sticky="ns")

        def autohide(first, last):
            if float(first) <= 0 and float(last) >= 1:
                sb.grid_remove()
            else:
                sb.grid()
            sb.set(first, last)
        self.tree.configure(yscrollcommand=autohide)
        for tag, colour in (("muted", MUTED), ("bad", ERROR), ("warn", WARNING),
                            ("ok", OK_GREEN)):
            self.tree.tag_configure(tag, foreground=colour)
        self.empty = tk.Label(box, text="", background=SURFACE, foreground=MUTED, font="BnelBody")
        self.empty.place(relx=0.5, rely=0.55, anchor="center")
        self.tree.bind("<Delete>", lambda e: self._remove_selected())
        self.tree.bind("<BackSpace>", lambda e: self._remove_selected())
        self.tree.bind("<Button-3>", self._on_menu)
        self.tree.bind("<Button-2>" if sys.platform == "darwin" else "<Control-Button-1>",
                       self._on_menu)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._refresh())
        _TreeTooltip(self.tree, self._row_tooltip)

        low = ttk.Frame(c, style="Inner.TFrame")
        low.grid(row=2, column=0, sticky="ew", pady=(u(6), 0))
        low.columnconfigure(0, weight=1)
        self.l_note = ttk.Label(low, text="", style="CardHint.TLabel")
        self.l_note.grid(row=0, column=0, sticky="w")
        self.k_recursive = ttk.Checkbutton(low, text="Include subfolders",
                                           variable=self.v_recursive)
        self.k_recursive.grid(row=0, column=1, sticky="e")

        # --- command row ---
        cmd = ttk.Frame(self)
        cmd.grid(row=3, column=0, sticky="ew", pady=(u(12), 0))
        cmd.columnconfigure(3, weight=1)
        self.b_folder = ttk.Button(cmd, text="Add folder", image=icon("folder"), compound="left",
                                   command=self._browse_folder)
        self.b_files = ttk.Button(cmd, text="Add files", image=icon("add"), compound="left",
                                  command=self._browse_files)
        self.b_remove = ttk.Button(cmd, text="Remove", image=icon("remove"), compound="left",
                                   command=self._remove_selected)
        for i, b in enumerate((self.b_folder, self.b_files, self.b_remove)):
            b.grid(row=0, column=i, padx=(0, u(8)))
        Tooltip(self.b_remove, "Take the selected files off the list (files are not touched)")
        self.b_restore = ttk.Button(cmd, text="Restore names", command=self._restore)
        self.b_restore.grid(row=0, column=4, padx=(0, u(8)))
        Tooltip(self.b_restore, "Put the original names back from the backups "
                                "(selected files, or all with a backup)")
        self.b_clear = ttk.Button(cmd, text="Clear backups", image=icon("clean"),
                                  compound="left", command=self._clear_backups)
        self.b_clear.grid(row=0, column=5, padx=(0, u(8)))
        Tooltip(self.b_clear, "Delete the header backups once the renamed files are checked "
                              "(selected files, or all with a backup)")
        self.b_copy = ttk.Button(cmd, text="Copy names", image=icon("export", "white"),
                                 compound="left", style="Accent.TButton", command=self._copy)
        self.b_copy.grid(row=0, column=6, sticky="e")
        Tooltip(self.b_copy, "Write the source's channel names into each ready target. "
                             "Only the names in the header change; samples, annotations "
                             "and all other header fields stay as they are.")

        # --- footer ---
        foot = ttk.Frame(self)
        foot.grid(row=5, column=0, sticky="ew", pady=(u(10), u(4)))
        foot.columnconfigure(0, weight=1)
        self.l_status = ttk.Label(foot, text="Ready", style="Status.TLabel", width=1)
        self.l_status.grid(row=0, column=0, sticky="ew")
        ttk.Label(foot, text=CREDIT, style="Credit.TLabel").grid(
            row=0, column=1, sticky="e", padx=(u(16), 0))

        self.menu = tk.Menu(self.root, tearoff=False)

    # ======================================================================
    # drag and drop
    # ======================================================================
    def _enable_drop(self) -> None:
        self.dnd = False
        if TkinterDnD is None:
            return
        try:
            TkinterDnD._require(self.root)
        except Exception:
            return
        self.dnd = True

        def register(w, handler):
            try:
                w.drop_target_register(DND_FILES)
                w.dnd_bind("<<Drop>>", handler)
            except Exception:
                pass
            for child in w.winfo_children():
                if child is not self.source_card:
                    register(child, handler)
        register(self.root, self._on_drop_targets)
        register(self.source_card, self._on_drop_source)

    def _paths(self, event) -> list[Path]:
        return [Path(p) for p in self.root.tk.splitlist(event.data)]

    def _on_drop_source(self, event):
        files = [p for p in self._paths(event) if p.is_file() and core.is_edf(p)]
        if len(files) == 1:
            self._set_source(files[0])
        elif files:   # several files on the source: first is the source, rest targets
            self._set_source(files[0])
            self._add(files[1:])
        else:
            self._status("Drop one EDF / BDF file on the source", error=True)
        return event.action

    def _on_drop_targets(self, event):
        paths = self._paths(event)
        if not any(p.is_dir() or (p.is_file() and core.is_edf(p)) for p in paths):
            self._status("Drop EDF / BDF files, or folders with them", error=True)
            return event.action
        self._add(paths)
        return event.action

    # ======================================================================
    # source
    # ======================================================================
    def _browse_source(self) -> None:
        name = filedialog.askopenfilename(parent=self.root, title="EDF with the right channel names",
                                          initialdir=self.last_dir or None, filetypes=EDF_TYPES)
        if name:
            self._remember_dir(Path(name).parent)
            self._set_source(Path(name))

    def _set_source_typed(self) -> None:
        p = Path(self.v_source.get().strip().strip('"'))
        if p.is_file():
            self._set_source(p)
        else:
            self._status("Source file not found", error=True)

    def _set_source(self, path: Path, auto: bool = False) -> None:
        self.v_source.set(str(path))
        self.source_auto = auto
        try:
            h = core.read_header(path)
        except (OSError, core.EdfError) as e:
            self.source, self.source_error = None, f"Can't read the source: {e}"
        else:
            self.source = h
            self.source_error = ("Its names look like default names (C1, C2, …). "
                                 "Choose a file with the right names."
                                 if core.looks_default(h.channel_labels) else "")
        self._recheck_all()
        if self.source and not self.source_error:
            self._status(f"Source: {path.name}")

    def _source_ok(self) -> bool:
        return self.source is not None and not self.source_error

    # ======================================================================
    # targets
    # ======================================================================
    def _browse_folder(self) -> None:
        folder = filedialog.askdirectory(parent=self.root, initialdir=self.last_dir or None,
                                         title="Folder with the EDFs to fix")
        if folder:
            self._remember_dir(Path(folder))
            self._add([Path(folder)])

    def _browse_files(self) -> None:
        names = filedialog.askopenfilenames(parent=self.root, title="EDFs to fix",
                                            initialdir=self.last_dir or None, filetypes=EDF_TYPES)
        if names:
            self._remember_dir(Path(names[0]).parent)
            self._add([Path(n) for n in names])

    def _add(self, paths: list[Path]) -> None:
        self.root.configure(cursor="watch")
        self.root.update_idletasks()
        try:
            files = core.find_edfs(paths, recursive=self.v_recursive.get())
            known = {os.path.normcase(str(self.rows[i].path.resolve())) for i in self.order}
            new = [f for f in files if os.path.normcase(str(f.resolve())) not in known]
            for f in new:
                self._iid += 1
                iid = f"r{self._iid}"
                row = Row(f, iid)
                try:
                    row.header = core.read_header(f)
                except (OSError, core.EdfError) as e:
                    row.state, row.message = "error", str(e)
                row.backup = core.backup_path(f).exists()
                self.rows[iid] = row
                self.order.append(iid)
                self.tree.insert("", "end", iid=iid)
            if not self.source:
                self._auto_source(new)
            for iid in self.order:
                if self.rows[iid].path in new:
                    self._check(self.rows[iid])
            self._redraw()
            if not files:
                self._status("No EDF / BDF files found there", error=True)
            elif not new:
                self._status("Those files are already in the list")
            else:
                self._status(f"Added {len(new)} file{'s' * (len(new) != 1)}")
        finally:
            self.root.configure(cursor="")

    def _auto_source(self, new: list[Path]) -> None:
        """No source yet: if the added files hold one set of real names, use it."""
        good = [self.rows[i] for i in self.order
                if self.rows[i].header and not core.looks_default(self.rows[i].header.channel_labels)
                and self.rows[i].path in new]
        if not good:
            return
        sets = Counter(r.header.label_block for r in good)
        if len(sets) != 1:
            return
        bad = [self.rows[i] for i in self.order if self.rows[i].header
               and core.looks_default(self.rows[i].header.channel_labels)]
        if bad:
            self._set_source(good[0].path, auto=True)

    def _check(self, row: Row) -> None:
        if row.state in ("error",) and row.header is None:
            return
        row.message, row.include, row.check = "", False, None
        if self.source and core.same_file(row.path, self.source.path):
            row.state = "source"
            return
        if not self._source_ok():
            row.state = ""
            return
        row.check = core.compare(self.source, row.header)
        row.state = row.check.status
        row.include = row.state == core.READY

    def _recheck_all(self) -> None:
        for iid in self.order:
            r = self.rows[iid]
            if r.header is not None:
                try:
                    r.header = core.read_header(r.path)
                    r.backup = core.backup_path(r.path).exists()
                except (OSError, core.EdfError) as e:
                    r.header, r.state, r.message = None, "error", str(e)
                    continue
                self._check(r)
        self._redraw()

    def _remove_selected(self) -> None:
        for iid in self.tree.selection():
            self.tree.delete(iid)
            self.order.remove(iid)
            del self.rows[iid]
        self._redraw()

    # ======================================================================
    # actions
    # ======================================================================
    def _to_copy(self) -> list[Row]:
        return [self.rows[i] for i in self.order
                if self.rows[i].include and self.rows[i].state in (core.READY, core.HELD)]

    def _with_backup(self) -> list[Row]:
        sel = [self.rows[i] for i in self.tree.selection() if self.rows[i].backup]
        return sel or [self.rows[i] for i in self.order if self.rows[i].backup]

    def _copy(self) -> None:
        rows = self._to_copy()
        if not rows or not self._source_ok():
            return
        held = sum(r.state == core.HELD for r in rows)
        noted = [r for r in rows if r.check and r.check.notes]
        extra = (f"\n\n{held} of them had their own names and {'was' if held == 1 else 'were'} "
                 "included on purpose." if held else "")
        if noted:
            extra += "\n\nWorth a look first:\n" + "\n".join(
                f"• {r.path.name}: {r.check.notes[0]}" for r in noted[:6])
        if not messagebox.askokcancel(
                "Copy names",
                f"Copy the {len(self.source.channels)} channel names from {self.source.path.name} "
                f"into {len(rows)} file{'s' * (len(rows) != 1)}?\n\nOnly the names in each "
                f"file's header change. A backup of each header is kept next to the file "
                f"until you clear it.{extra}", parent=self.root):
            return
        done = failed = 0
        for r in rows:
            try:
                r.header, made = core.copy_names(self.source, r.path)
                r.backup = core.backup_path(r.path).exists()
                r.state, r.include, r.message = "done", False, ""
                done += 1
            except core.EdfError as e:
                r.state, r.include, r.message = "failed", False, str(e)
                failed += 1
        self._redraw()
        if failed:
            self._status(f"Names copied to {done} file{'s' * (done != 1)}; {failed} failed "
                         "(hover for the reason)", error=True)
        else:
            self._status(f"Names copied to {done} file{'s' * (done != 1)} and checked. Look at "
                         "them, then Clear backups.")

    def _clear_backups(self) -> None:
        rows = self._with_backup()
        if not rows:
            return
        if not messagebox.askyesno(
                "Clear backups",
                f"Delete the header backup of {len(rows)} file{'s' * (len(rows) != 1)}?\n\n"
                "The original names can't be restored afterwards.", parent=self.root,
                icon="warning"):
            return
        n = 0
        for r in rows:
            try:
                core.clear_backup(r.path)
                n += 1
            except core.EdfError as e:
                r.message = str(e)
            r.backup = core.backup_path(r.path).exists()
        self._redraw()
        self._status(f"Deleted {n} backup{'s' * (n != 1)}")

    def _restore(self) -> None:
        rows = self._with_backup()
        if not rows:
            return
        if not messagebox.askokcancel(
                "Restore names",
                f"Put the original channel names back in {len(rows)} "
                f"file{'s' * (len(rows) != 1)}? Their backups are deleted afterwards.",
                parent=self.root):
            return
        n = 0
        for r in rows:
            try:
                r.header = core.restore(r.path)
                r.backup = False
                r.state, r.include, r.message = "restored", False, ""
                n += 1
            except core.EdfError as e:
                r.state, r.message = "failed", str(e)
        self._redraw()
        self._status(f"Original names restored in {n} file{'s' * (n != 1)}")

    def _include(self, rows: list[Row], on: bool) -> None:
        rows = [r for r in rows if r.state == core.HELD]
        if on and rows:
            why = "\n".join(f"• {r.path.name}: {r.check.cautions[0]}" for r in rows[:8])
            if not messagebox.askyesno(
                    "Include anyway",
                    f"These files were held back:\n\n{why}\n\nInclude them anyway?",
                    parent=self.root, icon="warning"):
                return
        for r in rows:
            r.include = on
        self._redraw()

    # ======================================================================
    # menu, tooltips
    # ======================================================================
    def _on_menu(self, e) -> None:
        iid = self.tree.identify_row(e.y)
        if not iid:
            return
        if iid not in self.tree.selection():
            self.tree.selection_set(iid)
        rows = [self.rows[i] for i in self.tree.selection()]
        r = self.rows[iid]
        m = self.menu
        m.delete(0, "end")
        held = [x for x in rows if x.state == core.HELD]
        if any(not x.include for x in held):
            m.add_command(label="Include anyway…", command=lambda: self._include(held, True))
        if any(x.include for x in held):
            m.add_command(label="Hold back", command=lambda: self._include(held, False))
        if r.header and len(rows) == 1 and r.state != "source" and \
                not core.looks_default(r.header.channel_labels):
            m.add_command(label="Use as source", command=lambda: self._set_source(r.path))
        if any(x.backup for x in rows):
            if m.index("end") is not None:
                m.add_separator()
            m.add_command(label="Restore original names…", command=self._restore)
            m.add_command(label="Delete backup…", command=self._clear_backups)
        if m.index("end") is not None:
            m.add_separator()
        m.add_command(label="Show in folder", command=lambda: _reveal(r.path))
        m.add_command(label="Remove from list", command=self._remove_selected)
        m.tk_popup(e.x_root, e.y_root)

    def _row_tooltip(self, iid: str) -> str:
        r = self.rows.get(iid)
        if not r:
            return ""
        lines = [str(r.path)]
        if r.header:
            h = r.header
            lines.append(f"{h.kind} · {len(h.channels)} channels · {_rate(h)} · start {h.start}")
            lines.append(f"Names: {_preview(h.channel_labels, 10)}")
        if r.check:
            for p in r.check.problems:
                lines.append(f"✗ {p}")
            for c in r.check.cautions:
                lines.append(f"! {c}")
            for n in r.check.notes:
                lines.append(f"Note: {n}")
        if r.message:
            lines.append(r.message)
        if r.backup:
            lines.append(f"Backup: {core.backup_path(r.path).name}")
        return "\n".join(lines)

    # ======================================================================
    # drawing
    # ======================================================================
    def _status_of(self, r: Row) -> tuple[str, str]:
        bk = " · backup kept" if r.backup else ""
        if r.state == "source":
            return "This is the source", "muted"
        if r.state == "error":
            return f"Unreadable: {r.message}", "bad"
        if r.state == "failed":
            return f"Failed: {r.message}", "bad"
        if r.state == "done":
            return "Names copied and checked" + bk, "ok"
        if r.state == "restored":
            return "Original names restored", "muted"
        if not self._source_ok():
            return ("Choose the source" + bk), "muted"
        c = r.check
        note = f" · {c.short}" if c.notes else ""
        if r.state == core.MATCHES:
            return "Names match the source" + bk + note, "ok" if r.backup else "muted"
        if r.state == core.READY:
            return f"Ready: {c.changes} names to copy" + bk + note, "warn" if c.notes else ""
        if r.state == core.HELD:
            if r.include:
                return f"Included: {c.changes} names to copy (had its own names)" + bk, "warn"
            return "Held back: has its own names", "warn"
        if r.state == core.MISMATCH:
            return f"Can't change: {c.problems[0]}", "bad"
        return "", ""

    def _redraw(self) -> None:
        for iid in self.order:
            r = self.rows[iid]
            h = r.header
            text, tag = self._status_of(r)
            self.tree.item(iid, values=(
                r.path.name, h.start if h else "", len(h.channels) if h else "",
                _preview(h.channel_labels) if h else "", text), tags=(tag,) if tag else ())
        self._refresh()

    def _refresh(self) -> None:
        # source card
        s = self.source
        if s:
            self.l_src_kind.configure(text=f"{s.kind} · {len(s.channels)} channels · {_rate(s)}")
            if self.source_error:
                self.l_src.configure(text=self.source_error, style="CardError.TLabel")
            else:
                lead = "Picked from the added files · " if self.source_auto else ""
                self.l_src.configure(text=lead + _preview(s.channel_labels, 10),
                                     style="CardHint.TLabel")
        else:
            self.l_src_kind.configure(text="")
            self.l_src.configure(text=self.source_error or "Drop the EDF with the right "
                                 "channel names here", style="CardError.TLabel"
                                 if self.source_error else "CardHint.TLabel")
        # targets
        rows = [self.rows[i] for i in self.order]
        if not rows:
            self.empty.configure(text="Drop EDF files, or a folder of them, here" if self.dnd
                                 else "Add the EDF files, or a folder of them")
            self.empty.place(relx=0.5, rely=0.55, anchor="center")
        else:
            self.empty.place_forget()
        counts = Counter(r.state for r in rows)
        parts = []
        if rows:
            n_go = len(self._to_copy())
            if n_go:
                parts.append(f"{n_go} to fix")
            noted = sum(bool(r.check and r.check.notes) for r in rows
                        if r.state in (core.READY, core.HELD))
            if noted:
                parts.append(f"{noted} with a note")
            if counts[core.HELD]:
                parts.append(f"{counts[core.HELD]} held back")
            if counts[core.MISMATCH] + counts["error"]:
                parts.append(f"{counts[core.MISMATCH] + counts['error']} can't be changed")
            backups = sum(r.backup for r in rows)
            if backups:
                parts.append(f"{backups} backup{'s' * (backups != 1)}")
            if not parts:
                parts.append(f"{len(rows)} file{'s' * (len(rows) != 1)}")
        self.l_summary.configure(text=" · ".join(parts))
        if counts[core.HELD] and not any(r.include for r in rows if r.state == core.HELD):
            self.l_note.configure(text="Held-back files can be included with right-click")
        else:
            self.l_note.configure(text="")
        self.b_copy.state(["!disabled"] if self._to_copy() and self._source_ok() else ["disabled"])
        has_backup = any(r.backup for r in rows)
        for b in (self.b_clear, self.b_restore):
            b.state(["!disabled"] if has_backup else ["disabled"])
        self.b_remove.state(["!disabled"] if self.tree.selection() else ["disabled"])

    def _status(self, text: str, error: bool = False) -> None:
        self.l_status.configure(text=text, foreground=ERROR if error else MUTED)

    # ======================================================================
    # settings
    # ======================================================================
    def _remember_dir(self, folder: Path) -> None:
        self.last_dir = str(folder)
        self._save_settings()

    def _save_settings(self) -> None:
        self.cfg.update(last_dir=self.last_dir, recursive=bool(self.v_recursive.get()))
        try:
            if self.root.state() == "normal":
                self.cfg["geometry"] = self.root.geometry()
        except tk.TclError:
            pass
        settings.save(self.cfg)

    def on_close(self) -> None:
        self._save_settings()
        self.root.destroy()


class _TreeTooltip:
    """Tooltip that follows the row under the mouse."""

    def __init__(self, tree: ttk.Treeview, text_for):
        self.tree, self.text_for = tree, text_for
        self.tip = Tooltip(tree, self._text, delay=600)
        self.iid = ""
        tree.bind("<Motion>", self._motion, add="+")

    def _motion(self, e):
        iid = self.tree.identify_row(e.y)
        if iid != self.iid:
            self.iid = iid
            self.tip._hide()
            if iid:
                self.tip._schedule()

    def _text(self):
        return self.text_for(self.iid) if self.iid else ""


def main(paths: list[Path] | None = None) -> None:
    _enable_hidpi()
    root = tk.Tk()
    root.title(APP_NAME)
    _set_icon(root)
    app = App(root)
    root.protocol("WM_DELETE_WINDOW", app.on_close)
    root.update_idletasks()
    root.minsize(root.winfo_reqwidth(), root.winfo_reqheight())
    geo = app.cfg.get("geometry")
    if geo:
        try:
            root.geometry(geo)
        except tk.TclError:
            pass
    if paths:      # files/folders dropped on the .exe icon
        root.after(100, lambda: app._add(paths))
    root.mainloop()


if __name__ == "__main__":
    main()
