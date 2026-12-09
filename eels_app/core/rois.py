"""Benannte ROIs (Rechtecke) mit Ergebnissen je Modell.

Arbeitsablauf: ROI anlegen/auswaehlen -> Modell waehlen -> Analyse. Jede ROI
ist ein JSON-faehiges Dict in ``session.rois`` und wird mit der Session
gespeichert::

    {"name": "Pore 1", "x0": 3, "y0": 2, "x1": 9, "y1": 6,   # inklusive
     "color": "#d62728", "created": "...",
     "results": {"<Modell>": {<Ergebnis des Mittelspektrum-Fits>}}}

Ein Ergebnis gehoert immer zum Paar ROI x Modell; ein neuer Fit desselben
Paares ersetzt das alte Ergebnis, andere Modelle bleiben erhalten. So laesst
sich eine ROI mit mehreren Modellen auswerten und mehrere ROIs vergleichen.
"""

from __future__ import annotations

import datetime as _dt
from typing import Any, Dict, List, Optional, Tuple

from .session import EELSSession

# Gut unterscheidbare Farben fuer die Navigator-Anzeige (tab10 ohne Grau).
PALETTE = ("#d62728", "#1f77b4", "#2ca02c", "#ff7f0e", "#9467bd",
           "#8c564b", "#e377c2", "#17becf", "#bcbd22")


def _now() -> str:
    return _dt.datetime.now().isoformat(timespec="seconds")


def rois(session: EELSSession) -> List[Dict[str, Any]]:
    """Liste der ROIs (legt sie bei alten Sessions an)."""
    if not isinstance(getattr(session, "rois", None), list):
        session.rois = []
    return session.rois


def names(session: EELSSession) -> List[str]:
    return [r["name"] for r in rois(session)]


def get(session: EELSSession, name: str) -> Dict[str, Any]:
    for r in rois(session):
        if r["name"] == name:
            return r
    raise KeyError(f"ROI '{name}' existiert nicht.")


def nav_shape(session: EELSSession) -> Optional[Tuple[int, int]]:
    """(nx, ny) des High-Loss-Spektrenbilds oder None."""
    sig = getattr(session, "signal_hl", None)
    if sig is None:
        return None
    shp = tuple(int(s) for s in sig.axes_manager.navigation_shape)
    if len(shp) == 1:
        return shp[0], 1
    if len(shp) >= 2:
        return shp[0], shp[1]
    return None


def clamp_rect(session: EELSSession, x0, y0, x1, y1) -> Tuple[int, int, int, int]:
    """Gezogenes Rechteck -> inklusive Pixel-Ecken im SI (sortiert, geklemmt)."""
    a, b = sorted((int(round(x0)), int(round(x1))))
    c, d = sorted((int(round(y0)), int(round(y1))))
    shp = nav_shape(session)
    if shp is not None:
        nx, ny = shp
        a, b = max(0, min(a, nx - 1)), max(0, min(b, nx - 1))
        c, d = max(0, min(c, ny - 1)), max(0, min(d, ny - 1))
    return a, c, b, d


def rect(roi: Dict[str, Any]) -> Tuple[int, int, int, int]:
    """``(x0, y0, x1, y1)`` inklusive."""
    return int(roi["x0"]), int(roi["y0"]), int(roi["x1"]), int(roi["y1"])


def n_pixels(roi: Dict[str, Any]) -> int:
    x0, y0, x1, y1 = rect(roi)
    return (x1 - x0 + 1) * (y1 - y0 + 1)


def label(roi: Dict[str, Any]) -> str:
    x0, y0, x1, y1 = rect(roi)
    return f"x {x0}-{x1}, y {y0}-{y1}"


def unique_name(session: EELSSession, base: str) -> str:
    base = (base or "ROI").strip() or "ROI"
    existing = set(names(session))
    if base not in existing:
        return base
    i = 2
    while f"{base} ({i})" in existing:
        i += 1
    return f"{base} ({i})"


def suggest_name(session: EELSSession) -> str:
    i = len(rois(session)) + 1
    while f"ROI {i}" in names(session):
        i += 1
    return f"ROI {i}"


def add(session: EELSSession, name: str, x0, y0, x1, y1) -> Dict[str, Any]:
    """Neue ROI aus einem gezogenen Rechteck anlegen (Name wird eindeutig)."""
    a, c, b, d = clamp_rect(session, x0, y0, x1, y1)
    used = {r.get("color") for r in rois(session)}
    color = next((p for p in PALETTE if p not in used),
                 PALETTE[len(rois(session)) % len(PALETTE)])
    roi = {"name": unique_name(session, name), "x0": a, "y0": c, "x1": b,
           "y1": d, "color": color, "created": _now(), "results": {}}
    rois(session).append(roi)
    session.record("roi_define", f"ROI defined: {roi['name']}",
                   roi=roi["name"], region=label(roi), pixels=n_pixels(roi))
    return roi


def rename(session: EELSSession, old: str, new: str) -> Dict[str, Any]:
    new = (new or "").strip()
    if not new:
        raise ValueError("Leerer Name.")
    roi = get(session, old)
    if new != old and new in names(session):
        raise ValueError(f"ROI '{new}' existiert bereits.")
    roi["name"] = new
    return roi


def remove(session: EELSSession, name: str) -> None:
    roi = get(session, name)
    rois(session).remove(roi)


def migrate_legacy(session: EELSSession) -> Optional[Dict[str, Any]]:
    """Alte Sessions: die einzelne ROI-Karte (``roi_location``) als 'ROI 1'."""
    if rois(session):
        return None
    loc = getattr(session, "roi_location", None)
    if getattr(session, "roi_session", None) is None or not loc or len(loc) != 4:
        return None
    a, c, b, d = (int(v) for v in loc)   # (a,c,b,d), b/d exklusiv
    roi = {"name": "ROI 1", "x0": a, "y0": c, "x1": b - 1, "y1": d - 1,
           "color": PALETTE[0], "created": _now(), "results": {},
           "legacy_map": True}
    rois(session).append(roi)
    return roi


# ----------------------------------------------------------------------
# Analyse: Mittelspektrum-Fit je ROI x Modell
# ----------------------------------------------------------------------
def _settings_fingerprint(session: EELSSession, model_name: str):
    """(Fingerabdruck der Modell-Einstellungen, Vorlagen-Name oder None)."""
    from . import model_template as mt
    try:
        p = session.get_model_instance(model_name).quant_params or {}
    except KeyError:
        return None, None
    tpl = (p.get("template") or {}).get("name")
    try:
        return mt.fingerprint(mt.extract_settings(p)), tpl
    except Exception:  # noqa: BLE001
        return None, tpl


def fit_spectrum(session: EELSSession, roi_name: str, model_name: str,
                 cfg: Dict[str, Any]):
    """Mittelspektrum der ROI mit den Einstellungen ``cfg`` des Modells fitten.

    ``cfg`` wie ``QuantTab.quant_config(model_name)``. Der Fit laeuft immer auf
    den aufsummierten ROHdaten; ist das Modell als Karte gefittet, wird die
    Karte im selben ROI gegengeprueft. Das Ergebnis wird an der ROI unter dem
    Modellnamen abgelegt und zurueckgegeben, zusammen mit den Kurven fuer die
    Anzeige: ``(result, hl_mean, model_signal, background_or_None)``.
    """
    from . import quantification as q

    roi = get(session, roi_name)
    x0, y0, x1, y1 = rect(roi)
    comp, comp_std, hl, mdl, bg = q.fit_roi(
        session, x0, y0, x1, y1,
        elements=cfg["elements"], gos=cfg["gos"],
        fit_ranges=cfg.get("fit_ranges") or None,
        fine_structure=cfg.get("fine_structure", False),
        use_low_loss=cfg.get("use_low_loss", True),
        exclude=cfg.get("exclude"), k_factors=cfg.get("k_factors"),
        method=cfg.get("method", "smart"),
        beam_energy=cfg.get("beam_energy"),
        convergence_angle=cfg.get("convergence_angle"),
        collection_angle=cfg.get("collection_angle"),
        free_edge_onsets=cfg.get("free_edge_onsets"),
        reference=cfg.get("reference"), with_background=True)
    check = None
    try:
        check = q.compare_roi_fit_with_map(
            comp, comp_std, q.roi_map_composition(
                session, model_name, x0, y0, x1, y1,
                exclude=cfg.get("exclude"), k_factors=cfg.get("k_factors")))
    except Exception:  # noqa: BLE001 - Gegenprobe ist optional
        check = None
    fp, tpl = _settings_fingerprint(session, model_name)
    result = {
        "kind": "spectrum",
        "at": {k: float(v) for k, v in comp.items()},
        "sigma": {k: float(v) for k, v in comp_std.items()},
        "data": "raw",
        "elements": list(cfg["elements"]),
        "excluded": list(cfg.get("exclude") or []),
        "calibrated": bool(cfg.get("k_factors")),
        "fingerprint": fp,
        "template": tpl,
        "time": _now(),
        "n_pixels": n_pixels(roi),
        "map_check": ({"source": check["map"]["source"],
                       "at": check["map"]["at"],
                       "delta": check["delta"],
                       "flagged": check["flagged"]} if check else None),
    }
    roi.setdefault("results", {})[model_name] = result
    session.record("roi_result", f"ROI '{roi['name']}' fitted with model "
                   f"'{model_name}'", roi=roi["name"], model=model_name,
                   region=label(roi), at_percent=result["at"],
                   at_percent_sigma=result["sigma"], fingerprint=fp,
                   template=tpl, map_check=result["map_check"])
    return result, hl, mdl, bg


# ----------------------------------------------------------------------
# Tabelle / Export
# ----------------------------------------------------------------------
def result_rows(session: EELSSession) -> Tuple[List[str], List[Dict[str, Any]]]:
    """``(elemente, zeilen)`` fuer die Ergebnistabelle (ROI x Modell).

    Elemente in stabiler Reihenfolge (erstes Auftreten). Jede Zeile:
    ``{"roi", "model", "model_exists", "result", "color"}``.
    """
    elements: List[str] = []
    rows: List[Dict[str, Any]] = []
    existing = set(session.model_names())
    for roi in rois(session):
        for model_name, res in (roi.get("results") or {}).items():
            for el in res.get("at", {}):
                if el not in elements:
                    elements.append(el)
            rows.append({"roi": roi["name"], "model": model_name,
                         "model_exists": model_name in existing,
                         "result": res, "color": roi.get("color")})
    return elements, rows


def write_csv(session: EELSSession, path: str) -> int:
    """Ergebnistabelle als CSV (Semikolon, deutsches Excel-freundlich)."""
    import csv

    elements, rows = result_rows(session)
    header = (["ROI", "Region", "Pixel", "Modell", "Daten"]
              + [f"{el} at%" for el in elements]
              + [f"{el} sigma" for el in elements]
              + ["Karte Quelle"] + [f"{el} Karte-Fit" for el in elements]
              + ["Abweichung", "Fingerabdruck", "Vorlage", "Zeit"])
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(header)
        for row in rows:
            res = row["result"]
            roi = get(session, row["roi"])
            chk = res.get("map_check") or {}
            w.writerow(
                [row["roi"], label(roi), n_pixels(roi), row["model"],
                 "Roh-Summe"]
                + [_fmt(res.get("at", {}).get(el)) for el in elements]
                + [_fmt(res.get("sigma", {}).get(el)) for el in elements]
                + [chk.get("source", "")]
                + [_fmt((chk.get("delta") or {}).get(el)) for el in elements]
                + [", ".join(chk.get("flagged") or []),
                   res.get("fingerprint") or "", res.get("template") or "",
                   res.get("time", "")])
    return len(rows)


def _fmt(v) -> str:
    return "" if v is None else f"{float(v):.3f}".replace(".", ",")
