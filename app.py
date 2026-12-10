"""Peters+Bey Prüfprotokoll-Konfigurator – Fenster.

Ablauf: 360°-Messung (.gmsax) wählen -> Lampentyp prüfen -> Serien-Nr./Prüfer eintragen -> PDF erzeugen.
"""
import os
import sys
import glob
import datetime
import subprocess
import traceback
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

import matplotlib
matplotlib.use("TkAgg")
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

import core
import editor

CI = core.CI
RED = core.RED


def open_path(p):
    if sys.platform.startswith("win"):
        os.startfile(p)  # noqa
    elif sys.platform == "darwin":
        subprocess.Popen(["open", p])
    else:
        subprocess.Popen(["xdg-open", p])


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"Peters+Bey Prüfprotokoll v{core.VERSION}")
        self.geometry("1180x720")
        self.minsize(1000, 640)
        self.configure(bg="white")
        self.data = None
        self.path = None
        self._style()
        self._load_config(initial=True)
        self._build()
        self.refresh_recent()

    # ---------------------------------------------------------- Aussehen
    def _style(self):
        s = ttk.Style(self)
        try:
            s.theme_use("clam")
        except tk.TclError:
            pass
        s.configure(".", background="white", font=("Segoe UI", 10))
        s.configure("TLabel", background="white")
        s.configure("Muted.TLabel", foreground="#5E6E6B", background="white", font=("Segoe UI", 9))
        s.configure("H.TLabel", font=("Segoe UI", 10, "bold"), background="white")
        s.configure("TFrame", background="white")
        s.configure("Card.TFrame", background="#F4F8F7")
        s.configure("Card.TLabel", background="#F4F8F7")
        s.configure("Accent.TButton", foreground="white", background=CI, font=("Segoe UI", 10, "bold"), padding=(14, 7))
        s.map("Accent.TButton", background=[("active", "#00473F"), ("disabled", "#9DBAB4")])
        s.configure("TButton", padding=(10, 5))
        s.configure("Treeview", rowheight=24, font=("Segoe UI", 9))
        s.configure("Treeview.Heading", font=("Segoe UI", 9, "bold"))

    def _load_config(self, initial=False):
        try:
            self.settings, self.types = core.load_config()
        except Exception as e:
            messagebox.showerror("Konfiguration", f"Fehler in den Einstellungsdateien:\n\n{e}")
            if initial:
                raise
            return
        if not initial:
            self.type_cb["values"] = self._type_names()
            self.tester_cb["values"] = self.settings.get("pruefer", [])
            self.refresh_recent()
            self.update_preview()

    def _type_names(self):
        return [f"{lt['name']}  [{k}]" for k, lt in self.types.items()]

    def _type_key(self):
        v = self.type_var.get()
        return v[v.rfind("[") + 1:-1] if "[" in v else None

    # ---------------------------------------------------------- Layout
    def _build(self):
        head = tk.Frame(self, bg=CI, height=46)
        head.pack(fill="x")
        tk.Label(head, text="PB  PETERS+BEY", bg=CI, fg="white", font=("Segoe UI", 13, "bold")).pack(side="left", padx=16, pady=8)
        tk.Label(head, text="Prüfprotokoll-Generator · LISUN LSG-1950", bg=CI, fg="#CFE2DE",
                 font=("Segoe UI", 10)).pack(side="right", padx=16)

        body = ttk.Frame(self, padding=14)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=0, minsize=380)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        # ---- links: Eingaben
        L = ttk.Frame(body)
        L.grid(row=0, column=0, sticky="nsew", padx=(0, 14))

        ttk.Label(L, text="1  Messung (360°, .gmsax)", style="H.TLabel").pack(anchor="w")
        fr = ttk.Frame(L); fr.pack(fill="x", pady=(4, 2))
        self.file_var = tk.StringVar()
        ttk.Entry(fr, textvariable=self.file_var, state="readonly").pack(side="left", fill="x", expand=True)
        ttk.Button(fr, text="Öffnen …", command=self.choose_file).pack(side="left", padx=(6, 0))
        ttk.Label(L, text="Neueste Messungen im Messordner (Doppelklick zum Laden):", style="Muted.TLabel").pack(anchor="w", pady=(6, 2))
        self.recent = tk.Listbox(L, height=6, activestyle="none", relief="solid", bd=1, highlightthickness=0,
                                 selectbackground="#CFE2DE", selectforeground="black", font=("Segoe UI", 9))
        self.recent.pack(fill="x")
        self.recent.bind("<Double-Button-1>", lambda e: self.load_selected_recent())
        self.info_var = tk.StringVar(value="Noch keine Messung geladen.")
        ttk.Label(L, textvariable=self.info_var, style="Muted.TLabel", wraplength=370, justify="left").pack(anchor="w", pady=(6, 12))

        ttk.Label(L, text="2  Lampentyp", style="H.TLabel").pack(anchor="w")
        self.type_var = tk.StringVar()
        self.type_cb = ttk.Combobox(L, textvariable=self.type_var, values=self._type_names(), state="readonly")
        self.type_cb.pack(fill="x", pady=(4, 12))
        self.type_cb.bind("<<ComboboxSelected>>", lambda e: self.update_preview())

        ttk.Label(L, text="3  Angaben zum Prüfling", style="H.TLabel").pack(anchor="w")
        g = ttk.Frame(L); g.pack(fill="x", pady=(4, 0))
        g.columnconfigure(1, weight=1)
        self.lum_var, self.serial_var, self.tester_var, self.remark_var = (tk.StringVar() for _ in range(4))
        rows = [("Bezeichnung", self.lum_var, None), ("Serien-Nr.", self.serial_var, None),
                ("Prüfer", self.tester_var, "combo"), ("Bemerkung", self.remark_var, None)]
        for i, (lab, var, kind) in enumerate(rows):
            ttk.Label(g, text=lab).grid(row=i, column=0, sticky="w", pady=3, padx=(0, 8))
            if kind == "combo":
                self.tester_cb = ttk.Combobox(g, textvariable=var, values=self.settings.get("pruefer", []))
                self.tester_cb.grid(row=i, column=1, sticky="ew", pady=3)
            else:
                ttk.Entry(g, textvariable=var).grid(row=i, column=1, sticky="ew", pady=3)
        ttk.Label(L, text="Bezeichnung = Text im Protokoll, z. B. „T 800 - 24V - V8“.", style="Muted.TLabel").pack(anchor="w", pady=(2, 12))

        bt = ttk.Frame(L); bt.pack(fill="x", side="bottom")
        self.go_btn = ttk.Button(bt, text="PDF-Protokoll erzeugen", style="Accent.TButton", command=self.create, state="disabled")
        self.go_btn.pack(fill="x")
        b2 = ttk.Frame(bt); b2.pack(fill="x", pady=(8, 0))
        ttk.Button(b2, text="Lampentypen & Einstellungen …", command=self.open_editor).pack(side="left")
        ttk.Button(b2, text="Ablage öffnen", command=self.open_output).pack(side="right")

        # ---- rechts: Vorschau
        R = ttk.Frame(body)
        R.grid(row=0, column=1, sticky="nsew")
        R.rowconfigure(1, weight=1)
        R.columnconfigure(0, weight=1)
        self.result = tk.Label(R, text="–", bg="#E9EEED", fg="#5E6E6B", font=("Segoe UI", 16, "bold"), anchor="w", padx=14, pady=8)
        self.result.grid(row=0, column=0, sticky="ew")

        self.fig = Figure(figsize=(6.4, 3.0), dpi=100)
        self.ax = self.fig.add_subplot(111)
        self.canvas = FigureCanvasTkAgg(self.fig, master=R)
        self.canvas.get_tk_widget().grid(row=1, column=0, sticky="nsew", pady=(10, 6))

        cols = ("plane", "imin", "edge", "ratio", "cut", "res")
        self.tree = ttk.Treeview(R, columns=cols, show="headings", height=5)
        for c, t, w in zip(cols, ("Ebene", "I min (bei H)", "Randzone", "Max/Min", "Cut-off L / R", "Ergebnis"),
                           (50, 135, 100, 70, 125, 65)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, minwidth=40, anchor="center", stretch=True)
        self.tree.tag_configure("fail", foreground=RED)
        self.tree.tag_configure("ok", foreground=CI)
        self.tree.grid(row=2, column=0, sticky="ew")
        self.crit_var = tk.StringVar()
        self.crit_lbl = ttk.Label(R, textvariable=self.crit_var, style="Muted.TLabel", wraplength=500, justify="left")
        self.crit_lbl.grid(row=3, column=0, sticky="w", pady=(6, 0))
        R.bind("<Configure>", lambda e: self.crit_lbl.configure(wraplength=max(300, e.width - 10)))
        self.draw_empty()

    # ---------------------------------------------------------- Messungen
    def refresh_recent(self):
        self.recent.delete(0, "end")
        self.recent_files = []
        folder = self.settings.get("messordner", "")
        if folder and os.path.isdir(folder):
            files = sorted(glob.glob(os.path.join(folder, "**", "*.gmsax"), recursive=True), key=os.path.getmtime, reverse=True)[:15]
            for f in files:
                t = datetime.datetime.fromtimestamp(os.path.getmtime(f)).strftime("%d.%m.%Y %H:%M")
                self.recent.insert("end", f"{t}   {os.path.basename(f)}")
                self.recent_files.append(f)
        if not self.recent_files:
            self.recent.insert("end", "(keine Messungen gefunden – Messordner in den Einstellungen prüfen)")

    def load_selected_recent(self):
        sel = self.recent.curselection()
        if sel and sel[0] < len(self.recent_files):
            self.load(self.recent_files[sel[0]])

    def choose_file(self):
        f = filedialog.askopenfilename(title="LISUN-Messung öffnen", initialdir=self.settings.get("messordner") or None,
                                       filetypes=[("LISUN Messung", "*.gmsax"), ("Alle Dateien", "*.*")])
        if f:
            self.load(f)

    def load(self, path):
        if os.path.exists(path + "-wal") and os.path.getsize(path + "-wal") > 0:
            if not messagebox.askyesno("Messung evtl. noch geöffnet",
                                       "Neben der Datei liegt eine nicht leere -wal-Datei. Die Messung ist vermutlich noch in "
                                       "LISUN geöffnet, dann fehlen evtl. Werte.\n\nLISUN schließen und erneut laden wird empfohlen.\n\nTrotzdem laden?"):
                return
        try:
            d = core.read_gmsax(path)
        except Exception as e:
            messagebox.showerror("Messung laden", f"Die Datei konnte nicht gelesen werden:\n\n{e}")
            return
        self.data, self.path = d, path
        self.file_var.set(path)
        planes = ", ".join("0°" if p["v"] == 0 else f"{p['v']:+.1f}°" for p in d["planes"])
        sup = f"{d['U']:.2f} V · {d['I_A']:.3f} A · {d['P']:.2f} W" if d["U"] else "keine Elektrikdaten"
        self.info_var.set(f"Gemessen: {d['test_time']}\nVersorgung: {sup}\nEbenen V: {planes}   ·   Abstand {d['distance'] or '?'} m\n"
                          f"LISUN-Vorlage: {d['template']}")
        if d["luminaire"] and not self.lum_var.get():
            self.lum_var.set(d["luminaire"])
        if d["serial"]:
            self.serial_var.set(d["serial"])
        if d["operator"]:
            self.tester_var.set(d["operator"])
        key = core.suggest_type(self.types, d["luminaire"], os.path.basename(path))
        if key:
            self.type_var.set(f"{self.types[key]['name']}  [{key}]")
        self.update_preview()

    # ---------------------------------------------------------- Vorschau
    def draw_empty(self):
        self.ax.clear()
        self.ax.text(0.5, 0.5, "Messung laden, um die Lichtverteilung zu sehen", ha="center", va="center", color="#8A9A97",
                     transform=self.ax.transAxes)
        self.ax.set_axis_off()
        self.canvas.draw_idle()

    def update_preview(self):
        for i in self.tree.get_children():
            self.tree.delete(i)
        if not self.data:
            return
        key = self._type_key()
        lt = self.types.get(key) if key else None
        self.ax.clear(); self.ax.set_axis_on()
        core.plot_planes(self.ax, self.data, lt)
        self.ax.legend(loc="upper right", fontsize=7, frameon=False, ncol=2)
        self.fig.tight_layout(); self.canvas.draw_idle()
        if not lt:
            self.result.configure(text="Lampentyp wählen", bg="#E9EEED", fg="#5E6E6B")
            self.go_btn.configure(state="disabled")
            self.crit_var.set("")
            return
        rows, ok = core.evaluate(self.data, lt, self.settings)
        for r in rows:
            cut = "—"
            if r["cut"]:
                f = lambda a: f"{a:.1f}°" if a is not None else ">30°"
                cut = f"{f(r['cut']['lo'])} {'✓' if r['cut']['ok_lo'] else '✗'} / {f(r['cut']['hi'])} {'✓' if r['cut']['ok_hi'] else '✗'}"
            self.tree.insert("", "end", tags=("ok" if r["ok"] else "fail",), values=(
                "0°" if r["v"] == 0 else f"{r['v']:+.1f}°",
                f"{r['imin']:.2f} cd ({r['h_imin']:+.1f}°) {'✓' if r['ok_min'] else '✗'}",
                f"{r['edge']:.2f} cd {'✓' if r['ok_edge'] else '✗'}" if r["edge"] is not None else "—",
                f"{r['ratio']:.2f} {'✓' if r['ok_ratio'] else '✗'}" if lt.get("max_min") else f"{r['ratio']:.2f}",
                cut, "Pass" if r["ok"] else "Fail"))
        self.result.configure(text=("  BESTANDEN" if ok else "  NICHT BESTANDEN") + f"   ·   {lt['name']}",
                              bg=CI if ok else RED, fg="white")
        lo, hi = lt["sektor"]
        crit = f"Sektor {lo:+.1f}° … {hi:+.1f}° · I min ≥ {float(lt['i_min']):.2f} cd"
        if lt.get("max_min"):
            crit += f" · Max/Min ≤ {float(lt['max_min']):.2f}"
        if lt.get("cutoff") and (hi - lo) < 360:
            co = lt["cutoff"]
            crit += f" · Cut-off: unter {float(co['schwelle_prozent']):.1f} % von I min innerhalb {co.get('max_grad_ausserhalb')}° außerhalb"
        self.crit_var.set("Kriterien: " + crit)
        self.go_btn.configure(state="normal")

    # ---------------------------------------------------------- PDF
    def create(self):
        key = self._type_key()
        if not (self.data and key):
            return
        if not self.serial_var.get().strip():
            if not messagebox.askyesno("Serien-Nr. fehlt", "Es ist keine Serien-Nr. eingetragen. Trotzdem erzeugen?"):
                return
        extra = dict(luminaire=self.lum_var.get().strip(), serial=self.serial_var.get().strip(),
                     tester=self.tester_var.get().strip(), remark=self.remark_var.get().strip())
        try:
            self.configure(cursor="watch"); self.update()
            pdf, ok = core.create_report(self.path, key, extra, self.settings, self.types)
        except Exception as e:
            messagebox.showerror("Fehler", f"Das Protokoll konnte nicht erzeugt werden:\n\n{e}\n\n{traceback.format_exc()[-600:]}")
            return
        finally:
            self.configure(cursor="")
        if self.settings.get("pdf_oeffnen", True):
            try:
                open_path(pdf)
            except Exception:
                pass
        messagebox.showinfo("Protokoll erstellt", f"{'BESTANDEN' if ok else 'NICHT BESTANDEN'}\n\nGespeichert unter:\n{pdf}")

    def open_editor(self):
        keep = self._type_key()
        def saved():
            self._load_config()
            if keep in self.types:
                self.type_var.set(f"{self.types[keep]['name']}  [{keep}]")
            self.update_preview()
        ed = editor.ConfigEditor(self, on_saved=saved)
        ed.grab_set()

    def open_output(self):
        out = self.settings.get("ausgabe_ordner")
        if out:
            os.makedirs(out, exist_ok=True)
            open_path(out)


if __name__ == "__main__":
    App().mainloop()
