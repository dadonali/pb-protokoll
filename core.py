"""Peters+Bey Prüfprotokoll – Kern: LISUN .gmsax lesen, auswerten, PDF erzeugen.

Wird vom Fenster (app.py) benutzt, kann aber auch direkt aufgerufen werden:
    python core.py <messung.gmsax> <lampentyp-schlüssel> [ausgabe.pdf]
"""
import io
import os
import re
import sys
import shutil
import sqlite3
import hashlib
import datetime

import numpy as np
import yaml
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib import colors
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, PageTemplate, Frame, Paragraph, Spacer, Table,
                                TableStyle, Image, KeepTogether, PageBreak)
from reportlab.lib.styles import ParagraphStyle
from reportlab.graphics import renderPDF
from svglib.svglib import svg2rlg

VERSION = "1.3.1"


# ------------------------------------------------------------------ Pfade
def app_dir():
    """Ordner der Konfigdateien: neben der .exe bzw. neben diesem Skript."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def asset_dir():
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return os.path.join(sys._MEIPASS, "assets")
    return os.path.join(app_dir(), "assets")


A = asset_dir()
pdfmetrics.registerFont(TTFont("DV", os.path.join(A, "DejaVuSans.ttf")))
pdfmetrics.registerFont(TTFont("DVB", os.path.join(A, "DejaVuSans-Bold.ttf")))
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 8})

CI = "#00594F"; CI_LIGHT = "#E5EFED"; CI_MID = "#CFE2DE"; RED = "#B42318"
INK = colors.HexColor("#1D2B29"); MUTED = colors.HexColor("#5E6E6B"); LINE = colors.HexColor("#C8D6D3")
BRAND = colors.HexColor(CI); OKC = colors.HexColor(CI); NOK = colors.HexColor(RED); SOFT = colors.HexColor(CI_LIGHT)
PLANE_COLORS = ["#00594F", "#3E8E7E", "#8FBFB3", "#B5651D", "#E0A458", "#7A5C99", "#5C7A99"]


# ------------------------------------------------------------------ Konfiguration
def load_yaml(name):
    with open(os.path.join(app_dir(), name), encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_config():
    return load_yaml("einstellungen.yaml"), load_yaml("lampentypen.yaml")


def suggest_type(lamp_types, *texts):
    """Lampentyp anhand von Lampenname / Dateiname vorschlagen (Feld 'erkennen')."""
    hay = " ".join(t.lower() for t in texts if t)
    for key, lt in lamp_types.items():
        for pat in lt.get("erkennen", []) or []:
            if pat.lower() in hay:
                return key
    return None


# ------------------------------------------------------------------ Messdatei lesen
def _vplane(pos):
    v = float(pos)
    return v - 360 if v > 180 else v


def read_gmsax(path):
    """Liest eine LISUN-Messdatei (.gmsax, SQLite) nur lesend ein."""
    uri = "file:" + os.path.abspath(path).replace("\\", "/") + "?mode=ro&immutable=1"
    c = sqlite3.connect(uri, uri=True)
    c.row_factory = sqlite3.Row
    try:
        inst = c.execute("select * from Instancetbl").fetchone()
        reg = c.execute("select * from Regtbl").fetchone()
        elec = c.execute("select vol, cur, pow from ElecData").fetchone()
        dev = [(r["name"], r["sn"], r["comments"]) for r in c.execute("select * from devicestbl")]
        planes = []
        for r in c.execute("select * from slicetbl order by ID"):
            if not r["result"]:
                continue
            I = np.frombuffer(r["result"], dtype="<f4").astype(float)
            step = r["step"] * (1 if r["end"] >= r["start"] else -1)
            H = r["start"] + np.arange(len(I)) * step
            H = ((H + 180) % 360) - 180          # auf -180 … <180 normieren
            o = np.argsort(H)
            planes.append(dict(v=_vplane(r["position"]), H=H[o], I=I[o]))
    finally:
        c.close()
    if not planes:
        raise ValueError("Die Datei enthält keine Messwerte (Messung nicht abgeschlossen oder LISUN noch geöffnet?).")
    planes.sort(key=lambda p: (abs(p["v"]), -p["v"]))
    dist = None
    for _, _, com in dev:
        try:
            dist = float(com)
        except (TypeError, ValueError):
            pass
    raw = open(path, "rb").read()
    return dict(
        path=path, file=os.path.basename(path), sha=hashlib.sha256(raw).hexdigest(),
        template=inst["name"] if inst else "", luminaire=(inst["LuminaireName"] or "") if inst else "",
        manufacturer=((inst["manufacturer"] if inst else "") or (reg["name"] if reg else "") or ""),
        operator=(inst["Operator"] or "") if inst else "", serial=(inst["lampnumber"] or "") if inst else "",
        remark=(inst["remark"] or "") if inst else "", test_time=inst["testtime"] if inst else "",
        U=elec["vol"] if elec else None, I_A=elec["cur"] if elec else None, P=elec["pow"] if elec else None,
        devices=dev, distance=dist, planes=planes)


# ------------------------------------------------------------------ Auswertung
def _interp(p, h):
    return float(np.interp(h, p["H"], p["I"], period=360))


def _cutoff_angle(p, edge, direction, threshold, search=30.0, step=0.1):
    """Erster Winkel ab Sektorgrenze nach außen, an dem I <= Schwelle ist (Abstand zur Grenze in °)."""
    for k in np.arange(0, search + step / 2, step):
        if _interp(p, edge + direction * k) <= threshold:
            return round(float(k), 2)
    return None


def evaluate_plane(p, lt, settings):
    lo, hi = lt["sektor"]
    full = (lo, hi) == (-180, 180) or (hi - lo) >= 360
    i_min_req = float(lt["i_min"])
    if abs(p["v"]) > 5 and settings.get("vertikal_colreg_60_prozent", False):
        i_min_req *= 0.6
    H, I = p["H"], p["I"]
    sec = np.ones_like(H, bool) if full else (H >= lo) & (H <= hi)
    rz = lt.get("randzone", [True, True]) if not full else [False, False]
    inner = sec.copy()
    if rz[0]:
        inner &= H >= lo + 5
    if rz[1]:
        inner &= H <= hi - 5
    zone = sec & ~inner
    r = dict(v=p["v"], i_min_req=i_min_req)
    r["imin"] = float(I[inner].min()); r["h_imin"] = float(H[inner][I[inner].argmin()])
    r["imax"] = float(I[inner].max()); r["h_imax"] = float(H[inner][I[inner].argmax()])
    r["ok_min"] = r["imin"] >= i_min_req
    if zone.any():
        r["edge"] = float(I[zone].min()); r["h_edge"] = float(H[zone][I[zone].argmin()])
        r["ok_edge"] = r["edge"] >= 0.5 * i_min_req
    else:
        r["edge"] = None; r["ok_edge"] = True
    mm_lim = lt.get("max_min")
    # Max/Min nur im offiziellen Bereich: Sektor ohne die 5°-Randzonen, in denen die Lichtstärke abfallen darf
    r["ratio"] = float(I[inner].max() / I[inner].min()) if I[inner].min() > 0 else float("inf")
    r["ok_ratio"] = True if mm_lim in (None, 0) else r["ratio"] <= float(mm_lim)
    co = lt.get("cutoff")
    r["cut"] = None; r["ok_cut"] = True
    if co and not full:
        thr = float(co["schwelle_prozent"]) / 100.0 * float(lt["i_min"])
        maxdeg = co.get("max_grad_ausserhalb", [3, 3])
        if not isinstance(maxdeg, (list, tuple)):
            maxdeg = [maxdeg, maxdeg]
        a_lo = _cutoff_angle(p, lo, -1, thr)
        a_hi = _cutoff_angle(p, hi, +1, thr)
        ok_lo = a_lo is not None and a_lo <= maxdeg[0]
        ok_hi = a_hi is not None and a_hi <= maxdeg[1]
        r["cut"] = dict(thr=thr, lo=a_lo, hi=a_hi, max=maxdeg, ok_lo=ok_lo, ok_hi=ok_hi)
        r["ok_cut"] = ok_lo and ok_hi
    r["ok"] = r["ok_min"] and r["ok_edge"] and r["ok_ratio"] and r["ok_cut"]
    return r


def evaluate(d, lt, settings):
    rows = [evaluate_plane(p, lt, settings) for p in d["planes"]]
    return rows, all(r["ok"] for r in rows)


# ------------------------------------------------------------------ Diagramme
def plot_planes(ax, d, lt):
    if lt:
        lo, hi = lt["sektor"]
        ax.axvspan(lo, hi, color=CI_LIGHT, zorder=0, label="Required sector")
        ax.axhline(float(lt["i_min"]), color=RED, lw=1, ls="--", label=f"I min = {float(lt['i_min']):.2f} cd")
        co = lt.get("cutoff")
        if co and (hi - lo) < 360:
            thr = float(co["schwelle_prozent"]) / 100.0 * float(lt["i_min"])
            ax.axhline(thr, color="#8A6D00", lw=0.8, ls="-.", label=f"Cut-off threshold {thr:.2f} cd")
    for k, p in enumerate(d["planes"]):
        ax.plot(p["H"], p["I"], color=PLANE_COLORS[k % len(PLANE_COLORS)], lw=1.4 if p["v"] == 0 else 0.9,
                label="V = 0°" if p["v"] == 0 else f"V = {p['v']:+.1f}°", zorder=3 + (p["v"] == 0))
    ymax = max(p["I"].max() for p in d["planes"])
    ax.set_xlim(-180, 180); ax.set_xticks(range(-180, 181, 30)); ax.set_ylim(0, ymax * 1.15)
    ax.set_xlabel("Horizontal angle H [°]"); ax.set_ylabel("Luminous intensity I [cd]")
    ax.grid(color="#DCE6E4", lw=0.5)
    for k, sp in ax.spines.items():
        if k in ("top", "right"):
            sp.set_visible(False)


def _png(fig):
    b = io.BytesIO(); fig.savefig(b, format="png"); plt.close(fig); b.seek(0); return b


def chart_planes(d, lt):
    fig, ax = plt.subplots(figsize=(7.2, 3.1), dpi=200)
    plot_planes(ax, d, lt)
    ax.legend(loc="upper center", fontsize=6.3, frameon=False, ncol=4, bbox_to_anchor=(0.5, 1.17))
    fig.tight_layout()
    return _png(fig)


def chart_edges(d, lt):
    lo, hi = lt["sektor"]
    fig, axs = plt.subplots(1, 2, figsize=(7.2, 2.2), dpi=200, sharey=True)
    co = lt.get("cutoff")
    thr = float(co["schwelle_prozent"]) / 100.0 * float(lt["i_min"]) if co else None
    for ax, edge, side, name in ((axs[0], lo, -1, "Sector limit " + f"{lo:+.1f}°"), (axs[1], hi, 1, "Sector limit " + f"{hi:+.1f}°")):
        a, b = sorted((edge - side * 10, edge + side * 10))
        for k, p in enumerate(d["planes"]):
            m = (p["H"] >= a) & (p["H"] <= b)
            ax.plot(p["H"][m], p["I"][m], color=PLANE_COLORS[k % len(PLANE_COLORS)], lw=1.2 if p["v"] == 0 else 0.8,
                    marker="o" if p["v"] == 0 else None, ms=1.8)
        ax.axvline(edge, color=CI, lw=0.8, ls="--")
        if co:
            md = co.get("max_grad_ausserhalb", [3, 3]); md = md if isinstance(md, (list, tuple)) else [md, md]
            ax.axvspan(edge, edge + side * md[0 if side < 0 else 1], color="#F3E9C9", zorder=0)
            ax.axhline(thr, color="#8A6D00", lw=0.8, ls="-.")
        ax.axhline(float(lt["i_min"]), color=RED, lw=0.8, ls=":")
        ax.set_title(name, fontsize=8); ax.set_xlim(a, b); ax.set_xticks(np.arange(a, b + 0.1, 5))
        ax.grid(color="#DCE6E4", lw=0.5); ax.set_xlabel("H [°]")
        for k2, sp in ax.spines.items():
            if k2 in ("top", "right"):
                sp.set_visible(False)
    axs[0].set_ylabel("I [cd]")
    fig.tight_layout()
    return _png(fig)


def chart_polar(d):
    fig = plt.figure(figsize=(3.4, 3.4), dpi=200); ax = fig.add_subplot(projection="polar")
    ax.set_theta_zero_location("N"); ax.set_theta_direction(-1)
    p0 = next((p for p in d["planes"] if p["v"] == 0), d["planes"][0])
    th = np.deg2rad(np.append(p0["H"], p0["H"][0] + 360)); r = np.append(p0["I"], p0["I"][0])
    ax.fill(th, r, color=CI_LIGHT); ax.plot(th, r, color=CI, lw=1.2)
    ax.set_title("Polar diagram, V = 0° [cd]", fontsize=8, pad=14); ax.tick_params(labelsize=6)
    ax.set_rlabel_position(112); ax.grid(color="#DCE6E4", lw=0.5)
    fig.tight_layout()
    return _png(fig)


# ------------------------------------------------------------------ Protokoll-Nr.
def next_report_no(settings, peek=False):
    out = settings["ausgabe_ordner"]
    os.makedirs(out, exist_ok=True)
    cf = os.path.join(out, "protokoll_zaehler.txt")
    year = datetime.date.today().year
    n = 0
    if os.path.exists(cf):
        try:
            y, n = open(cf).read().split()
            n = int(n) if int(y) == year else 0
        except ValueError:
            n = 0
    n += 1
    if not peek:
        with open(cf, "w") as f:
            f.write(f"{year} {n}")
    return settings.get("protokoll_nr_format", "LM-{jahr}-{nr:04d}").format(jahr=year, nr=n)


def safe_name(s):
    return re.sub(r"[^\w .-]", "", s).strip()


# ------------------------------------------------------------------ PDF
def fmt(x, n=2):
    return f"{x:,.{n}f}"


def build_pdf(d, lt, settings, out, report_no, extra, draft=False):
    """extra: dict(luminaire, serial, tester, remark) – Eingaben aus dem Fenster."""
    lum = extra.get("luminaire") or d["luminaire"]
    st = lambda **k: ParagraphStyle("x", fontName=k.pop("f", "DV"), fontSize=k.pop("s", 8.5), leading=k.pop("l", 11),
                                    textColor=k.pop("c", INK), **k)
    P = lambda t, **k: Paragraph(t, st(**k))
    logo = svg2rlg(os.path.join(A, "logo_neg.svg"))
    footer = settings.get("fusszeile", "Peters + Bey")

    def on_page(c, doc):
        w, h = A4; band = 22 * mm
        if draft:
            c.saveState()
            c.setFillColor(colors.Color(0.71, 0.14, 0.09, alpha=0.10))
            c.setFont("DVB", 64); c.translate(w / 2, h / 2); c.rotate(40)
            c.drawCentredString(0, 10, "PREVIEW"); c.setFont("DVB", 20)
            c.drawCentredString(0, -30, "draft – not a valid test report")
            c.restoreState()
        c.setFillColor(BRAND); c.rect(0, h - band, w, band, stroke=0, fill=1)
        sc = 62 * mm / logo.width
        c.saveState(); c.translate(18 * mm - 12 * sc, h - band / 2 - logo.height * sc / 2); c.scale(sc, sc)
        renderPDF.draw(logo, c, 0, 0); c.restoreState()
        c.setFont("DVB", 10.5); c.setFillColor(colors.white)
        c.drawRightString(w - 18 * mm, h - 10 * mm, "Test Report – Luminous Intensity Distribution")
        c.setFont("DV", 8); c.setFillColor(colors.HexColor(CI_MID))
        c.drawRightString(w - 18 * mm, h - 14.5 * mm, f"Report No. {report_no}  ·  {lum or lt['name']}")
        c.setStrokeColor(LINE); c.setLineWidth(0.6); c.line(18 * mm, 14 * mm, w - 18 * mm, 14 * mm)
        c.setFont("DV", 7); c.setFillColor(MUTED)
        c.drawString(18 * mm, 10 * mm, f"{footer} · Page {doc.page}")
        t1, t2, t3 = "Measured with ", "LISUN", " LSG-1950 Goniophotometer"
        w1 = c.stringWidth(t1, "DV", 7); w2 = c.stringWidth(t2, "DVB", 7.5); w3 = c.stringWidth(t3, "DV", 7)
        bw = w1 + w2 + w3 + 6 * mm; bx = w - 18 * mm - bw; by = 8.4 * mm
        c.roundRect(bx, by, bw, 4.6 * mm, 1.2 * mm, stroke=1, fill=0)
        x = bx + 3 * mm; y = by + 1.45 * mm
        c.drawString(x, y, t1); c.setFont("DVB", 7.5); c.setFillColor(INK); c.drawString(x + w1, y, t2)
        c.setFont("DV", 7); c.setFillColor(MUTED); c.drawString(x + w1 + w2, y, t3)

    doc = BaseDocTemplate(out, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=30 * mm, bottomMargin=18 * mm,
                          title=f"Test Report {report_no}", author="Peters+Bey")
    doc.addPageTemplates([PageTemplate(frames=[Frame(18 * mm, 18 * mm, A4[0] - 36 * mm, A4[1] - 48 * mm)], onPage=on_page)])
    W = A4[0] - 36 * mm
    S = []
    rows, ok = evaluate(d, lt, settings)
    lo, hi = lt["sektor"]
    full = (hi - lo) >= 360

    # Ergebnis-Banner
    sub = f"{lt['name']} · " + ("all-round 360°" if full else f"sector {lo:+.1f}° … {hi:+.1f}°") + \
          f"<br/>Assessed to: {lt.get('norm', 'COLREG 1972 Annex I')}"
    banner = Table([[P("Result", s=8, c=colors.white), P("PASSED" if ok else "FAILED", f="DVB", s=14, l=17, c=colors.white),
                     P(sub, s=8, c=colors.white)]], colWidths=[22 * mm, 44 * mm, W - 66 * mm])
    banner.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), OKC if ok else NOK), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                                ("LEFTPADDING", (0, 0), (-1, -1), 8)]))
    S += [banner, Spacer(1, 5 * mm)]

    def kv(title, items):
        t = Table([[P(title, f="DVB", s=8.5), ""]] + [[P(k, c=MUTED, s=8), P(v, s=8)] for k, v in items],
                  colWidths=[30 * mm, (W / 2 - 4 * mm) - 30 * mm])
        t.setStyle(TableStyle([("SPAN", (0, 0), (1, 0)), ("LINEBELOW", (0, 0), (-1, 0), 0.8, BRAND),
                               ("LINEBELOW", (0, 1), (-1, -1), 0.3, LINE), ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        return t
    dash = "—"
    supply = f"DC {fmt(d['U'])} V · {fmt(d['I_A'], 3)} A · {fmt(d['P'])} W" if d["U"] else dash
    items_l = [("Designation", lum or dash), ("Lamp type", lt["name"]), ("Serial No.", extra.get("serial") or d["serial"] or dash),
               ("Manufacturer", settings.get("hersteller") or d["manufacturer"] or dash), ("Supply (measured)", supply)]
    if extra.get("remark"):
        items_l.append(("Remark", extra["remark"]))
    planes_txt = ", ".join("0°" if p["v"] == 0 else f"{p['v']:+.1f}°" for p in d["planes"])
    equip = ", ".join(f"{n} [{sn}]" for n, sn, _ in d["devices"])
    items_r = [("Test date", d["test_time"]), ("Tested by", extra.get("tester") or d["operator"] or dash),
               ("Test distance", f"{fmt(d['distance'], 3)} m" if d["distance"] else dash),
               ("Vertical planes", planes_txt), ("Scan", "H ±180° in 0.5° steps"), ("Equipment", equip)]
    two = Table([[kv("Test Item", items_l), kv("Test Conditions", items_r)]], colWidths=[W / 2, W / 2])
    two.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                             ("RIGHTPADDING", (0, 0), (0, 0), 4 * mm)]))
    S += [two, Spacer(1, 5 * mm)]

    # Ergebnis je Ebene
    def mark(b):
        return f'<font color="{CI if b else RED}"><b>{"✓" if b else "✗"}</b></font>'
    has_cut = any(r["cut"] for r in rows)
    has_ratio = lt.get("max_min") not in (None, 0)
    hdr = ["Plane", "I min ¹", "Edge zone ²", "Max / Min ³"] + (["Cut-off ⁴"] if has_cut else []) + ["Result"]
    tr = [[P(h, f="DVB", s=7.5) for h in hdr]]
    for r in rows:
        line = [P("0°" if r["v"] == 0 else f"{r['v']:+.1f}°", s=8, f="DVB" if r["v"] == 0 else "DV"),
                P(f"{fmt(r['imin'])} cd ({r['h_imin']:+.1f}°) {mark(r['ok_min'])}", s=7.5),
                P((f"{fmt(r['edge'])} cd ({r['h_edge']:+.1f}°) {mark(r['ok_edge'])}") if r["edge"] is not None else dash, s=7.5),
                P(f"{fmt(r['ratio'])} {mark(r['ok_ratio']) if has_ratio else ''}", s=7.5)]
        if has_cut:
            c = r["cut"]
            f = lambda a: f"{a:.1f}°" if a is not None else "&gt;30°"
            line.append(P(f"{f(c['lo'])} {mark(c['ok_lo'])} / {f(c['hi'])} {mark(c['ok_hi'])}", s=7.5) if c else P(dash, s=7.5))
        line.append(P("Pass" if r["ok"] else "Fail", f="DVB", s=8, c=OKC if r["ok"] else NOK))
        tr.append(line)
    cw = [14 * mm, 35 * mm, 35 * mm, 22 * mm] + ([32 * mm] if has_cut else [])
    cw.append(W - sum(cw))
    t = Table(tr, colWidths=cw)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), SOFT), ("LINEBELOW", (0, 0), (-1, -1), 0.3, LINE),
                           ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 3),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    S += [P("Results per Plane", f="DVB", s=9.5, l=13), Spacer(1, 1.5 * mm), t]

    imin = float(lt["i_min"])
    notes = [f"¹ Minimum intensity ≥ {fmt(imin)} cd " + ("over 360°." if full else "within the sector, up to 5° inside the sector limits.")]
    if settings.get("vertikal_colreg_60_prozent", False):
        notes[0] += f" For planes beyond ±5° vertical: ≥ 60 % ({fmt(imin * 0.6)} cd), COLREG Annex I §10."
    notes.append(f"² Last 5° inside the sector limits: ≥ 50 % of the minimum intensity ({fmt(imin / 2)} cd), COLREG Annex I §9." if not full else "² Not applicable for all-round lights.")
    rng_txt = "over 360°" if full else "within the sector, excluding the 5° edge zones"
    notes.append(f"³ Ratio of maximum to minimum intensity {rng_txt}, limit ≤ {fmt(float(lt['max_min']), 1)} (Peters+Bey requirement)." if has_ratio else f"³ Ratio of maximum to minimum intensity {rng_txt}, informative only.")
    if has_cut:
        co = lt["cutoff"]; md = co.get("max_grad_ausserhalb", [3, 3]); md = md if isinstance(md, (list, tuple)) else [md, md]
        notes.append(f"⁴ Angle beyond the sector limit ({lo:+.1f}° / {hi:+.1f}°) at which the intensity falls to ≤ {fmt(float(co['schwelle_prozent']), 1)} % "
                     f"of the minimum intensity ({fmt(float(co['schwelle_prozent']) / 100 * imin)} cd); required within {md[0]:g}° / {md[1]:g}° (Peters+Bey criterion).")
    S += [P("&nbsp;&nbsp;".join(notes), s=7, c=MUTED, l=9.5, spaceBefore=3), Spacer(1, 4 * mm)]
    S += [Image(chart_planes(d, lt), width=W, height=W * 3.1 / 7.2)]
    S += [PageBreak()]

    if not full:
        S += [P("Sector Limits in Detail", f="DVB", s=9.5, l=13), Spacer(1, 1 * mm),
              Image(chart_edges(d, lt), width=W, height=W * 2.2 / 7.2), Spacer(1, 3 * mm)]

    pol = Image(chart_polar(d), width=50 * mm, height=50 * mm)
    info = [P("Notes", f="DVB", s=9.5, l=13), Spacer(1, 1.5 * mm),
            P("Luminous intensity as recorded by the LISUN LSG-1950 (illuminance × test distance²). Positive V = above the horizontal plane. "
              "Polar diagram: 0° = forward direction, clockwise = starboard.", s=7.5, c=MUTED, l=10), Spacer(1, 3 * mm),
            P(f"Measurement file: {d['file']}<br/>SHA-256: {d['sha'][:32]}…<br/>LISUN template: {d['template']} (limits of the template not used)<br/>"
              f"Report generator v{VERSION}", s=7, c=MUTED, l=9.5)]
    side = Table([[pol, info]], colWidths=[54 * mm, W - 54 * mm])
    side.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    S += [side, Spacer(1, 3 * mm)]

    # Wertetabelle 10°
    hdr = [P("H \\ V", f="DVB", s=7)] + [P("0°" if p["v"] == 0 else f"{p['v']:+.1f}°", f="DVB", s=7) for p in d["planes"]]
    rv = [hdr]
    for h in np.arange(-180, 180.1, 10):
        inside = full or (lo <= h <= hi)
        rv.append([P(f"{h:+.0f}", s=7, c=MUTED)] + [P(fmt(_interp(p, h)), s=7, f="DVB" if inside else "DV") for p in d["planes"]])
    half = (len(rv) + 1) // 2
    cols = len(hdr); cwv = (W / 2 - 3 * mm) / cols

    def mk(rr):
        tt = Table(rr, colWidths=[cwv] * cols, repeatRows=1)
        tt.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), SOFT), ("LINEBELOW", (0, 0), (-1, -1), 0.25, LINE),
                                ("ALIGN", (0, 0), (-1, -1), "RIGHT"), ("TOPPADDING", (0, 0), (-1, -1), 0.6),
                                ("BOTTOMPADDING", (0, 0), (-1, -1), 0.6)]))
        return tt
    pair = Table([[mk(rv[:half]), mk([rv[0]] + rv[half:])]], colWidths=[W / 2, W / 2])
    pair.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    S += [P("Measured Values in cd (10° grid, values inside the required sector in bold)", f="DVB", s=9.5, l=13), Spacer(1, 1.5 * mm), pair,
          Spacer(1, 4 * mm)]

    sig = Table([[P("Tested by (name, date, signature)", s=7.5, c=MUTED), "", P("Approved QA (name, date, signature)", s=7.5, c=MUTED)],
                 ["", "", ""]], colWidths=[W / 2 - 5 * mm, 10 * mm, W / 2 - 5 * mm], rowHeights=[None, 11 * mm])
    sig.setStyle(TableStyle([("LINEBELOW", (0, 1), (0, 1), 0.6, INK), ("LINEBELOW", (2, 1), (2, 1), 0.6, INK),
                             ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    S += [KeepTogether([sig])]
    doc.build(S)
    return ok


def create_report(gmsax_path, type_key, extra, settings=None, lamp_types=None):
    """Kompletter Ablauf: lesen, Nr. vergeben, PDF erzeugen, Messdatei archivieren. Gibt (pdf_pfad, ok) zurück."""
    if settings is None or lamp_types is None:
        settings, lamp_types = load_config()
    lt = lamp_types[type_key]
    d = read_gmsax(gmsax_path)
    report_no = next_report_no(settings)
    serial = extra.get("serial") or d["serial"]
    name = settings.get("dateiname_format", "{nr} {typ} SN{serial}").format(nr=report_no, typ=lt["name"], serial=serial or "-")
    out_dir = settings["ausgabe_ordner"]
    pdf = os.path.join(out_dir, safe_name(name) + ".pdf")
    ok = build_pdf(d, lt, settings, pdf, report_no, extra)
    if settings.get("messdatei_archivieren", True):
        arch = os.path.join(out_dir, "Messdaten")
        os.makedirs(arch, exist_ok=True)
        shutil.copy2(gmsax_path, os.path.join(arch, safe_name(report_no) + ".gmsax"))
    return pdf, ok


if __name__ == "__main__":
    s, l = load_config()
    if len(sys.argv) > 3:
        d = read_gmsax(sys.argv[1]); print(build_pdf(d, l[sys.argv[2]], s, sys.argv[3], "TEST-0001", {}))
    else:
        print(create_report(sys.argv[1], sys.argv[2], {}, s, l))
