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


def n_pixels(roi: Dict[str, Any], session: Optional[EELSSession] = None) -> int:
    """Anzahl gemittelter Pixel (ohne ausgeschlossene / ausserhalb t/λ-Fenster)."""
    if session is not None:
        try:
            m, _ = pixel_mask(session, roi)
        except ValueError:
            return 0
        if m is not None:
            return int(m.sum())
    x0, y0, x1, y1 = rect(roi)
    return (x1 - x0 + 1) * (y1 - y0 + 1)


WHOLE_NAME = "Gesamte Karte"


def add_whole(session: EELSSession) -> Dict[str, Any]:
    """ROI ueber das ganze Spektrenbild (respektiert den Pixel-Ausschluss)."""
    for r in rois(session):
        if r.get("whole"):
            return r
    shp = nav_shape(session)
    if shp is None:
        raise ValueError("Kein High-Loss-Signal geladen.")
    nx, ny = shp
    roi = add(session, WHOLE_NAME, 0, 0, nx - 1, ny - 1)
    roi["whole"] = True
    roi["color"] = "#7f7f7f"
    return roi


def tl_range(session: EELSSession, roi: Dict[str, Any]):
    """t/λ-Fenster ``(lo, hi)`` der ROI oder None (kein Fenster).

    ``roi["tl_window"]``: ``{"mode": "rel", "frac": 0.15}`` = Median der
    ROI (nach Ausschluss) ± 15 %, oder ``{"mode": "abs", "lo", "hi"}``.
    """
    import numpy as np

    w = roi.get("tl_window") or None
    if not w:
        return None
    if w.get("mode") == "abs":
        return tuple(sorted((float(w["lo"]), float(w["hi"]))))
    from . import mlls
    base, _ = mlls.reference_pixel_mask(
        session, None, roi=None if roi.get("whole") else rect(roi))
    shp = nav_shape(session)
    t = mlls._tlambda_array(session, (shp[1], shp[0])) if shp else None
    if t is None:
        raise ValueError("Keine Dickenkarte (t/λ) - zuerst in der "
                         "Vorverarbeitung die Dicke bestimmen.")
    vals = t[base] if base is not None else t.ravel()
    vals = vals[np.isfinite(vals)]
    if vals.size == 0:
        raise ValueError("Keine gültigen t/λ-Werte in der ROI.")
    med = float(np.median(vals))
    frac = abs(float(w.get("frac", 0.15)))
    return med * (1.0 - frac), med * (1.0 + frac)


def pixel_mask(session: EELSSession, roi: Dict[str, Any]):
    """``(maske, info)`` der gemittelten Pixel im vollen Kartengitter.

    Maske = Rechteck (bzw. ganze Karte) ∧ Pixel-Ausschluss ∧ t/λ-Fenster;
    ``None`` bei SI ohne 2D-Navigation. ``info``: ``n_pixels``, ``n_rect``
    (Pixel des Rechtecks), ``tl_range``, ``t_lambda`` (Mittel), ``text``.
    Wirft ValueError, wenn keine Pixel uebrig bleiben oder die Dicke fehlt.
    """
    from . import mlls

    rng = tl_range(session, roi)
    m, st = mlls.reference_pixel_mask(
        session, rng, roi=None if roi.get("whole") else rect(roi))
    if m is None:
        return None, {"n_pixels": None, "n_rect": None, "tl_range": None,
                      "t_lambda": None, "text": ""}
    if roi.get("whole"):
        n_rect = int(m.size)
    else:
        x0, y0, x1, y1 = rect(roi)
        n_rect = (x1 - x0 + 1) * (y1 - y0 + 1)
    n = int(m.sum())
    parts = []
    if rng is not None:
        w = roi.get("tl_window") or {}
        if w.get("mode") == "rel":
            parts.append(f"t/λ Median ± {100 * abs(float(w.get('frac', 0))):.0f} % "
                         f"({rng[0]:.2f}–{rng[1]:.2f})")
        else:
            parts.append(f"t/λ {rng[0]:.2f}–{rng[1]:.2f}")
    if n < n_rect:
        parts.append(f"{n} von {n_rect} px")
    return m, {"n_pixels": n, "n_rect": n_rect, "tl_range": rng,
               "t_lambda": st.get("t_lambda"), "text": ", ".join(parts)}


def mask_for(session: EELSSession, roi: Dict[str, Any]):
    """Maske fuer die Mittelung: ``"roi"`` (reines Rechteck) oder Bool-Maske/None.

    Ein Rechteck ohne ausgeschlossene Pixel und ohne t/λ-Fenster bleibt beim
    schnellen Rechteck-Pfad (``"roi"``). Sonst die volle Maske aus
    :func:`pixel_mask` (bei „Gesamte Karte“ ohne Einschraenkung: None = alle).
    """
    m, info = pixel_mask(session, roi)
    if m is None:
        return None if roi.get("whole") else "roi"
    if info["n_pixels"] == info["n_rect"]:
        return None if roi.get("whole") else "roi"
    return m


def dropped_pixels(session: EELSSession, roi: Dict[str, Any]):
    """Bool-Gitter (Zeilen, Spalten): Pixel der ROI, die NICHT gemittelt werden.

    Fuer die Navigator-Anzeige; None, wenn nichts wegfaellt.
    """
    import numpy as np

    try:
        m = mask_for(session, roi)
    except ValueError:
        return None
    if m is None or isinstance(m, str):
        return None
    if roi.get("whole"):
        return ~m
    x0, y0, x1, y1 = rect(roi)
    inside = np.zeros_like(m)
    inside[y0:y1 + 1, x0:x1 + 1] = True
    return inside & ~m


def map_keep_mask(session: EELSSession, roi_name: str, shape, loc):
    """Maske (True = zeigen/mitteln) fuer eine Pixelkarte der ROI.

    Pixelkarten werden ueber das ganze Rechteck gefittet; Pixel ausserhalb des
    t/λ-Fensters oder ausgeschlossene werden nur ausgeblendet. ``loc`` =
    (a, c, b, d) der Karte im vollen SI. None = alles zeigen.
    """
    import numpy as np

    try:
        m = mask_for(session, get(session, roi_name))
    except (KeyError, ValueError):
        m = None
    if m is None or isinstance(m, str):
        from . import exclusion as exc
        return exc.keep_mask(session, shape, loc=loc)
    a, c, b, d = (int(v) for v in loc)
    crop = np.asarray(m[c:d, a:b], dtype=bool)
    return crop if crop.shape == tuple(shape) else None


THICKNESS_SOURCES = (("thickness_tlambda", "t/λ"), ("thickness_t", "t [nm]"))


def _image_axes(sig):
    """(x-Achse, y-Achse) einer 2D-Karte (Signal- oder Navigationsachsen,
    Dickenkarten sind BaseSignal mit 2D-Navigation) oder None."""
    try:
        am = sig.axes_manager
        if len(am.signal_axes) == 2:
            return tuple(am.signal_axes)
        if len(am.navigation_axes) == 2 and len(am.signal_axes) == 0:
            return tuple(am.navigation_axes)
    except Exception:  # noqa: BLE001
        pass
    return None


def roi_loc(session: EELSSession, roi_name: str):
    """``(a, c, b, d)`` des ROI-Rechtecks im vollen SI (Spalten a..b-1,
    Zeilen c..d-1; „Gesamte Karte“ = ganzes SI) - wie Pixelkarten-``loc``."""
    r = get(session, roi_name)
    if r.get("whole"):
        return _whole_loc(session)
    x0, y0, x1, y1 = rect(r)
    return (x0, y0, x1 + 1, y1 + 1)


def thickness_maps(session: EELSSession, roi_name: Optional[str] = None,
                   loc=None) -> Dict[str, Any]:
    """Dickenkarten (``t/λ`` und ``t [nm]``, soweit bestimmt) zugeschnitten auf
    ``loc`` bzw. das Rechteck der ROI ``roi_name``: ``{Label: Signal2D}``.

    Die Achsen behalten die Kalibrierung der Vollkarte, der Ursprung liegt
    wie bei ROI-Pixelkarten (HyperSpy ``inav``) an der Position in der
    Vollkarte. Leeres Dict, wenn keine Dicke bestimmt ist."""
    import numpy as np
    import hyperspy.api as hs

    if loc is None:
        loc = roi_loc(session, roi_name)
    if loc is None:
        return {}
    a, c, b, d = (int(v) for v in loc)
    out: Dict[str, Any] = {}
    for attr, label in THICKNESS_SOURCES:
        sig = getattr(session, attr, None)
        if sig is None:
            continue
        arr = np.asarray(getattr(sig, "data", sig), dtype=float)
        if arr.ndim != 2:
            continue
        crop = arr[c:d, a:b]
        if crop.size == 0:
            continue
        s2 = hs.signals.Signal2D(crop.copy())
        src = _image_axes(sig)
        if src is not None:
            for ax, sa, start in zip(s2.axes_manager.signal_axes, src, (a, c)):
                ax.name = sa.name
                ax.units = sa.units
                ax.scale = float(sa.scale)
                ax.offset = float(sa.offset) + start * float(sa.scale)
        s2.metadata.General.title = label
        out[label] = s2
    return out


def set_tl_window(session: EELSSession, roi_name: str, window) -> Dict[str, Any]:
    """t/λ-Fenster setzen (None = aus); prueft, dass Pixel uebrig bleiben."""
    roi = get(session, roi_name)
    old = roi.get("tl_window")
    roi["tl_window"] = dict(window) if window else None
    try:
        _, info = pixel_mask(session, roi)
    except ValueError:
        roi["tl_window"] = old
        raise
    session.record("roi_tl_window", f"t/λ window of ROI '{roi['name']}'",
                   roi=roi["name"], window=roi["tl_window"],
                   selection=info.get("text"), pixels=info.get("n_pixels"))
    return info


def selection_text(session: EELSSession, roi: Dict[str, Any]) -> str:
    """Kurztext der Pixelauswahl (t/λ-Fenster, n von N px) oder ''."""
    try:
        return pixel_mask(session, roi)[1]["text"]
    except ValueError as exc:
        return f"⚠ {exc}"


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
    # Festgehaltene Netto-Kanten mitziehen (automatische Namen anpassen).
    from . import elnes as _elnes
    for e in _elnes.entries(session):
        if e.get("roi") == old:
            auto = e.get("label") == _elnes.auto_label(e)
            e["roi"] = new
            if auto:
                e["label"] = _elnes.auto_label(e)
    from . import combos as _combos
    _combos.rename_roi(session, old, new)
    from . import ratios as _ratios
    _ratios.rename_roi(session, old, new)
    return roi


def remove(session: EELSSession, name: str) -> None:
    roi = get(session, name)
    for entry in (roi.get("maps") or {}).values():
        map_sessions(session).pop(entry.get("id"), None)
    rois(session).remove(roi)


# ----------------------------------------------------------------------
# Pixelkarten je ROI x Modell
# ----------------------------------------------------------------------
LEGACY_MAP_MODEL = "ROI-Karte (alt)"   # Platzhalter-Modellname


def map_sessions(session: EELSSession) -> Dict[str, Any]:
    """Live-Kartensessions ``{id: EELSSession}`` (persistiert in roi_maps/<id>/)."""
    if not isinstance(getattr(session, "roi_maps", None), dict):
        session.roi_maps = {}
    return session.roi_maps


def _new_map_id(session: EELSSession) -> str:
    used = set(map_sessions(session))
    for r in rois(session):
        used |= {e.get("id") for e in (r.get("maps") or {}).values()}
    i = 1
    while f"m{i}" in used:
        i += 1
    return f"m{i}"


def store_map(session: EELSSession, roi_name: str, model_name: str,
              map_session: Any, loc, record: bool = True,
              cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Pixelkarte der ROI fuer ``model_name`` ablegen (ersetzt nur dieses Paar).

    ``cfg``: Fit-Einstellungen der Pixelkarte (fuer die Gegenprobe gespeichert).
    """
    roi = get(session, roi_name)
    maps = roi.setdefault("maps", {})
    old = maps.get(model_name)
    mid = old["id"] if old and old.get("id") else _new_map_id(session)
    fp, tpl = _settings_fingerprint(session, model_name)
    entry = {"id": mid, "loc": [int(v) for v in loc], "time": _now(),
             "fingerprint": fp, "template": tpl}
    if cfg is not None:
        from . import quantification as q
        try:
            entry["fit_settings"] = q.fit_settings_canonical(cfg)
            entry["source"] = "pca" if cfg.get("source") == "pca" else "raw"
        except Exception:  # noqa: BLE001
            pass
    maps[model_name] = entry
    map_sessions(session)[mid] = map_session
    if record:
        session.record("roi_map", f"Pixel map of ROI '{roi['name']}'",
                       roi=roi["name"], model=model_name, region=label(roi),
                       pixels=n_pixels(roi), fingerprint=fp, template=tpl)
    return entry


def whole_fit_time(session: EELSSession, model_name: str) -> Optional[str]:
    """Zeit des letzten Ganzkarten-Fits von ``model_name`` (Protokoll) oder None."""
    for e in reversed(getattr(session, "processing", None) or []):
        if e.get("model") != model_name:
            continue
        if e.get("step") not in ("fit_map", "fit_explicit"):
            continue
        if (e.get("params") or {}).get("whole_map") is False:
            continue
        return e.get("time")
    return None


def whole_fitted_models(session: EELSSession) -> List[str]:
    """Modelle mit Live-Modell UND Ganzkarten-Fit (bzw. berechneten Karten)."""
    out = []
    for name in session.model_names():
        mi = session.get_model_instance(name)
        if getattr(mi, "model", None) is None:
            continue
        if whole_fit_time(session, name) or mi.maps:
            out.append(name)
    return out


def whole_map_session(session: EELSSession, model_name: str):
    """Sicht auf den Ganzkarten-Fit von ``model_name`` als Kartensession.

    Eine leichte EELSSession, die NUR verweist (gleiches HL-Signal, gleiches
    Live-Modell - nichts wird kopiert oder neu gefittet). So zeigt die ROI
    „Gesamte Karte“ den Fit des Quant-Reiters wie eine Pixelkarte an. Wird nie
    in ``roi_maps`` abgelegt/gespeichert. None ohne Ganzkarten-Fit."""
    if model_name not in whole_fitted_models(session):
        return None
    src = session.get_model_instance(model_name)
    view = EELSSession(f"Ganze Karte · {model_name}")
    view.signal_hl = (session.signal_hl_pca
                      if getattr(src, "source_signal", "raw") == "pca"
                      and getattr(session, "signal_hl_pca", None) is not None
                      else session.signal_hl)
    mi = view.add_model(model_name)
    mi.model = src.model
    mi.elements = list(src.elements or [])
    mi.fit_only_elements = list(src.fit_only_elements or [])
    mi.quant_params = dict(src.quant_params or {})
    mi.source_signal = getattr(src, "source_signal", "raw")
    view._is_whole_view = True
    return view


def ensure_whole(session: EELSSession) -> Optional[Dict[str, Any]]:
    """ROI „Gesamte Karte“ anlegen, sobald ein Modell ueber die ganze Karte
    gefittet ist (damit dessen Fit im ROI-Reiter erscheint). Rueckgabe: die
    NEU angelegte ROI, sonst None."""
    if any(r.get("whole") for r in rois(session)):
        return None
    if not getattr(session, "has_hl", False) or not whole_fitted_models(session):
        return None
    return add_whole(session)


def _whole_loc(session: EELSSession):
    shp = nav_shape(session)
    if shp is None:
        return None
    nx, ny = shp
    return (0, 0, nx, ny)


def _virtual_entry(session: EELSSession, roi: Dict[str, Any], model_name: str):
    """Kartenverweis „Gesamte Karte × Modell“ auf den Ganzkarten-Fit."""
    loc = _whole_loc(session)
    if loc is None:
        return None
    fp, tpl = _settings_fingerprint(session, model_name)
    mi = session.get_model_instance(model_name)
    return {"id": None, "virtual": True, "loc": list(loc),
            "time": whole_fit_time(session, model_name),
            "fingerprint": fp, "template": tpl,
            "source": "pca" if getattr(mi, "source_signal", "raw") == "pca"
            else "raw"}


def map_entries(session: EELSSession,
                include_virtual: bool = True) -> List[Dict[str, Any]]:
    """Alle vorhandenen Pixelkarten: ``{roi, model, id, loc, color, ...}``.

    ``include_virtual``: fuer die ROI „Gesamte Karte“ auch Verweise auf die
    Ganzkarten-Fits der Modelle (``virtual=True``, ohne eigene Kopie), sofern
    fuer das Modell keine eigene Pixelkarte dieser ROI existiert."""
    out = []
    live = map_sessions(session)
    whole = whole_fitted_models(session) if include_virtual else []
    for r in rois(session):
        stored = {}
        for model_name, e in (r.get("maps") or {}).items():
            if e.get("id") in live:
                stored[model_name] = e
                out.append(dict(e, roi=r["name"], model=model_name,
                                color=r.get("color")))
        if r.get("whole"):
            for model_name in whole:
                if model_name in stored:
                    continue
                v = _virtual_entry(session, r, model_name)
                if v:
                    out.append(dict(v, roi=r["name"], model=model_name,
                                    color=r.get("color")))
    return out


def map_entry(session: EELSSession, roi_name: str, model_name: str):
    """Eintrag des Paares (gespeichert oder Verweis auf den Ganzkarten-Fit)."""
    for e in map_entries(session):
        if e["roi"] == roi_name and e["model"] == model_name:
            return e
    return None


def is_virtual(session: EELSSession, roi_name: str, model_name: str) -> bool:
    e = map_entry(session, roi_name, model_name)
    return bool(e and e.get("virtual"))


def get_map(session: EELSSession, roi_name: str, model_name: str):
    """``(kartensession, loc)`` des Paares oder ``(None, None)``.

    ROI „Gesamte Karte“ ohne eigene Pixelkarte: Sicht auf den Ganzkarten-Fit
    des Modells (:func:`whole_map_session`)."""
    try:
        roi = get(session, roi_name)
    except KeyError:
        return None, None
    e = (roi.get("maps") or {}).get(model_name)
    if e and e.get("id") in map_sessions(session):
        return map_sessions(session)[e["id"]], tuple(e["loc"])
    if roi.get("whole"):
        view = whole_map_session(session, model_name)
        if view is not None:
            return view, _whole_loc(session)
    return None, None


def fit_pixel_map(session: EELSSession, roi_name: str, model_name: str,
                  cfg: Dict[str, Any], progress_cb=None) -> Dict[str, Any]:
    """ROI ``roi_name`` pixelweise mit den Einstellungen ``cfg`` (Format
    ``QuantTab.quant_config``) fitten und als Pixelkarte ROI × ``model_name``
    ablegen; vorhandenes Mittelspektrum-Ergebnis gegen die neue Karte pruefen.

    Gemeinsamer Weg fuer den ROI-Reiter und die Fit-Warteschlange.
    Rueckgabe: der gespeicherte Karten-Eintrag."""
    from . import quantification as q
    if not cfg or not cfg.get("elements"):
        raise ValueError(f"Modell '{model_name}' hat keine Elemente.")
    x0, y0, x1, y1 = rect(get(session, roi_name))
    map_sess, loc = q.fit_roi_maps(
        session, x0, y0, x1, y1,
        elements=cfg["elements"], gos=cfg.get("gos", "dft"),
        fit_ranges=cfg.get("fit_ranges") or None,
        fine_structure=bool(cfg.get("fine_structure", False)),
        use_low_loss=bool(cfg.get("use_low_loss", True)),
        method=cfg.get("method", "smart"),
        beam_energy=cfg.get("beam_energy"),
        convergence_angle=cfg.get("convergence_angle"),
        collection_angle=cfg.get("collection_angle"),
        free_edge_onsets=cfg.get("free_edge_onsets"),
        progress_cb=progress_cb, reference=cfg.get("reference"),
        explicit=cfg.get("explicit"), source=cfg.get("source", "raw"),
        pre_edges_bg=bool(cfg.get("pre_edges_bg", False)))
    entry = store_map(session, roi_name, model_name, map_sess, loc, cfg=cfg)
    try:
        refresh_map_check(session, roi_name, model_name, cfg)
    except Exception:  # noqa: BLE001 - Gegenprobe ist optional
        pass
    return entry


def remove_map(session: EELSSession, roi_name: str, model_name: str) -> None:
    roi = get(session, roi_name)
    e = (roi.get("maps") or {}).pop(model_name, None)
    if e:
        map_sessions(session).pop(e.get("id"), None)


def migrate_legacy(session: EELSSession) -> Optional[Dict[str, Any]]:
    """Alte Sessions: die einzelne ROI-Karte (``roi_session``/``roi_location``).

    Vor den benannten ROIs: als „ROI 1" uebernehmen. Mit benannten ROIs (aber
    nur einer Karte je Session): der ROI mit ``map_model`` zuordnen. In beiden
    Faellen landet die Karte in den Pixelkarten je ROI x Modell.
    """
    legacy = getattr(session, "roi_session", None)
    loc = getattr(session, "roi_location", None)
    if legacy is None or not loc or len(loc) != 4:
        session.roi_session = None
        session.roi_location = None
        return None
    roi = next((r for r in rois(session)
                if r.get("map_model") or r.get("legacy_map")), None)
    if roi is None:
        a, c, b, d = (int(v) for v in loc)   # (a,c,b,d), b/d exklusiv
        roi = {"name": unique_name(session, "ROI 1"), "x0": a, "y0": c,
               "x1": b - 1, "y1": d - 1, "created": _now(), "results": {},
               "color": next((p for p in PALETTE if p not in
                              {r.get("color") for r in rois(session)}),
                             PALETTE[0])}
        rois(session).append(roi)
    model_name = roi.pop("map_model", None) or LEGACY_MAP_MODEL
    roi.pop("legacy_map", None)
    store_map(session, roi["name"], model_name, legacy, loc, record=False)
    session.roi_session = None      # erst nach erfolgreicher Uebernahme
    session.roi_location = None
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


def map_fit_settings(session: EELSSession, model_name: str):
    """Kanonische Einstellungen des letzten Karten-Fits von ``model_name``
    (aus dem Protokoll) oder None, wenn unbekannt (z. B. aeltere Sessions)."""
    for e in reversed(getattr(session, "processing", None) or []):
        if e.get("model") != model_name:
            continue
        if e.get("step") not in ("fit_map", "fit_explicit"):
            continue
        p = e.get("params") or {}
        if p.get("whole_map") is False:
            continue
        return p.get("fit_settings")
    return None


def settings_check(session: EELSSession, model_name: str,
                   cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Vergleich: Einstellungen des Mittelspektrum-Fits vs. des Karten-Fits.

    ``{"known": bool, "differences": [lesbare Namen]}``.
    """
    from . import quantification as q

    mapped = map_fit_settings(session, model_name)
    if not mapped:
        return {"known": False, "differences": []}
    now = q.fit_settings_canonical(cfg)
    return {"known": True,
            "differences": q.fit_settings_differences(now, mapped)}


def map_check(session: EELSSession, roi_name: str, model_name: str,
              cfg: Dict[str, Any], comp: Dict[str, float],
              comp_std: Dict[str, float]) -> Optional[Dict[str, Any]]:
    """Karten-Gegenprobe des Mittelspektrum-Fits ``comp`` (at%) ± ``comp_std``.

    Quelle: die Karte des Modells (ganze Karte gefittet); sonst die
    Pixelkarte ROI x Modell. ``None``, wenn es keine von beiden gibt."""
    from . import quantification as q

    roi = get(session, roi_name)
    x0, y0, x1, y1 = rect(roi)
    m = mask_for(session, roi)
    mask = None if isinstance(m, str) else m
    kind, check, settings = "map", None, None
    try:
        check = q.compare_roi_fit_with_map(
            comp, comp_std, q.roi_map_composition(
                session, model_name, x0, y0, x1, y1,
                exclude=cfg.get("exclude"), k_factors=cfg.get("k_factors"),
                mask=mask))
    except Exception:  # noqa: BLE001 - Gegenprobe ist optional
        check = None
    if check:
        settings = settings_check(session, model_name, cfg)
    else:
        map_sess, loc = get_map(session, roi_name, model_name)
        entry = (roi.get("maps") or {}).get(model_name) or {}
        if map_sess is not None:
            try:
                check = q.compare_roi_fit_with_map(
                    comp, comp_std, q.pixel_map_composition(
                        map_sess, loc, exclude=cfg.get("exclude"),
                        k_factors=cfg.get("k_factors"), mask=mask,
                        source=entry.get("source", "raw")))
            except Exception:  # noqa: BLE001
                check = None
        if check:
            kind = "pixel"
            mapped = entry.get("fit_settings")
            settings = ({"known": True, "differences": q.fit_settings_differences(
                q.fit_settings_canonical(cfg), mapped)} if mapped
                else {"known": False, "differences": []})
    if not check:
        return None
    return {"source": check["map"]["source"],
            "kind": kind,
            "at": check["map"]["at"],
            "delta": check["delta"],
            "flagged": check["flagged"],
            "settings_known": settings["known"],
            "settings_diff": settings["differences"]}


def refresh_map_check(session: EELSSession, roi_name: str, model_name: str,
                      cfg: Dict[str, Any]) -> bool:
    """Gegenprobe eines vorhandenen Mittelspektrum-Ergebnisses neu bestimmen
    (z. B. nachdem Karte oder Pixelkarte gefittet wurden). True = geaendert."""
    try:
        res = (get(session, roi_name).get("results") or {}).get(model_name)
    except KeyError:
        return False
    if not res or not res.get("at"):
        return False
    new = map_check(session, roi_name, model_name, cfg, res["at"],
                    res.get("sigma") or {})
    if new == res.get("map_check"):
        return False
    res["map_check"] = new
    return True


def fit_spectrum(session: EELSSession, roi_name: str, model_name: str,
                 cfg: Dict[str, Any]):
    """Mittelspektrum der ROI mit den Einstellungen ``cfg`` des Modells fitten.

    ``cfg`` wie ``QuantTab.quant_config(model_name)``. Der Fit laeuft auf dem
    Mittel des Fit-Signals des Modells (``cfg["source"]``: Roh/PCA); Gegenprobe
    gegen die Karte des Modells bzw. die Pixelkarte (:func:`map_check`). Das Ergebnis wird an der ROI unter dem
    Modellnamen abgelegt und zurueckgegeben, zusammen mit den Kurven fuer die
    Anzeige: ``(result, hl_mean, model_signal, background_or_None)``.
    """
    from . import quantification as q

    roi = get(session, roi_name)
    x0, y0, x1, y1 = rect(roi)
    m = mask_for(session, roi)
    extra = {} if isinstance(m, str) else {"mask": m}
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
        reference=cfg.get("reference"), with_background=True,
        explicit=cfg.get("explicit"), source=cfg.get("source", "raw"),
        pre_edges_bg=bool(cfg.get("pre_edges_bg", False)), **extra)
    check = map_check(session, roi_name, model_name, cfg, comp, comp_std)
    fp, tpl = _settings_fingerprint(session, model_name)
    result = {
        "kind": "spectrum",
        "at": {k: float(v) for k, v in comp.items()},
        "sigma": {k: float(v) for k, v in comp_std.items()},
        "data": "pca" if cfg.get("source") == "pca" else "raw",
        "elements": list(cfg["elements"]),
        "excluded": list(cfg.get("exclude") or []),
        "calibrated": bool(cfg.get("k_factors")),
        "fingerprint": fp,
        "template": tpl,
        "time": _now(),
        "n_pixels": n_pixels(roi, session),
        "selection": selection_text(session, roi),
        "tl_window": roi.get("tl_window"),
        "map_check": check,
    }
    roi.setdefault("results", {})[model_name] = result
    session.record("roi_result", f"ROI '{roi['name']}' fitted with model "
                   f"'{model_name}'", roi=roi["name"], model=model_name,
                   region=label(roi), selection=result["selection"],
                   at_percent=result["at"],
                   at_percent_sigma=result["sigma"], fingerprint=fp,
                   template=tpl, map_check=result["map_check"])
    return result, hl, mdl, bg


# ----------------------------------------------------------------------
# Netto-Kante (ELNES) je ROI x Modell
# ----------------------------------------------------------------------
# Unter dieser Pixelzahl warnt die Oberflaeche: Feinstruktur kaum vom Rauschen
# zu trennen (Faustregel; massgeblich ist das S/N der Kante).
MIN_PIXELS_ELNES = 9
ELNES_WINDOW_EV = (0.0, 30.0)   # Fenster nach dem Onset fuer das S/N


def elnes_snr(energy, net, data, onset: float, n_pix: int,
              window=ELNES_WINDOW_EV) -> Optional[float]:
    """Signal/Rauschen der Netto-Kante im Fenster nach dem Onset.

    Annahme Zaehlstatistik (Poisson): Das ROI-Mittel ``data`` entspricht
    ``n_pix``-fach summierten Counts; das Rauschen kommt aus ALLEN Counts im
    Fenster (Kante + Untergrund). S/N = Summe(Netto)·√N / √Summe(Daten).
    Bei nicht in Counts skalierten Daten nur als relativer Vergleich zwischen
    ROIs brauchbar.
    """
    import numpy as np

    e = np.asarray(energy, dtype=float)
    lo, hi = onset + window[0], onset + window[1]
    m = (e >= lo) & (e <= hi)
    if m.sum() < 3:
        return None
    sig = float(np.nansum(np.asarray(net, dtype=float)[m]))
    tot = float(np.nansum(np.clip(np.asarray(data, dtype=float)[m], 0, None)))
    if tot <= 0 or n_pix <= 0:
        return None
    return sig * np.sqrt(n_pix) / np.sqrt(tot)


def net_edge(session: EELSSession, roi_name: str, model_name: str,
             cfg: Dict[str, Any], isolate: str,
             net_method: str = "model",
             preedge_offsets: Optional[List[float]] = None) -> Dict[str, Any]:
    """Netto-Kante von ``isolate`` im Mittelspektrum der ROI (immer gemittelt).

    Rechnet IMMER auf dem Mittel aller Pixel der ROI (Fit-Signal) - ein
    Rueckfall auf ein Einzelpixel ist ausgeschlossen. Feinstruktur bleibt beim
    Fit bewusst aus (sonst schluckt sie den gesuchten Peak, s. Pixel-Inspektor
    frueher). Rueckgabe: Dict mit den Kurven (``energy``, ``net``, ``data``,
    ``subtracted``, ``background`` als Arrays oder None), ``snr``,
    ``n_pixels``, ``onset``, ``at``/``sigma`` des Fits.
    """
    import numpy as np

    from . import quantification as q
    from .edges import edge_positions

    roi = get(session, roi_name)
    x0, y0, x1, y1 = rect(roi)
    m = mask_for(session, roi)
    extra = {} if isinstance(m, str) else {"mask": m}
    net, comp, comp_std, extras = q.roi_net_edge(
        session, x0, y0, x1, y1, cfg["elements"], isolate,
        net_method=net_method, gos=cfg["gos"],
        fit_ranges=cfg.get("fit_ranges") or None, fine_structure=False,
        use_low_loss=cfg.get("use_low_loss", True), exclude=cfg.get("exclude"),
        k_factors=cfg.get("k_factors"), method=cfg.get("method", "smart"),
        beam_energy=cfg.get("beam_energy"),
        convergence_angle=cfg.get("convergence_angle"),
        collection_angle=cfg.get("collection_angle"),
        free_edge_onsets=cfg.get("free_edge_onsets"),
        reference=cfg.get("reference"), with_background=True,
        explicit=cfg.get("explicit"), source=cfg.get("source", "raw"),
        pre_edges_bg=bool(cfg.get("pre_edges_bg", False)),
        preedge_offsets=preedge_offsets if net_method == "preedge" else None,
        **extra)
    energy = np.asarray(net.axes_manager.signal_axes[0].axis, dtype=float)
    onsets = edge_positions([isolate], only_major=True)
    onset = float(onsets[0][0]) if onsets else float(energy[0])
    npx = n_pixels(roi, session)

    def arr(sig):
        return None if sig is None else np.asarray(sig.data, dtype=float)

    data = arr(extras.get("data"))
    snr = (elnes_snr(energy, net.data, data, onset, npx)
           if data is not None else None)
    session.record("roi_elnes", f"Net {isolate} edge of ROI '{roi['name']}'",
                   roi=roi["name"], model=model_name, region=label(roi),
                   selection=selection_text(session, roi),
                   pixels=npx, element=isolate, method=net_method,
                   data_source=("PCA-denoised" if cfg.get("source") == "pca"
                                else "raw"),
                   snr=None if snr is None else round(float(snr), 1))
    return {
        "roi": roi["name"], "model": model_name, "element": isolate,
        "method": net_method, "color": roi.get("color"), "n_pixels": npx,
        "energy": energy, "net": np.asarray(net.data, dtype=float),
        "data": data, "subtracted": arr(extras.get("subtracted")),
        "background": arr(extras.get("background")),
        "onset": onset, "snr": snr,
        "source": "pca" if cfg.get("source") == "pca" else "raw",
        "preedge_offsets": (list(preedge_offsets) if preedge_offsets
                            and net_method == "preedge" else None),
        "preedge_window": extras.get("preedge_window"),
        "selection": selection_text(session, roi),
        "fingerprint": _settings_fingerprint(session, model_name)[0],
        "template": _settings_fingerprint(session, model_name)[1],
        "at": {k: float(v) for k, v in comp.items()},
        "sigma": {k: float(v) for k, v in comp_std.items()},
    }


# ----------------------------------------------------------------------
# Tabelle / Export
# ----------------------------------------------------------------------
def result_rows(session: EELSSession, include_maps: bool = False
                ) -> Tuple[List[str], List[Dict[str, Any]]]:
    """``(elemente, zeilen)`` fuer die Ergebnistabelle (ROI x Modell).

    Elemente in stabiler Reihenfolge (erstes Auftreten). Jede Zeile:
    ``{"roi", "model", "model_exists", "result", "color", "map"}`` (``map``:
    Eintrag der Pixelkarte oder None). ``include_maps``: auch Paare, die nur
    eine Pixelkarte haben (``result`` dann ``{}``).
    """
    elements: List[str] = []
    rows: List[Dict[str, Any]] = []
    existing = set(session.model_names())
    all_maps: Dict[str, Dict[str, Any]] = {}
    for e in map_entries(session):
        all_maps.setdefault(e["roi"], {})[e["model"]] = e
    for roi in rois(session):
        maps = all_maps.get(roi["name"], {})
        results = roi.get("results") or {}
        models = list(results)
        if include_maps:
            models += [m for m in maps if m not in results]
        for model_name in models:
            res = results.get(model_name) or {}
            for el in res.get("at", {}):
                if el not in elements:
                    elements.append(el)
            rows.append({"roi": roi["name"], "model": model_name,
                         "model_exists": model_name in existing,
                         "result": res, "color": roi.get("color"),
                         "map": maps.get(model_name)})
    return elements, rows


def write_csv(session: EELSSession, path: str) -> int:
    """Ergebnistabelle als CSV (Semikolon, deutsches Excel-freundlich)."""
    import csv

    elements, rows = result_rows(session)
    header = (["ROI", "Region", "Auswahl", "Pixel", "Modell", "Daten"]
              + [f"{el} at%" for el in elements]
              + [f"{el} sigma" for el in elements]
              + ["Karte Quelle"] + [f"{el} Karte-Fit" for el in elements]
              + ["Abweichung", "Karte andere Einstellungen", "Fingerabdruck",
                 "Vorlage", "Zeit"])
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(header)
        for row in rows:
            res = row["result"]
            roi = get(session, row["roi"])
            chk = res.get("map_check") or {}
            w.writerow(
                [row["roi"], label(roi), res.get("selection") or "",
                 res.get("n_pixels", n_pixels(roi, session)), row["model"],
                 "PCA-Mittel" if res.get("data") == "pca" else "Roh-Mittel"]
                + [_fmt(res.get("at", {}).get(el)) for el in elements]
                + [_fmt(res.get("sigma", {}).get(el)) for el in elements]
                + [("Pixelkarte " if chk.get("kind") == "pixel" else "")
                   + chk.get("source", "") if chk else ""]
                + [_fmt((chk.get("delta") or {}).get(el)) for el in elements]
                + [", ".join(chk.get("flagged") or []),
                   ", ".join(chk.get("settings_diff") or []),
                   res.get("fingerprint") or "", res.get("template") or "",
                   res.get("time", "")])
    return len(rows)


def _fmt(v) -> str:
    return "" if v is None else f"{float(v):.3f}".replace(".", ",")
