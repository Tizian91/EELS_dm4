"""Festgehaltene Netto-Kanten (ELNES) als Session-Objekte.

Eine Netto-Kante wird im ROI-Reiter zunaechst nur als VORSCHAU berechnet
(:func:`rois.net_edge`). Erst „Festhalten" uebernimmt sie in
``session.elnes`` - eine Liste von Eintraegen mit Kurven und den
Einstellungen, mit denen sie entstanden sind. Gespeichert wird die Liste als
``elnes.json`` im Session-Ordner (Kurven als Zahlenlisten).

Ein Eintrag ist eindeutig durch ROI, Modell, Element, Methode und (bei
Vorkanten-Power-Law) das Fenster relativ zum Onset; erneutes Festhalten
derselben Kombination ersetzt den alten Eintrag (Name bleibt).
"""

from __future__ import annotations

import datetime as _dt
import json
import os
from typing import Any, Dict, List, Optional

import numpy as np

from .session import EELSSession

ELNES_FILE = "elnes.json"
CURVE_KEYS = ("energy", "net", "data", "subtracted", "background")
# Normierfenster (eV relativ zum Onset) je Element. Standard: hinter der
# Feinstruktur. Mo-M4,5 ist eine verzoegerte Kante (Maximum ~40 eV nach dem
# Onset, C-K bei 284 eV) - dort die ganze Kante bis vor C-K.
DEFAULT_NORM_WINDOW = [30.0, 50.0]
DEFAULT_NORM_WINDOWS = {"Mo": [0.0, 50.0]}


def default_norm_window(element: Optional[str]) -> List[float]:
    return list(DEFAULT_NORM_WINDOWS.get(element or "", DEFAULT_NORM_WINDOW))


def window_for(e: Dict[str, Any], norm) -> Optional[List[float]]:
    """Normierfenster fuer Eintrag ``e``: ``norm`` = None (keine Normierung),
    ein Fenster fuer alle oder ein Dict ``{element: fenster}``."""
    if not norm:
        return None
    if isinstance(norm, dict):
        w = norm.get(e.get("element"))
        return list(w) if w else default_norm_window(e.get("element"))
    return list(norm)


METHOD_LABELS = {"model": "Modell (voll − Element)",
                 "preedge": "Vorkanten-Power-Law"}


def entries(session: EELSSession) -> List[Dict[str, Any]]:
    if not isinstance(getattr(session, "elnes", None), list):
        session.elnes = []
    return session.elnes


def _now() -> str:
    return _dt.datetime.now().strftime("%Y-%m-%d %H:%M")


def _offsets_key(e: Dict[str, Any]):
    off = e.get("preedge_offsets") if e.get("method") == "preedge" else None
    if not off:
        return None
    return tuple(round(float(v), 2) for v in off)


def key(e: Dict[str, Any]):
    return (e.get("roi"), e.get("model"), e.get("element"), e.get("method"),
            _offsets_key(e))


def method_text(e: Dict[str, Any]) -> str:
    txt = METHOD_LABELS.get(e.get("method"), str(e.get("method")))
    if e.get("method") == "preedge":
        off = e.get("preedge_offsets") or [-30.0, -3.0]
        txt += f" (Onset {float(off[0]):+g} … {float(off[1]):+g} eV)"
    return txt


def auto_label(e: Dict[str, Any]) -> str:
    tag = "Vorkante" if e.get("method") == "preedge" else "Modell"
    src = " · PCA" if e.get("source") == "pca" else ""
    return f"{e.get('element')} · {e.get('roi')} · {e.get('model')}{src} · {tag}"


def _new_id(session: EELSSession) -> str:
    used = {e.get("id") for e in entries(session)}
    i = 1
    while f"e{i}" in used:
        i += 1
    return f"e{i}"


def hold(session: EELSSession, curve: Dict[str, Any]) -> Dict[str, Any]:
    """Vorschau-Kurve (Ergebnis von :func:`rois.net_edge`) festhalten.

    Gleiche Kombination (s. :func:`key`) -> ersetzt den Eintrag (Id, Name und
    Sichtbarkeit bleiben). Rueckgabe: der gespeicherte Eintrag."""
    e = {k: v for k, v in curve.items()
         if k not in CURVE_KEYS and not str(k).startswith("_")}
    for k in CURVE_KEYS:
        v = curve.get(k)
        e[k] = None if v is None else np.asarray(v, dtype=float).copy()
    e["held"] = _now()
    lst = entries(session)
    for i, old in enumerate(lst):
        if key(old) == key(e):
            e["id"] = old.get("id")
            e["label"] = old.get("label") or auto_label(e)
            e["visible"] = old.get("visible", True)
            lst[i] = e
            break
    else:
        e["id"] = _new_id(session)
        e["label"] = auto_label(e)
        e["visible"] = True
        lst.append(e)
    session.record("elnes_hold", f"Net {e['element']} edge of ROI "
                   f"'{e['roi']}' kept for evaluation", roi=e.get("roi"),
                   model=e.get("model"), element=e.get("element"),
                   method=method_text(e), data_source=(
                       "PCA-denoised" if e.get("source") == "pca" else "raw"),
                   pixels=e.get("n_pixels"), selection=e.get("selection"),
                   snr=None if e.get("snr") is None else round(float(e["snr"]), 1),
                   fingerprint=e.get("fingerprint"),
                   recipe=(e.get("recipe") or {}).get("name"),
                   recipe_fingerprint=(e.get("recipe") or {}).get("fingerprint"),
                   recipe_deviations="; ".join(e.get("recipe_diff") or []) or None)
    return e


def get(session: EELSSession, eid: str) -> Optional[Dict[str, Any]]:
    for e in entries(session):
        if e.get("id") == eid:
            return e
    return None


def remove(session: EELSSession, eid: str) -> None:
    session.elnes = [e for e in entries(session) if e.get("id") != eid]


def is_stale(session: EELSSession, e: Dict[str, Any]) -> Optional[bool]:
    """True, wenn sich die Modell-Einstellungen seit dem Festhalten geaendert
    haben (Fingerabdruck); None = nicht pruefbar (Modell geloescht o. ae.)."""
    from .rois import _settings_fingerprint
    if e.get("model") not in session.model_names():
        return None
    fp, _ = _settings_fingerprint(session, e["model"])
    if not fp or not e.get("fingerprint"):
        return None
    return fp != e["fingerprint"]


def normalized(e: Dict[str, Any], window: Optional[List[float]] = None,
               key_: str = "net") -> Optional[np.ndarray]:
    """Kurve ``key_`` geteilt durch die Flaeche der Netto-Kante im Fenster
    ``window`` (eV relativ zum Onset, z. B. (30, 50)). ``None`` -> roh."""
    y = e.get(key_)
    if y is None:
        return None
    y = np.asarray(y, dtype=float)
    if not window:
        return y
    x = np.asarray(e["energy"], dtype=float)
    lo, hi = sorted(float(v) for v in window)
    onset = float(e.get("onset") or 0.0)
    sel = (x >= onset + lo) & (x <= onset + hi)
    net = np.asarray(e["net"], dtype=float)
    ok = sel & np.isfinite(net)
    if ok.sum() < 2:
        raise ValueError(f"Normierfenster Onset+{lo:g}…{hi:g} eV liegt "
                         f"nicht im Spektrum ({e.get('label')}).")
    trap = getattr(np, "trapezoid", None) or np.trapz
    area = float(trap(net[ok], x[ok]))
    if not np.isfinite(area) or area == 0:
        raise ValueError(f"Fläche im Normierfenster ist 0 ({e.get('label')}).")
    return y / area


# ----------------------------------------------------------------------
# Export
# ----------------------------------------------------------------------
SUB_CURVES = (("data", "Daten"), ("subtracted", "abgezogen"),
              ("background", "Untergrund"))


def write_csv(items: List[Dict[str, Any]], path: str,
              norm_window: Optional[List[float]] = None,
              with_sub: bool = False) -> int:
    """Netto-Kanten als CSV (Semikolon, deutsches Komma). Je Eintrag eine
    Energie- und eine Netto-Spalte (Energieachsen koennen sich
    unterscheiden); darueber Kopfzeilen mit den Einstellungen.

    ``with_sub``: zusaetzlich Daten, abgezogene Kurve und Untergrund je
    Eintrag (soweit vorhanden), mit demselben Normierfaktor wie die Netto-
    Kurve - Netto = Daten − abgezogen bleibt so erhalten."""
    import csv

    cols = []      # je Eintrag: (x, [(titel, y), ...])
    for e in items:
        win = window_for(e, norm_window)
        ys = [(f"Netto · {e.get('label', '')}", normalized(e, win))]
        if with_sub:
            ys += [(f"{lbl} · {e.get('label', '')}", normalized(e, win, k))
                   for k, lbl in SUB_CURVES if e.get(k) is not None]
        cols.append((np.asarray(e["energy"], dtype=float), ys))
    n = max((len(x) for x, _ in cols), default=0)
    widths = [1 + len(ys) for _, ys in cols]
    meta_rows = [
        ("Name", [e.get("label", "") for e in items]),
        ("ROI", [e.get("roi", "") for e in items]),
        ("Modell", [e.get("model", "") for e in items]),
        ("Element", [e.get("element", "") for e in items]),
        ("Methode", [method_text(e) for e in items]),
        ("Fit-Signal", ["PCA" if e.get("source") == "pca" else "Roh"
                        for e in items]),
        ("Auswahl", [e.get("selection") or "" for e in items]),
        ("Pixel", [str(e.get("n_pixels", "")) for e in items]),
        ("S/N", [_fmt(e.get("snr")) for e in items]),
        ("Onset (eV)", [_fmt(e.get("onset")) for e in items]),
        ("Normierung", [_norm_text(window_for(e, norm_window)) for e in items]),
        ("Festgehalten", [e.get("held", "") for e in items]),
        ("Kurven", [", ".join(t.split(" · ")[0] for t, _ in ys)
                    for _, ys in cols]),
        ("Rezept", [(e.get("recipe") or {}).get("name", "") for e in items]),
        ("Rezept-Fingerabdruck", [(e.get("recipe") or {}).get("fingerprint", "")
                                  for e in items]),
        ("Rezept-Status", [_recipe_text(e, window_for(e, norm_window))
                           for e in items]),
    ]
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        for name, vals in meta_rows:
            row = []
            for v, wd in zip(vals, widths):
                row += [name, v] + [""] * (wd - 2)
            w.writerow(row)
        w.writerow(sum([["Energie (eV)"] + [t for t, _ in ys]
                        for _, ys in cols], []))
        for i in range(n):
            row = []
            for (x, ys), wd in zip(cols, widths):
                if i < len(x):
                    row += [_fmt(x[i])] + [_fmt(y[i]) for _, y in ys]
                else:
                    row += [""] * wd
            w.writerow(row)
    return len(items)


def _recipe_text(e: Dict[str, Any], window) -> str:
    from .elnes_recipe import entry_status
    ok, diffs = entry_status(e, window)
    if ok is None:
        return ""
    return "entspricht Rezept" if ok else "abweichend: " + "; ".join(diffs)


def _norm_text(w) -> str:
    if not w:
        return "keine"
    lo, hi = sorted(float(v) for v in w)
    return f"Fläche Onset{lo:+g}…{hi:+g} eV"


def _fmt(v) -> str:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return ""
    return "" if not np.isfinite(v) else f"{v:.6g}".replace(".", ",")


# ----------------------------------------------------------------------
# Persistenz (elnes.json im Session-Ordner)
# ----------------------------------------------------------------------
def _jsonable(v):
    if isinstance(v, np.ndarray):
        return [None if not np.isfinite(x) else float(x) for x in v.ravel()]
    if isinstance(v, (np.floating,)):
        return float(v)
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, dict):
        return {str(k): _jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    return v


def save(session: EELSSession, path: str) -> None:
    fpath = os.path.join(path, ELNES_FILE)
    lst = entries(session)
    if not lst:
        if os.path.exists(fpath):
            os.remove(fpath)
        return
    with open(fpath, "w", encoding="utf-8") as f:
        json.dump([_jsonable({k: v for k, v in e.items()
                              if not str(k).startswith("_")}) for e in lst], f)


def load(session: EELSSession, path: str) -> None:
    session.elnes = []
    fpath = os.path.join(path, ELNES_FILE)
    if not os.path.exists(fpath):
        return
    with open(fpath, "r", encoding="utf-8") as f:
        raw = json.load(f)
    for e in raw or []:
        for k in CURVE_KEYS:
            if e.get(k) is not None:
                e[k] = np.array([np.nan if x is None else x for x in e[k]],
                                dtype=float)
        session.elnes.append(e)
