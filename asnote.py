#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
asnote - Editor teks multi-tab dengan autosave lokal
Dibuat dengan Python + tkinter (tanpa dependensi tambahan).

Fitur:
    - Banyak tab dalam satu jendela (Ctrl+T tab baru, Ctrl+W tutup tab)
    - Tombol "+" untuk menambah tab
    - Autosave otomatis ke penyimpanan lokal: isi semua tab tersimpan
      terus-menerus, sehingga saat aplikasi dibuka lagi semua tab kembali
      seperti terakhir ditinggalkan (walau belum di-Save ke file)
    - Buka / Simpan / Simpan Sebagai berkas .txt
    - Undo/Redo, potong/salin/tempel, pilih semua
    - Cari & Ganti
    - Sisipkan tanggal/waktu (F5)
    - Word wrap, ganti font, zoom
    - Status bar baris & kolom

Data tersimpan di:
    Windows : %APPDATA%\\asnote_data
    Lainnya : ~/.asnote_data
"""

import os
import json
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, font as tkfont

APP_NAME = "asnote"
AUTOSAVE_MS = 1500  # selang autosave (milidetik)


def get_data_dir():
    if os.name == "nt":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    else:
        base = os.path.expanduser("~")
    d = os.path.join(base, "asnote_data")
    os.makedirs(os.path.join(d, "content"), exist_ok=True)
    return d


class EditorTab:
    """Mewakili satu tab editor."""
    def __init__(self, tab_id):
        self.id = tab_id
        self.frame = None
        self.text = None
        self.file_path = None
        self.title = "Tanpa Judul"
        self.modified = False         # berubah dibanding berkas tersimpan
        self.autosave_dirty = True    # perlu ditulis ke autosave


class AsNote:
    def __init__(self, root):
        self.root = root
        self.data_dir = get_data_dir()
        self.content_dir = os.path.join(self.data_dir, "content")
        self.index_path = os.path.join(self.data_dir, "session.json")

        self._next_id = 1
        self.tab_by_widget = {}   # nama widget frame -> EditorTab

        # Font global (dipakai semua tab)
        self.current_family = "Consolas"
        self.current_size = 12
        self.text_font = tkfont.Font(family=self.current_family, size=self.current_size)
        self.word_wrap = tk.BooleanVar(value=True)

        # ----- Toolbar atas (tombol + tab baru) -----
        toolbar = tk.Frame(root)
        toolbar.pack(fill="x")
        tk.Button(toolbar, text="  +  Tab Baru  ", relief="flat",
                  command=self.new_tab).pack(side="left", padx=4, pady=3)

        # ----- Notebook (tab container) -----
        self.notebook = ttk.Notebook(root)
        self.notebook.pack(fill="both", expand=True)
        self.notebook.bind("<<NotebookTabChanged>>", lambda e: self._on_tab_changed())
        self.notebook.bind("<Button-2>", self._tab_middle_click)   # klik tengah = tutup
        self.notebook.bind("<Button-3>", self._tab_right_click)    # klik kanan = menu

        # menu konteks tab
        self.tab_menu = tk.Menu(root, tearoff=0)
        self.tab_menu.add_command(label="Tutup Tab", command=self._close_menu_target)
        self._menu_target_idx = None

        # ----- Status bar -----
        self.status = tk.Label(root, text="Baris 1, Kolom 1", anchor="e", padx=8)
        self.status.pack(side="bottom", fill="x")

        self._build_menu()
        self._bind_shortcuts()

        # Pulihkan sesi sebelumnya, atau mulai dengan satu tab kosong
        if not self.restore_session():
            self.new_tab()

        self.root.protocol("WM_DELETE_WINDOW", self.on_exit)
        self._schedule_autosave()

    # =============================================================== HELPERS
    def new_id(self):
        i = self._next_id
        self._next_id += 1
        return i

    def current_tab(self):
        sel = self.notebook.select()
        return self.tab_by_widget.get(sel) if sel else None

    # ================================================================== MENU
    def _build_menu(self):
        menubar = tk.Menu(self.root)

        m_file = tk.Menu(menubar, tearoff=0)
        m_file.add_command(label="Tab Baru", accelerator="Ctrl+T", command=self.new_tab)
        m_file.add_command(label="Buka...", accelerator="Ctrl+O", command=self.open_file)
        m_file.add_command(label="Simpan", accelerator="Ctrl+S", command=self.save_file)
        m_file.add_command(label="Simpan Sebagai...", accelerator="Ctrl+Shift+S",
                           command=self.save_file_as)
        m_file.add_separator()
        m_file.add_command(label="Tutup Tab", accelerator="Ctrl+W", command=self.close_tab)
        m_file.add_command(label="Keluar", accelerator="Ctrl+Q", command=self.on_exit)
        menubar.add_cascade(label="Berkas", menu=m_file)

        m_edit = tk.Menu(menubar, tearoff=0)
        m_edit.add_command(label="Urungkan", accelerator="Ctrl+Z", command=self.undo)
        m_edit.add_command(label="Ulangi", accelerator="Ctrl+Y", command=self.redo)
        m_edit.add_separator()
        m_edit.add_command(label="Potong", accelerator="Ctrl+X",
                           command=lambda: self._edit_event("<<Cut>>"))
        m_edit.add_command(label="Salin", accelerator="Ctrl+C",
                           command=lambda: self._edit_event("<<Copy>>"))
        m_edit.add_command(label="Tempel", accelerator="Ctrl+V",
                           command=lambda: self._edit_event("<<Paste>>"))
        m_edit.add_separator()
        m_edit.add_command(label="Cari & Ganti...", accelerator="Ctrl+F",
                           command=self.open_find_replace)
        m_edit.add_command(label="Sisipkan Tanggal/Waktu", accelerator="F5",
                           command=self.insert_datetime)
        m_edit.add_separator()
        m_edit.add_command(label="Pilih Semua", accelerator="Ctrl+A", command=self.select_all)
        menubar.add_cascade(label="Edit", menu=m_edit)

        m_format = tk.Menu(menubar, tearoff=0)
        m_format.add_checkbutton(label="Word Wrap", variable=self.word_wrap,
                                 command=self.toggle_wrap)
        m_format.add_command(label="Font...", command=self.choose_font)
        menubar.add_cascade(label="Format", menu=m_format)

        m_view = tk.Menu(menubar, tearoff=0)
        m_view.add_command(label="Perbesar", accelerator="Ctrl++", command=self.zoom_in)
        m_view.add_command(label="Perkecil", accelerator="Ctrl+-", command=self.zoom_out)
        m_view.add_command(label="Reset Zoom", accelerator="Ctrl+0", command=self.zoom_reset)
        menubar.add_cascade(label="Tampilan", menu=m_view)

        m_help = tk.Menu(menubar, tearoff=0)
        m_help.add_command(label="Tentang", command=self.show_about)
        menubar.add_cascade(label="Bantuan", menu=m_help)

        self.root.config(menu=menubar)

    def _bind_shortcuts(self):
        b = self.root.bind_all
        b("<Control-t>", lambda e: self.new_tab())
        b("<Control-w>", lambda e: self.close_tab())
        b("<Control-o>", lambda e: self.open_file())
        b("<Control-s>", lambda e: self.save_file())
        b("<Control-S>", lambda e: self.save_file_as())
        b("<Control-q>", lambda e: self.on_exit())
        b("<Control-f>", lambda e: self.open_find_replace())
        b("<Control-a>", lambda e: self.select_all())
        b("<Control-y>", lambda e: self.redo())
        b("<F5>", lambda e: self.insert_datetime())
        b("<Control-plus>", lambda e: self.zoom_in())
        b("<Control-equal>", lambda e: self.zoom_in())
        b("<Control-minus>", lambda e: self.zoom_out())
        b("<Control-0>", lambda e: self.zoom_reset())

    # ================================================================ TABS
    def add_tab(self, content="", file_path=None, title=None, tab_id=None,
                modified=False, autosave_dirty=True, select=True):
        tab = EditorTab(tab_id if tab_id is not None else self.new_id())
        tab.file_path = file_path
        tab.title = title or "Tanpa Judul"
        tab.modified = modified
        tab.autosave_dirty = autosave_dirty

        frame = tk.Frame(self.notebook)
        scroll = ttk.Scrollbar(frame, orient="vertical")
        scroll.pack(side="right", fill="y")
        text = tk.Text(frame, wrap="word" if self.word_wrap.get() else "none",
                       undo=True, maxundo=-1, font=self.text_font,
                       yscrollcommand=scroll.set, relief="flat", padx=6, pady=4)
        text.pack(fill="both", expand=True)
        scroll.config(command=text.yview)

        if content:
            text.insert("1.0", content)
        text.edit_modified(False)

        tab.frame = frame
        tab.text = text
        self.tab_by_widget[str(frame)] = tab

        # event per-tab
        text.bind("<<Modified>>", lambda e, t=tab: self._on_text_modified(t))
        text.bind("<KeyRelease>", lambda e: self._update_status())
        text.bind("<ButtonRelease>", lambda e: self._update_status())

        self.notebook.add(frame)
        self._refresh_tab_label(tab)
        if select:
            self.notebook.select(frame)
            text.focus_set()
        return tab

    def new_tab(self):
        self.add_tab()
        self._update_status()

    def close_tab(self, tab=None):
        tab = tab or self.current_tab()
        if not tab:
            return
        if tab.modified:
            res = messagebox.askyesnocancel(
                APP_NAME, f"Simpan perubahan pada \"{self._display_name(tab)}\"?")
            if res is None:
                return
            if res and not self.save_file(tab):
                return
        # hapus berkas autosave tab ini
        try:
            cpath = os.path.join(self.content_dir, f"{tab.id}.txt")
            if os.path.exists(cpath):
                os.remove(cpath)
        except Exception:
            pass
        self.tab_by_widget.pop(str(tab.frame), None)
        self.notebook.forget(tab.frame)
        if not self.notebook.tabs():        # jangan biarkan kosong
            self.new_tab()

    def _display_name(self, tab):
        if tab.file_path:
            return os.path.basename(tab.file_path)
        return tab.title or "Tanpa Judul"

    def _refresh_tab_label(self, tab):
        label = self._display_name(tab)
        if tab.modified:
            label = "• " + label
        try:
            self.notebook.tab(tab.frame, text=f" {label} ")
        except tk.TclError:
            pass

    def _on_tab_changed(self):
        self._update_title()
        self._update_status()

    def _on_text_modified(self, tab):
        if tab.text.edit_modified():
            tab.modified = True
            tab.autosave_dirty = True
            self._refresh_tab_label(tab)
            self._update_title()
            tab.text.edit_modified(False)

    def _tab_middle_click(self, event):
        try:
            idx = self.notebook.index(f"@{event.x},{event.y}")
        except tk.TclError:
            return
        w = self.notebook.tabs()[idx]
        self.close_tab(self.tab_by_widget.get(w))

    def _tab_right_click(self, event):
        try:
            self._menu_target_idx = self.notebook.index(f"@{event.x},{event.y}")
        except tk.TclError:
            return
        self.tab_menu.tk_popup(event.x_root, event.y_root)

    def _close_menu_target(self):
        if self._menu_target_idx is None:
            return
        w = self.notebook.tabs()[self._menu_target_idx]
        self.close_tab(self.tab_by_widget.get(w))

    # ============================================================== TITLE/STATUS
    def _update_title(self):
        tab = self.current_tab()
        if tab:
            mark = "• " if tab.modified else ""
            self.root.title(f"{mark}{self._display_name(tab)} - {APP_NAME}")
        else:
            self.root.title(APP_NAME)

    def _update_status(self):
        tab = self.current_tab()
        if not tab:
            return
        pos = tab.text.index("insert")
        line, col = pos.split(".")
        self.status.config(text=f"Baris {line}, Kolom {int(col) + 1}")

    def _edit_event(self, ev):
        tab = self.current_tab()
        if tab:
            tab.text.event_generate(ev)

    # ============================================================== FILE OPS
    def open_file(self):
        path = filedialog.askopenfilename(
            defaultextension=".txt",
            filetypes=[("Berkas Teks", "*.txt"), ("Semua Berkas", "*.*")])
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                content = f.read()
        except UnicodeDecodeError:
            with open(path, "r", encoding="latin-1") as f:
                content = f.read()
        except Exception as e:
            messagebox.showerror(APP_NAME, f"Gagal membuka berkas:\n{e}")
            return
        tab = self.add_tab(content=content, file_path=path)
        tab.modified = False
        tab.text.edit_modified(False)
        self._refresh_tab_label(tab)
        self._update_title()

    def save_file(self, tab=None):
        tab = tab or self.current_tab()
        if not tab:
            return False
        if tab.file_path is None:
            return self.save_file_as(tab)
        return self._write_to(tab, tab.file_path)

    def save_file_as(self, tab=None):
        tab = tab or self.current_tab()
        if not tab:
            return False
        path = filedialog.asksaveasfilename(
            defaultextension=".txt",
            filetypes=[("Berkas Teks", "*.txt"), ("Semua Berkas", "*.*")])
        if not path:
            return False
        if self._write_to(tab, path):
            tab.file_path = path
            self._refresh_tab_label(tab)
            self._update_title()
            return True
        return False

    def _write_to(self, tab, path):
        try:
            content = tab.text.get("1.0", "end-1c")
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)
            tab.modified = False
            tab.autosave_dirty = True
            self._refresh_tab_label(tab)
            self._update_title()
            return True
        except Exception as e:
            messagebox.showerror(APP_NAME, f"Gagal menyimpan berkas:\n{e}")
            return False

    # ============================================================== EDIT OPS
    def undo(self):
        tab = self.current_tab()
        if tab:
            try:
                tab.text.edit_undo()
            except tk.TclError:
                pass

    def redo(self):
        tab = self.current_tab()
        if tab:
            try:
                tab.text.edit_redo()
            except tk.TclError:
                pass

    def select_all(self):
        tab = self.current_tab()
        if tab:
            tab.text.tag_add("sel", "1.0", "end-1c")
        return "break"

    def insert_datetime(self):
        from datetime import datetime
        tab = self.current_tab()
        if tab:
            tab.text.insert("insert", datetime.now().strftime("%H:%M %d/%m/%Y"))

    # ============================================================== FORMAT
    def toggle_wrap(self):
        mode = "word" if self.word_wrap.get() else "none"
        for tab in self.tab_by_widget.values():
            tab.text.config(wrap=mode)

    def choose_font(self):
        FontDialog(self.root, self)

    def apply_font(self, family, size):
        self.current_family = family
        self.current_size = size
        self.text_font.config(family=family, size=size)

    def zoom_in(self):
        self.current_size = min(self.current_size + 1, 72)
        self.text_font.config(size=self.current_size)

    def zoom_out(self):
        self.current_size = max(self.current_size - 1, 6)
        self.text_font.config(size=self.current_size)

    def zoom_reset(self):
        self.current_size = 12
        self.text_font.config(size=self.current_size)

    def open_find_replace(self):
        FindReplaceDialog(self.root, self)

    def show_about(self):
        messagebox.showinfo(
            f"Tentang {APP_NAME}",
            f"{APP_NAME} - editor teks multi-tab\n"
            "Dibuat dengan Python + tkinter\n\n"
            "Ctrl+T Tab Baru   Ctrl+W Tutup Tab\n"
            "Ctrl+O Buka   Ctrl+S Simpan   Ctrl+F Cari\n\n"
            "Semua tab tersimpan otomatis ke penyimpanan lokal.")

    # ============================================================== AUTOSAVE
    def _schedule_autosave(self):
        self.autosave_session()
        self.root.after(AUTOSAVE_MS, self._schedule_autosave)

    def autosave_session(self):
        try:
            order = self.notebook.tabs()
            meta_list = []
            for w in order:
                tab = self.tab_by_widget.get(w)
                if not tab:
                    continue
                cpath = os.path.join(self.content_dir, f"{tab.id}.txt")
                if tab.autosave_dirty:
                    content = tab.text.get("1.0", "end-1c")
                    with open(cpath, "w", encoding="utf-8") as f:
                        f.write(content)
                    tab.autosave_dirty = False
                meta_list.append({
                    "id": tab.id,
                    "file_path": tab.file_path,
                    "title": tab.title,
                    "modified": tab.modified,
                })
            active = 0
            if order:
                active = self.notebook.index(self.notebook.select())
            with open(self.index_path, "w", encoding="utf-8") as f:
                json.dump({"tabs": meta_list, "active": active},
                          f, ensure_ascii=False, indent=2)
        except Exception:
            pass  # autosave tidak boleh mengganggu pemakaian

    def restore_session(self):
        try:
            with open(self.index_path, "r", encoding="utf-8") as f:
                index = json.load(f)
            tabs = index.get("tabs", [])
            if not tabs:
                return False
            for meta in tabs:
                cpath = os.path.join(self.content_dir, f"{meta['id']}.txt")
                content = ""
                if os.path.exists(cpath):
                    with open(cpath, "r", encoding="utf-8") as f:
                        content = f.read()
                self.add_tab(content=content,
                             file_path=meta.get("file_path"),
                             title=meta.get("title", "Tanpa Judul"),
                             tab_id=meta.get("id"),
                             modified=meta.get("modified", False),
                             autosave_dirty=False, select=False)
            self._next_id = max([m["id"] for m in tabs]) + 1
            try:
                self.notebook.select(index.get("active", 0))
            except tk.TclError:
                self.notebook.select(0)
            return True
        except Exception:
            return False

    def on_exit(self):
        # tab yang sudah ditautkan ke berkas & ada perubahan -> tanyakan
        for w in list(self.notebook.tabs()):
            tab = self.tab_by_widget.get(w)
            if tab and tab.modified and tab.file_path:
                self.notebook.select(tab.frame)
                res = messagebox.askyesnocancel(
                    APP_NAME, f"Simpan perubahan pada \"{self._display_name(tab)}\"?")
                if res is None:
                    return
                if res and not self.save_file(tab):
                    return
        # autosave terakhir agar sesi pulih saat dibuka lagi
        for tab in self.tab_by_widget.values():
            tab.autosave_dirty = True
        self.autosave_session()
        self.root.destroy()


# ===================================================================== DIALOGS
class FindReplaceDialog(tk.Toplevel):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.title("Cari & Ganti")
        self.resizable(False, False)
        self.transient(parent)
        self.last_index = "1.0"

        tk.Label(self, text="Cari:").grid(row=0, column=0, padx=6, pady=6, sticky="e")
        self.find_entry = tk.Entry(self, width=30)
        self.find_entry.grid(row=0, column=1, padx=6, pady=6)
        self.find_entry.focus_set()

        tk.Label(self, text="Ganti:").grid(row=1, column=0, padx=6, pady=6, sticky="e")
        self.replace_entry = tk.Entry(self, width=30)
        self.replace_entry.grid(row=1, column=1, padx=6, pady=6)

        self.case_var = tk.BooleanVar(value=False)
        tk.Checkbutton(self, text="Cocokkan huruf besar/kecil",
                       variable=self.case_var).grid(row=2, column=1, sticky="w", padx=6)

        btns = tk.Frame(self)
        btns.grid(row=0, column=2, rowspan=3, padx=6, pady=6)
        tk.Button(btns, text="Cari Berikutnya", width=14,
                  command=self.find_next).pack(pady=2)
        tk.Button(btns, text="Ganti", width=14, command=self.replace_one).pack(pady=2)
        tk.Button(btns, text="Ganti Semua", width=14,
                  command=self.replace_all).pack(pady=2)

        self.protocol("WM_DELETE_WINDOW", self.close)

    def _text(self):
        tab = self.app.current_tab()
        return tab.text if tab else None

    def find_next(self):
        text = self._text()
        if not text:
            return
        text.tag_remove("found", "1.0", "end")
        text.tag_config("found", background="yellow", foreground="black")
        query = self.find_entry.get()
        if not query:
            return
        idx = text.search(query, self.last_index, nocase=not self.case_var.get(),
                          stopindex="end")
        if not idx:
            idx = text.search(query, "1.0", nocase=not self.case_var.get(),
                              stopindex="end")
            if not idx:
                messagebox.showinfo("Cari", f"'{query}' tidak ditemukan.", parent=self)
                return
        end = f"{idx}+{len(query)}c"
        text.tag_add("found", idx, end)
        text.mark_set("insert", end)
        text.see(idx)
        self.last_index = end

    def replace_one(self):
        text = self._text()
        if text and text.tag_ranges("found"):
            start = text.index("found.first")
            end = text.index("found.last")
            text.delete(start, end)
            text.insert(start, self.replace_entry.get())
            self.last_index = f"{start}+{len(self.replace_entry.get())}c"
        self.find_next()

    def replace_all(self):
        text = self._text()
        if not text:
            return
        query = self.find_entry.get()
        repl = self.replace_entry.get()
        if not query:
            return
        content = text.get("1.0", "end-1c")
        if self.case_var.get():
            count = content.count(query)
            new_content = content.replace(query, repl)
        else:
            import re
            pat = re.compile(re.escape(query), re.IGNORECASE)
            count = len(pat.findall(content))
            new_content = pat.sub(lambda m: repl, content)
        if count:
            text.delete("1.0", "end")
            text.insert("1.0", new_content)
        messagebox.showinfo("Ganti Semua", f"{count} kemunculan diganti.", parent=self)

    def close(self):
        text = self._text()
        if text:
            text.tag_remove("found", "1.0", "end")
        self.destroy()


class FontDialog(tk.Toplevel):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.title("Font")
        self.resizable(False, False)
        self.transient(parent)

        families = sorted(set(tkfont.families()))
        tk.Label(self, text="Font:").grid(row=0, column=0, padx=6, pady=4, sticky="w")
        tk.Label(self, text="Ukuran:").grid(row=0, column=1, padx=6, pady=4, sticky="w")

        self.family_var = tk.StringVar(value=app.current_family)
        ttk.Combobox(self, values=families, textvariable=self.family_var,
                     width=28).grid(row=1, column=0, padx=6, pady=4)
        self.size_var = tk.IntVar(value=app.current_size)
        sizes = [8, 9, 10, 11, 12, 14, 16, 18, 20, 24, 28, 32, 36, 48, 72]
        ttk.Combobox(self, values=sizes, textvariable=self.size_var,
                     width=6).grid(row=1, column=1, padx=6, pady=4)

        self.preview = tk.Label(self, text="Contoh teks AaBbCc 123",
                                width=36, height=2, relief="groove")
        self.preview.grid(row=2, column=0, columnspan=2, padx=6, pady=8)
        self._update_preview()
        for var in (self.family_var, self.size_var):
            var.trace_add("write", lambda *a: self._update_preview())

        tk.Button(self, text="Terapkan", width=12, command=self.apply).grid(
            row=3, column=0, columnspan=2, pady=6)

    def _update_preview(self):
        try:
            self.preview.config(font=(self.family_var.get(), self.size_var.get()))
        except (tk.TclError, ValueError):
            pass

    def apply(self):
        self.app.apply_font(self.family_var.get(), self.size_var.get())
        self.destroy()


def main():
    root = tk.Tk()
    root.geometry("950x640")
    AsNote(root)
    root.mainloop()


if __name__ == "__main__":
    main()
