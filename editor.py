"""Peters+Bey Prüfprotokoll – Fenster zum Bearbeiten von Lampentypen und Einstellungen.

Schreibt lampentypen.yaml und einstellungen.yaml; niemand muss die Dateien von Hand anfassen.
"""
import os
import re
import shutil
import datetime
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

import yaml
import numpy as np
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

import core

CI = core.CI
RED = core.RED

# COLREG 1972 Annex I §8: Mindestlichtstärke je Tragweite
COLREG = {1: 0.9, 2: 4.3, 3: 12.0, 4: 27.0, 5: 52.0, 6: 94.0}

# Lichtarten mit Sektor und Randzonen-Regel
PRESETS = {
    "Topplicht (225°)": dict(sektor=[-112.5, 112.5], randzone=[True, True], cutoff=True, en="Masthead light"),
    "Seitenlicht Backbord, rot (112,5°)": dict(sektor=[-112.5, 0.0], randzone=[True, False], cutoff=True, en="Sidelight port (red)"),
    "Seitenlicht Steuerbord, grün (112,5°)": dict(sektor=[0.0, 112.5], randzone=[False, True], cutoff=True, en="Sidelight starboard (green)"),
    "Hecklicht (135°)": dict(sektor=[-67.5, 67.5], randzone=[True, True], cutoff=True, en="Sternlight"),
    "Schlepplicht (135°)": dict(sektor=[-67.5, 67.5], randzone=[True, True], cutoff=True, en="Towing light"),
    "Rundumlicht (360°)": dict(sektor=[-180.0, 180.0], randzone=[False, False], cutoff=False, en="All-round light"),
    "Benutzerdefiniert": None,
}

HEADER_TYPES = """# ============================================================================
#  Peters+Bey – Lampentypen und Prüfkriterien
#  Diese Datei wird vom Programm geschrieben ("Lampentypen & Einstellungen").
#  Bitte bevorzugt dort bearbeiten. Feldbedeutung siehe LIESMICH.txt.
# ============================================================================

"""
HEADER_SETTINGS = """# ============================================================================
#  Peters+Bey Prüfprotokoll – allgemeine Einstellungen
#  Diese Datei wird vom Programm geschrieben ("Lampentypen & Einstellungen").
# ============================================================================

"""


def guess_preset(lt):
    s = [float(x) for x in lt.get("sektor", [0, 0])]
    for name, p in PRESETS.items():
        if p and [float(x) for x in p["sektor"]] == s:
            return name
    return "Benutzerdefiniert"


def num(s, what):
    try:
        return float(str(s).replace(",", "."))
    except ValueError:
        raise ValueError(f"„{what}“ ist keine gültige Zahl: {s!r}")


def backup(path):
    if os.path.exists(path):
        bdir = os.path.join(os.path.dirname(path), "Sicherungen")
        os.makedirs(bdir, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        shutil.copy2(path, os.path.join(bdir, f"{os.path.splitext(os.path.basename(path))[0]}_{stamp}.yaml"))


def write_yaml(path, header, data):
    backup(path)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(header)
        yaml.safe_dump(data, f, sort_keys=False, allow_unicode=True, default_flow_style=None, width=120)
    os.replace(tmp, path)


class ConfigEditor(tk.Toplevel):
    def __init__(self, master, on_saved=None):
        super().__init__(master)
        self.title("Lampentypen & Einstellungen")
        self.geometry("1180x720")
        self.minsize(1100, 680)
        self.configure(bg="white")
        self.on_saved = on_saved
        self.settings, self.types = core.load_config()
        self.types = {k: dict(v) for k, v in self.types.items()}
        self.cur = None
        self.dirty = False

        head = tk.Frame(self, bg=CI)
        head.pack(fill="x")
        tk.Label(head, text="Lampentypen & Einstellungen", bg=CI, fg="white", font=("Segoe UI", 12, "bold")).pack(side="left", padx=14, pady=8)

        bar = ttk.Frame(self, padding=(10, 0, 10, 10))
        bar.pack(fill="x", side="bottom")
        self.status = tk.StringVar()
        ttk.Label(bar, textvariable=self.status, style="Muted.TLabel").pack(side="left")
        ttk.Button(bar, text="Schließen", command=self.close).pack(side="right")
        ttk.Button(bar, text="Alles speichern", style="Accent.TButton", command=self.save_all).pack(side="right", padx=8)
        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=10, pady=10)
        self.tab_types = ttk.Frame(nb, padding=10)
        self.tab_set = ttk.Frame(nb, padding=10)
        nb.add(self.tab_types, text="  Lampentypen  ")
        nb.add(self.tab_set, text="  Allgemeine Einstellungen  ")
        self._build_types()
        self._build_settings()

        self.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh_list(select=next(iter(self.types), None))
        self.transient(master)

    # ================================================================ Lampentypen
    def _build_types(self):
        T = self.tab_types
        T.columnconfigure(1, weight=1)
        T.rowconfigure(0, weight=1)

        left = ttk.Frame(T)
        left.grid(row=0, column=0, sticky="ns", padx=(0, 14))
        ttk.Label(left, text="Lampentypen", style="H.TLabel").pack(anchor="w")
        self.lst = tk.Listbox(left, width=30, height=20, activestyle="none", selectmode="browse", relief="solid", bd=1, highlightthickness=0,
                              selectbackground="#CFE2DE", selectforeground="black", font=("Segoe UI", 10), exportselection=False)
        self.lst.pack(fill="y", expand=True, pady=(4, 6))
        self.lst.bind("<<ListboxSelect>>", lambda e: self.on_select())
        b = ttk.Frame(left); b.pack(fill="x")
        ttk.Button(b, text="+ Neu", command=self.new_type).pack(side="left")
        ttk.Button(b, text="Kopieren", command=self.copy_type).pack(side="left", padx=4)
        ttk.Button(b, text="Löschen", command=self.delete_type).pack(side="left")

        form = ttk.Frame(T)
        form.grid(row=0, column=1, sticky="nsew")
        form.columnconfigure(1, weight=1)
        self.v = {k: tk.StringVar() for k in ("name", "erkennen", "art", "von", "bis", "tragweite", "i_min", "max_min",
                                                 "cut_pct", "cut_l", "cut_r", "norm")}
        self.b = {k: tk.BooleanVar() for k in ("rz_l", "rz_r", "use_maxmin", "use_cut")}

        r = 0
        def row(label, widget, hint=None, expand=False):
            nonlocal r
            ttk.Label(form, text=label).grid(row=r, column=0, sticky="w", pady=4, padx=(0, 10))
            if hint:
                f = ttk.Frame(form)
                widget.pack(in_=f, side="left", fill="x", expand=expand)
                ttk.Label(f, text=hint, style="Muted.TLabel").pack(side="left", padx=(8, 0))
                f.grid(row=r, column=1, sticky="ew", pady=4)
                widget.lift(f)
            else:
                widget.grid(row=r, column=1, sticky="ew", pady=4)
            r += 1

        row("Bezeichnung (englisch)", ttk.Entry(form, textvariable=self.v["name"]), "steht so im Protokoll", expand=True)
        cb = ttk.Combobox(form, textvariable=self.v["art"], values=list(PRESETS), state="readonly", width=34)
        cb.bind("<<ComboboxSelected>>", lambda e: self.apply_preset())
        row("Lichtart", cb, "setzt Sektor und Randzonen")

        sec = ttk.Frame(form)
        self.e_von = ttk.Entry(sec, textvariable=self.v["von"], width=8); self.e_von.pack(side="left")
        ttk.Label(sec, text="°   bis  ").pack(side="left")
        self.e_bis = ttk.Entry(sec, textvariable=self.v["bis"], width=8); self.e_bis.pack(side="left")
        ttk.Label(sec, text="°").pack(side="left")
        row("Sektor von", sec, "0° = voraus, + = Steuerbord")

        tw = ttk.Frame(form)
        twcb = ttk.Combobox(tw, textvariable=self.v["tragweite"], width=12, state="readonly",
                            values=[f"{k} sm" for k in COLREG] + ["eigener Wert"])
        twcb.pack(side="left")
        twcb.bind("<<ComboboxSelected>>", lambda e: self.apply_range())
        ttk.Label(tw, text="   Mindestlichtstärke").pack(side="left")
        self.e_imin = ttk.Entry(tw, textvariable=self.v["i_min"], width=8); self.e_imin.pack(side="left", padx=4)
        ttk.Label(tw, text="cd").pack(side="left")
        row("Tragweite", tw, "nach COLREG Annex I §8")

        rz = ttk.Frame(form)
        self.cb_rzl = ttk.Checkbutton(rz, text="linke Grenze", variable=self.b["rz_l"]); self.cb_rzl.pack(side="left")
        self.cb_rzr = ttk.Checkbutton(rz, text="rechte Grenze", variable=self.b["rz_r"]); self.cb_rzr.pack(side="left", padx=12)
        row("50 %-Randzone (letzte 5°)", rz, "COLREG Annex I §9")

        mm_ = ttk.Frame(form)
        ttk.Checkbutton(mm_, text="prüfen, höchstens", variable=self.b["use_maxmin"], command=self.update_states).pack(side="left")
        self.e_mm = ttk.Entry(mm_, textvariable=self.v["max_min"], width=6); self.e_mm.pack(side="left", padx=4)
        row("Verhältnis Max/Min", mm_, "Peters+Bey-Vorgabe")

        co = ttk.Frame(form)
        self.cb_cut = ttk.Checkbutton(co, text="prüfen:  aus unter", variable=self.b["use_cut"], command=self.update_states)
        self.cb_cut.pack(side="left")
        self.e_cp = ttk.Entry(co, textvariable=self.v["cut_pct"], width=6); self.e_cp.pack(side="left", padx=4)
        ttk.Label(co, text="% von I min").pack(side="left")
        row("Cut-off", co)
        co2 = ttk.Frame(form)
        ttk.Label(co2, text="spätestens").pack(side="left")
        self.e_cl = ttk.Entry(co2, textvariable=self.v["cut_l"], width=5); self.e_cl.pack(side="left", padx=4)
        ttk.Label(co2, text="° links  /").pack(side="left")
        self.e_cr = ttk.Entry(co2, textvariable=self.v["cut_r"], width=5); self.e_cr.pack(side="left", padx=4)
        ttk.Label(co2, text="° rechts hinter der Sektorgrenze").pack(side="left")
        row("", co2)

        row("Automatisch erkennen an", ttk.Entry(form, textvariable=self.v["erkennen"]), "Textteile, mit Komma getrennt", expand=True)
        row("Bewertet nach", ttk.Entry(form, textvariable=self.v["norm"]), "Text im Protokoll", expand=True)

        pv = ttk.Frame(form)
        pv.grid(row=r, column=0, columnspan=2, sticky="w", pady=(10, 0))
        self.fig = Figure(figsize=(2.6, 2.3), dpi=100)
        self.ax = self.fig.add_subplot(111, projection="polar")
        self.canvas = FigureCanvasTkAgg(self.fig, master=pv)
        self.canvas.get_tk_widget().pack(side="left")
        self.summary = tk.StringVar()
        tk.Label(pv, textvariable=self.summary, bg="#F4F8F7", fg="#1D2B29", justify="left", anchor="nw",
                 font=("Segoe UI", 10), padx=12, pady=10, wraplength=360).pack(side="left", fill="y", padx=(12, 0))

        for k in self.v:
            self.v[k].trace_add("write", lambda *a: self.changed())
        for k in self.b:
            self.b[k].trace_add("write", lambda *a: self.changed())

    def _rename_item(self, i, name):
        if self.lst.get(i) == name:
            return
        sel = self.lst.curselection()
        self.lst.delete(i); self.lst.insert(i, name)
        self.lst.selection_clear(0, "end")
        for j in sel:
            self.lst.selection_set(j)

    def refresh_list(self, select=None):
        self.lst.delete(0, "end")
        self.keys = list(self.types)
        for k in self.keys:
            self.lst.insert("end", self.types[k].get("name", k))
        if select in self.keys:
            i = self.keys.index(select)
            self.lst.selection_clear(0, "end"); self.lst.selection_set(i); self.lst.see(i)
            self.load_form(select)

    def on_select(self):
        sel = self.lst.curselection()
        if not sel:
            return
        key = self.keys[sel[0]]
        if key == self.cur:
            return
        if not self.store_form():
            self.refresh_list(select=self.cur)
            return
        self.load_form(key)

    def load_form(self, key):
        self._loading = True
        self.cur = key
        lt = self.types[key]
        self.v["name"].set(lt.get("name", ""))
        self.v["erkennen"].set(", ".join(lt.get("erkennen", []) or []))
        lo, hi = lt.get("sektor", [-112.5, 112.5])
        self.v["von"].set(f"{float(lo):g}"); self.v["bis"].set(f"{float(hi):g}")
        self.v["art"].set(guess_preset(lt))
        imin = float(lt.get("i_min", 0))
        self.v["i_min"].set(f"{imin:g}")
        rng = next((f"{k} sm" for k, v in COLREG.items() if abs(v - imin) < 1e-6), "eigener Wert")
        self.v["tragweite"].set(rng)
        rz = lt.get("randzone", [True, True]) or [False, False]
        self.b["rz_l"].set(bool(rz[0])); self.b["rz_r"].set(bool(rz[1]))
        mm_ = lt.get("max_min")
        self.b["use_maxmin"].set(mm_ not in (None, 0)); self.v["max_min"].set(f"{float(mm_):g}" if mm_ else "1.5")
        co = lt.get("cutoff")
        self.b["use_cut"].set(bool(co))
        co = co or {"schwelle_prozent": 12.5, "max_grad_ausserhalb": [3, 3]}
        md = co.get("max_grad_ausserhalb", [3, 3]); md = md if isinstance(md, (list, tuple)) else [md, md]
        self.v["cut_pct"].set(f"{float(co.get('schwelle_prozent', 12.5)):g}")
        self.v["cut_l"].set(f"{float(md[0]):g}"); self.v["cut_r"].set(f"{float(md[1]):g}")
        self.v["norm"].set(lt.get("norm", "COLREG 1972 Annex I"))
        self._loading = False
        self.update_states(); self.draw()

    def form_to_dict(self):
        v, b = self.v, self.b
        name = v["name"].get().strip()
        if not name:
            raise ValueError("Bitte eine Bezeichnung eingeben.")
        lo, hi = num(v["von"].get(), "Sektor von"), num(v["bis"].get(), "Sektor bis")
        if not (-180 <= lo < hi <= 180):
            raise ValueError("Sektor: „von“ muss kleiner als „bis“ sein, beide zwischen -180° und 180°.")
        imin = num(v["i_min"].get(), "Mindestlichtstärke")
        if imin <= 0:
            raise ValueError("Die Mindestlichtstärke muss größer als 0 sein.")
        full = (hi - lo) >= 360
        d = dict(name=name, erkennen=[s.strip() for s in v["erkennen"].get().split(",") if s.strip()],
                 sektor=[lo, hi], i_min=imin)
        if not full:
            d["randzone"] = [b["rz_l"].get(), b["rz_r"].get()]
        if b["use_maxmin"].get():
            mm_ = num(v["max_min"].get(), "Max/Min")
            if mm_ < 1:
                raise ValueError("Max/Min muss mindestens 1 sein.")
            d["max_min"] = mm_
        if b["use_cut"].get() and not full:
            pct = num(v["cut_pct"].get(), "Cut-off-Schwelle")
            if not (0 < pct < 100):
                raise ValueError("Cut-off-Schwelle muss zwischen 0 und 100 % liegen.")
            d["cutoff"] = dict(schwelle_prozent=pct,
                               max_grad_ausserhalb=[num(v["cut_l"].get(), "Cut-off links"), num(v["cut_r"].get(), "Cut-off rechts")])
        d["norm"] = v["norm"].get().strip() or "COLREG 1972 Annex I"
        return d

    def store_form(self, quiet=False):
        if self.cur is None:
            return True
        try:
            self.types[self.cur] = self.form_to_dict()
        except ValueError as e:
            if not quiet:
                messagebox.showwarning("Eingabe prüfen", str(e), parent=self)
            return False
        self._rename_item(self.keys.index(self.cur), self.types[self.cur]["name"])
        return True

    def changed(self):
        if getattr(self, "_loading", False):
            return
        self.dirty = True
        self.status.set("Ungespeicherte Änderungen")
        if self.cur in getattr(self, "keys", []):
            self._rename_item(self.keys.index(self.cur), self.v["name"].get() or "(ohne Namen)")
        self.draw()

    def apply_preset(self):
        p = PRESETS.get(self.v["art"].get())
        if not p:
            return
        self._loading = True
        self.v["von"].set(f"{p['sektor'][0]:g}"); self.v["bis"].set(f"{p['sektor'][1]:g}")
        self.b["rz_l"].set(p["randzone"][0]); self.b["rz_r"].set(p["randzone"][1])
        self.b["use_cut"].set(p["cutoff"])
        rng = self.v["tragweite"].get()
        if rng.endswith("sm") and not self.v["name"].get().strip():
            self.v["name"].set(f"{p['en']} {rng.split()[0]} NM")
        self._loading = False
        self.changed(); self.update_states()

    def apply_range(self):
        t = self.v["tragweite"].get()
        if t.endswith("sm"):
            n = int(t.split()[0])
            self.v["i_min"].set(f"{COLREG[n]:g}")
            name = self.v["name"].get()
            if re.search(r"\d+ NM$", name):
                self.v["name"].set(re.sub(r"\d+ NM$", f"{n} NM", name))
        self.update_states()

    def update_states(self):
        try:
            lo, hi = float(self.v["von"].get()), float(self.v["bis"].get())
            full = (hi - lo) >= 360
        except ValueError:
            full = False
        self.e_imin.configure(state="normal" if self.v["tragweite"].get() == "eigener Wert" else "readonly")
        self.e_mm.configure(state="normal" if self.b["use_maxmin"].get() else "disabled")
        for w in (self.cb_rzl, self.cb_rzr, self.cb_cut):
            w.configure(state="disabled" if full else "normal")
        cut_on = self.b["use_cut"].get() and not full
        for w in (self.e_cp, self.e_cl, self.e_cr):
            w.configure(state="normal" if cut_on else "disabled")
        custom = self.v["art"].get() == "Benutzerdefiniert"
        for w in (self.e_von, self.e_bis):
            w.configure(state="normal" if custom else "readonly")

    def draw(self):
        ax = self.ax
        ax.clear()
        ax.set_theta_zero_location("N"); ax.set_theta_direction(-1)
        ax.set_yticks([]); ax.set_xticks(np.deg2rad([0, 90, 180, 270]))
        ax.set_xticklabels(["voraus", "Stb", "achtern", "Bb"], fontsize=7)
        try:
            lo, hi = float(self.v["von"].get().replace(",", ".")), float(self.v["bis"].get().replace(",", "."))
            imin = float(self.v["i_min"].get().replace(",", "."))
        except ValueError:
            self.canvas.draw_idle(); return
        th = np.deg2rad(np.linspace(lo, hi, 200))
        ax.fill_between(th, 0, 1, color="#E5EFED")
        if self.b["rz_l"].get() and (hi - lo) < 360:
            t = np.deg2rad(np.linspace(lo, lo + 5, 20)); ax.fill_between(t, 0, 1, color="#CFE2DE")
        if self.b["rz_r"].get() and (hi - lo) < 360:
            t = np.deg2rad(np.linspace(hi - 5, hi, 20)); ax.fill_between(t, 0, 1, color="#CFE2DE")
        if (hi - lo) < 360:
            for a in (lo, hi):
                ax.plot([np.deg2rad(a)] * 2, [0, 1], color=CI, lw=1.5)
        ax.set_ylim(0, 1)
        self.fig.tight_layout(); self.canvas.draw_idle()
        txt = f"Sektor {hi - lo:g}° breit ({lo:+g}° … {hi:+g}°)\nMindestens {imin:g} cd"
        if self.b["use_maxmin"].get():
            txt += f"\nMax/Min höchstens {self.v['max_min'].get()} (ohne Randzonen)"
        if self.b["use_cut"].get() and (hi - lo) < 360:
            try:
                txt += (f"\nCut-off: unter {float(self.v['cut_pct'].get()) / 100 * imin:.2f} cd "
                        f"spätestens {self.v['cut_l'].get()}° / {self.v['cut_r'].get()}° hinter der Grenze")
            except ValueError:
                pass
        self.summary.set(txt)

    def new_type(self):
        if not self.store_form():
            return
        k = self._unique("neu")
        self.types[k] = dict(name="", erkennen=[], sektor=[-112.5, 112.5], i_min=12.0, randzone=[True, True], max_min=1.5,
                             cutoff=dict(schwelle_prozent=12.5, max_grad_ausserhalb=[3, 3]), norm="COLREG 1972 Annex I")
        self.refresh_list(select=k)
        self.v["name"].set("New lamp type")
        self.changed()

    def copy_type(self):
        if self.cur is None or not self.store_form():
            return
        k = self._unique(self.cur + "_kopie")
        src = self.types[self.cur]
        self.types[k] = yaml.safe_load(yaml.safe_dump(src))
        self.types[k]["name"] = src["name"] + " (copy)"
        self.types[k]["erkennen"] = []
        self.refresh_list(select=k)
        self.changed()

    def delete_type(self):
        if self.cur is None:
            return
        if not messagebox.askyesno("Löschen", f"Lampentyp „{self.types[self.cur].get('name')}“ wirklich löschen?", parent=self):
            return
        del self.types[self.cur]
        self.cur = None
        self.refresh_list(select=next(iter(self.types), None))
        self.changed()

    def _unique(self, base):
        base = re.sub(r"[^a-z0-9_]", "", base.lower()) or "typ"
        k, n = base, 2
        while k in self.types:
            k, n = f"{base}{n}", n + 1
        return k

    # ================================================================ Einstellungen
    def _build_settings(self):
        S = self.tab_set
        S.columnconfigure(1, weight=1)
        s = self.settings
        self.sv = {k: tk.StringVar(value=str(s.get(k, ""))) for k in
                   ("messordner", "ausgabe_ordner", "protokoll_nr_format", "dateiname_format", "hersteller", "fusszeile")}
        self.sb = {k: tk.BooleanVar(value=bool(s.get(k, d))) for k, d in
                   (("messdatei_archivieren", True), ("vertikal_colreg_60_prozent", False), ("pdf_oeffnen", True))}
        r = 0
        def row(label, widget, hint=None):
            nonlocal r
            ttk.Label(S, text=label).grid(row=r, column=0, sticky="nw", pady=5, padx=(0, 10))
            widget.grid(row=r, column=1, sticky="ew", pady=5)
            if hint:
                ttk.Label(S, text=hint, style="Muted.TLabel").grid(row=r, column=2, sticky="w", padx=(8, 0))
            r += 1

        def folder(var):
            f = ttk.Frame(S)
            ttk.Entry(f, textvariable=var).pack(side="left", fill="x", expand=True)
            ttk.Button(f, text="Wählen …", command=lambda: self._pick(var)).pack(side="left", padx=(6, 0))
            return f
        row("Messordner (LISUN)", folder(self.sv["messordner"]), "hier speichert LISUN die .gmsax")
        row("Ablage Protokolle", folder(self.sv["ausgabe_ordner"]), "PDFs + Kopie der Messdateien")
        row("Protokoll-Nr.", ttk.Entry(S, textvariable=self.sv["protokoll_nr_format"]), "{jahr}, {nr:04d} = 4-stellig")
        row("Dateiname", ttk.Entry(S, textvariable=self.sv["dateiname_format"]), "{nr}, {typ}, {serial}")
        row("Hersteller", ttk.Entry(S, textvariable=self.sv["hersteller"]))
        row("Fußzeile", ttk.Entry(S, textvariable=self.sv["fusszeile"]))

        pf = ttk.Frame(S)
        self.testers = tk.Listbox(pf, height=5, relief="solid", bd=1, highlightthickness=0, exportselection=False)
        for t in s.get("pruefer", []) or []:
            self.testers.insert("end", t)
        self.testers.pack(side="left", fill="x", expand=True)
        pb = ttk.Frame(pf); pb.pack(side="left", padx=(6, 0), anchor="n")
        self.new_tester = tk.StringVar()
        ttk.Entry(pb, textvariable=self.new_tester, width=18).pack()
        ttk.Button(pb, text="Hinzufügen", command=self._add_tester).pack(fill="x", pady=3)
        ttk.Button(pb, text="Entfernen", command=self._del_tester).pack(fill="x")
        row("Prüfer", pf)

        ttk.Checkbutton(S, text="Kopie der Messdatei zum Protokoll ablegen", variable=self.sb["messdatei_archivieren"]).grid(row=r, column=1, sticky="w"); r += 1
        ttk.Checkbutton(S, text="PDF nach dem Erzeugen öffnen", variable=self.sb["pdf_oeffnen"]).grid(row=r, column=1, sticky="w"); r += 1
        ttk.Checkbutton(S, text="Ebenen über ±5° vertikal: nur 60 % der Mindestlichtstärke fordern (COLREG Annex I §10)",
                        variable=self.sb["vertikal_colreg_60_prozent"]).grid(row=r, column=1, sticky="w"); r += 1
        for var in list(self.sv.values()) + list(self.sb.values()):
            var.trace_add("write", lambda *a: self.changed())

    def _pick(self, var):
        d = filedialog.askdirectory(parent=self, initialdir=var.get() or None)
        if d:
            var.set(os.path.normpath(d))

    def _add_tester(self):
        t = self.new_tester.get().strip()
        if t:
            self.testers.insert("end", t); self.new_tester.set(""); self.changed()

    def _del_tester(self):
        for i in reversed(self.testers.curselection()):
            self.testers.delete(i)
        self.changed()

    def settings_dict(self):
        s = dict(self.settings)
        for k, var in self.sv.items():
            s[k] = var.get().strip()
        for k, var in self.sb.items():
            s[k] = bool(var.get())
        s["pruefer"] = list(self.testers.get(0, "end"))
        try:
            s["protokoll_nr_format"].format(jahr=2026, nr=1)
            s["dateiname_format"].format(nr="X", typ="Y", serial="Z")
        except (KeyError, ValueError, IndexError) as e:
            raise ValueError(f"Format von Protokoll-Nr./Dateiname ungültig: {e}")
        return s

    # ================================================================ Speichern
    def save_all(self):
        if not self.store_form():
            return False
        try:
            s = self.settings_dict()
        except ValueError as e:
            messagebox.showwarning("Eingabe prüfen", str(e), parent=self)
            return False
        names = [t["name"] for t in self.types.values()]
        if len(names) != len(set(names)):
            messagebox.showwarning("Eingabe prüfen", "Zwei Lampentypen haben dieselbe Bezeichnung.", parent=self)
            return False
        d = core.app_dir()
        write_yaml(os.path.join(d, "lampentypen.yaml"), HEADER_TYPES, self.types)
        write_yaml(os.path.join(d, "einstellungen.yaml"), HEADER_SETTINGS, s)
        self.settings = s
        self.dirty = False
        self.status.set("Gespeichert " + datetime.datetime.now().strftime("%H:%M:%S") + "  ·  alte Fassung unter „Sicherungen“")
        if self.on_saved:
            self.on_saved()
        return True

    def close(self):
        if self.dirty:
            a = messagebox.askyesnocancel("Ungespeicherte Änderungen", "Änderungen speichern?", parent=self)
            if a is None:
                return
            if a and not self.save_all():
                return
        self.destroy()
