"""Hilfen fuer die interaktive Pixel-Inspektion.

Liefert ein Navigator-Bild (2D) sowie die Spektren (High-Loss, Low-Loss,
Modell) an einem gewaehlten Navigations-Pixel. GUI-unabhaengig.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from .session import EELSSession


def navigator_image(signal: Any) -> Any:
    """Integriertes 2D-Bild (Summe ueber die Energieachse) als Navigator."""
    sig_axes = signal.axes_manager.signal_axes
    img = signal.sum(sig_axes)
    img.metadata.General.title = (signal.metadata.General.title or "") + " (integriert)"
    return img


def navigation_shape(signal: Any) -> Tuple[int, int]:
    """(n_x, n_y) der Navigationsebene."""
    shape = signal.axes_manager.navigation_shape
    if len(shape) == 1:
        return int(shape[0]), 1
    return int(shape[0]), int(shape[1])


def _resolve_model(session: EELSSession, model_name: Optional[str]) -> Optional[Any]:
    """Live-Modell fuer ``model_name`` (None -> aktives Modell)."""
    if model_name:
        try:
            return session.get_model_instance(model_name).model
        except Exception:  # noqa: BLE001
            return None
    return getattr(session, "model", None)


def available_navigators(session: EELSSession,
                         model_name: Optional[str] = None) -> Dict[str, Any]:
    """Moegliche Navigator-Bilder: integriertes HL/LL + vorhandene Karten.

    ``model_name``: Karten dieses Modells anbieten (None -> aktives Modell).
    """
    navs: Dict[str, Any] = {}
    if session.has_hl:
        navs["High-Loss (integriert)"] = navigator_image(session.signal_hl)
    if session.has_ll:
        navs["Low-Loss (integriert)"] = navigator_image(session.signal_ll)
    if session.thickness_tlambda is not None:
        navs["Dicke t/lambda"] = session.thickness_tlambda
    if session.thickness_t is not None:
        navs["Dicke t (nm)"] = session.thickness_t
    maps = session.maps
    if model_name:
        try:
            maps = session.get_model_instance(model_name).maps
        except Exception:  # noqa: BLE001
            pass
    for name, m in (maps or {}).items():
        navs[f"Karte: {name}"] = m
    return navs


def _pixel(signal: Any, col: int, row: int) -> Any:
    """Spektrum am Navigations-Pixel (col, row), robust gegen 1D-Navigation."""
    am = signal.axes_manager
    nav_dim = am.navigation_dimension
    if nav_dim >= 2:
        return signal.inav[col, row]
    if nav_dim == 1:
        return signal.inav[col]
    return signal  # keine Navigation


def _current_pixel_fitted(model: Any) -> bool:
    """True, wenn das Modell am aktuellen Navigations-Pixel gefittet wurde.

    HyperSpy fuehrt ``chisq`` je Pixel (NaN = nie gefittet; wird mit dem Modell
    gespeichert). Ungefittete Pixel tragen nur Startwerte (Kanten-Intensitaet 1,
    Untergrund ~0) - deren Kurve waere irrefuehrender Unsinn.
    """
    try:
        data = np.asarray(model.chisq.data, dtype=float)
        if data.ndim == 0:
            return bool(np.isfinite(data))
        return bool(np.isfinite(data[model.axes_manager.indices[::-1]]))
    except Exception:  # noqa: BLE001 - im Zweifel anzeigen
        return True


def model_curve_at(session: EELSSession, col: int, row: int,
                   model_name: Optional[str] = None) -> Optional[Any]:
    """Modellkurve NUR am Pixel (col, row) - schnell, ohne ganzes Spektrumbild.

    Wertet ueber ``_model2plot`` (mit ``fetch_stored_values``) genau dieses
    Pixel aus: die dort gefitteten Parameter werden geladen und die Komponenten
    einmal ausgewertet. Ausserhalb der Fit-Bereiche ist die Kurve NaN (dort
    wurde nicht gefittet). So bleibt der Inspektor interaktiv - die frueher
    noetige Ganzkarten-Auswertung (langsam, GIL-gebunden) entfaellt.

    ``model_name``: Modell, dessen Kurve gezeigt wird (None -> aktives Modell).
    """
    model = _resolve_model(session, model_name)
    if model is None or not session.has_hl:
        return None
    am = model.axes_manager
    try:
        nav_dim = am.navigation_dimension
        if nav_dim >= 2:
            am.indices = (int(col), int(row))
        elif nav_dim == 1:
            am.indices = (int(col),)
        if not _current_pixel_fitted(model):
            return None
        values = model._model2plot(am)  # volle Signalachse, NaN ausserhalb Fit
    except Exception:  # noqa: BLE001
        return None
    curve = _pixel(session.signal_hl, col, row).deepcopy()
    curve.data = np.asarray(values, dtype=float)
    curve.metadata.General.title = "Modell"
    return curve


def background_curve_at(session: EELSSession, col: int, row: int,
                        model_name: Optional[str] = None) -> Optional[Any]:
    """Untergrund (PowerLaw u. a.) des gefitteten Modells NUR am Pixel (col, row).

    Wie :func:`model_curve_at`, aber nur die Untergrund-Komponenten
    (:func:`quantification.background_components`) mit den dort gefitteten
    Parametern. Gesetzt ueber die Spanne des Fitbereichs, sonst NaN. ``None``,
    wenn kein Modell, das Pixel ungefittet ist oder es keinen Untergrund gibt.
    """
    from .quantification import model_background_values
    model = _resolve_model(session, model_name)
    if model is None or not session.has_hl:
        return None
    am = model.axes_manager
    try:
        nav_dim = am.navigation_dimension
        if nav_dim >= 2:
            am.indices = (int(col), int(row))
        elif nav_dim == 1:
            am.indices = (int(col),)
        if not _current_pixel_fitted(model):
            return None
        model.fetch_stored_values()
        values = model_background_values(model)
    except Exception:  # noqa: BLE001
        return None
    if values is None:
        return None
    curve = _pixel(session.signal_hl, col, row).deepcopy()
    if np.shape(curve.data) != values.shape:
        return None
    curve.data = values
    curve.metadata.General.title = "Untergrund"
    return curve


def roi_mean_model(session: EELSSession, x0, y0, x1, y1,
                   model_name: Optional[str] = None, mask=None,
                   info: Optional[dict] = None) -> Optional[Any]:
    """Mittlere Modellkurve ueber ein ROI aus dem BEREITS gefitteten Modell.

    Wertet das gespeicherte Modell an JEDEM ROI-Pixel aus (``_model2plot`` mit
    den dort gefitteten Parametern, wie :func:`model_curve_at`) und mittelt -
    KEIN neuer Fit. So bekommt man nach einem Vollkarten-Fit sofort die mittlere
    Modellkurve eines Ausschnitts, ohne den teuren ROI-Fit zu starten.

    ``x0,y0,x1,y1`` in Navigations-Pixeln (Reihenfolge egal). Ausserhalb der
    Fit-Bereiche ist die Kurve NaN. Gibt ``None`` zurueck, wenn kein Modell
    vorliegt.
    """
    return _roi_mean_curve(session, x0, y0, x1, y1, model_name,
                           lambda m: m._model2plot(m.axes_manager),
                           "Modell (ROI-Mittel)", mask=mask, info=info)


def roi_mean_background(session: EELSSession, x0, y0, x1, y1,
                        model_name: Optional[str] = None,
                        mask=None, info: Optional[dict] = None) -> Optional[Any]:
    """Mittlerer Untergrund ueber ein ROI aus dem BEREITS gefitteten Modell.

    Pixelweise wie :func:`background_curve_at` ausgewertet und gemittelt
    (passend zur gemittelten Modellkurve, KEIN neuer Fit).
    """
    from .quantification import model_background_values

    def _bg(m):
        m.fetch_stored_values()
        vals = model_background_values(m)
        if vals is None:
            raise ValueError("kein Untergrund")
        return vals
    return _roi_mean_curve(session, x0, y0, x1, y1, model_name, _bg,
                           "Untergrund (ROI-Mittel)", mask=mask, info=info)


def _roi_mean_curve(session: EELSSession, x0, y0, x1, y1,
                    model_name: Optional[str], evaluate, title: str,
                    mask=None, info: Optional[dict] = None) -> Optional[Any]:
    """Mittelt ``evaluate(model)`` (Kurve am aktuellen Pixel) ueber die
    gefitteten Pixel eines ROI; NaN-Kanaele werden je Kanal ausgelassen.
    ``mask``: optionale Bool-Maske (Zeilen, Spalten) im vollen Gitter -
    nur Pixel mit True (Ausschluss/t/λ-Fenster der ROI).
    ``info`` (optional, dict) erhaelt die Diagnose: ``reason`` ("no_model",
    "not_fitted", "error", "ok"), ``n_pixels``, ``n_fitted``, ``n_used``,
    ``error`` (erste Fehlermeldung)."""
    info = info if info is not None else {}
    info.update(reason="ok", n_pixels=0, n_fitted=0, n_used=0, error=None)
    model = _resolve_model(session, model_name)
    if model is None or not session.has_hl:
        info["reason"] = "no_model"
        return None
    am = model.axes_manager
    nav_dim = am.navigation_dimension
    # ROI-Indexbereich robust bestimmen (analog roi_mean_spectrum).
    if nav_dim >= 2:
        nx, ny = int(am.navigation_shape[0]), int(am.navigation_shape[1])
        a, b = sorted((int(round(x0)), int(round(x1))))
        c, d = sorted((int(round(y0)), int(round(y1))))
        a, b = max(0, a), min(nx - 1, b)
        c, d = max(0, c), min(ny - 1, d)
        pixels = [(col, row) for row in range(c, d + 1)
                  for col in range(a, b + 1)]
        if mask is not None and np.shape(mask) == (ny, nx):
            pixels = [(col, row) for col, row in pixels if mask[row, col]]
    elif nav_dim == 1:
        n = int(am.navigation_shape[0])
        a, b = sorted((int(round(x0)), int(round(x1))))
        a, b = max(0, a), min(n - 1, b)
        pixels = [(col, 0) for col in range(a, b + 1)]
    else:
        pixels = [(0, 0)]
    info["n_pixels"] = len(pixels)
    if not pixels:
        info["reason"] = "not_fitted"
        return None

    total = None
    counts = None
    for col, row in pixels:
        try:
            if nav_dim >= 2:
                am.indices = (int(col), int(row))
            elif nav_dim == 1:
                am.indices = (int(col),)
            if not _current_pixel_fitted(model):
                continue          # nur gefittete Pixel mitteln (keine Startwerte)
            info["n_fitted"] += 1
            vals = np.asarray(evaluate(model), dtype=float)
        except Exception as exc:  # noqa: BLE001
            if info["error"] is None:
                info["error"] = f"{type(exc).__name__}: {exc}"
            continue
        info["n_used"] += 1
        if total is None:
            total = np.zeros_like(vals)
            counts = np.zeros_like(vals)
        finite = np.isfinite(vals)
        total[finite] += vals[finite]
        counts[finite] += 1
    if total is None:
        info["reason"] = "error" if info["n_fitted"] else "not_fitted"
        return None
    mean = np.full_like(total, np.nan)
    nz = counts > 0
    mean[nz] = total[nz] / counts[nz]

    # Als Signal mit korrekter Energieachse zurueckgeben (ROI-Mittel des HL als
    # Vorlage - gleiche Signalachse wie _model2plot).
    from .quantification import roi_mean_spectrum
    curve = roi_mean_spectrum(session.signal_hl, x0, y0, x1, y1)
    if np.shape(curve.data) != mean.shape:
        info["reason"] = "error"
        info["error"] = (f"Modell hat {mean.shape[-1]} Energiekanäle, das "
                         f"Spektrum {np.shape(curve.data)[-1]}")
        return None
    curve.data = mean
    curve.metadata.General.title = title
    return curve


def roi_map_mean_model(session: EELSSession, roi_name: str,
                       model_name: Optional[str], mask=None,
                       info: Optional[dict] = None) -> Optional[Any]:
    """Mittlere Modellkurve aus der PIXELKARTE einer ROI (``fit_roi_maps``).

    Ersatz fuer :func:`roi_mean_model`, wenn das Vollkarten-Modell im
    ROI-Bereich nicht gefittet ist, fuer ROI x Modell aber eine Pixelkarte
    existiert. ``mask`` (volles Gitter) wird auf den Kartenausschnitt
    zugeschnitten. ``None``, wenn keine Pixelkarte vorliegt."""
    from . import rois as roimod
    info = info if info is not None else {}
    if not roi_name or not model_name:
        return None
    map_sess, loc = roimod.get_map(session, roi_name, model_name)
    if map_sess is None or getattr(map_sess, "model", None) is None:
        return None
    a, c, b, d = (int(v) for v in loc)
    sub = None
    if mask is not None:
        m = np.asarray(mask, dtype=bool)
        if m.ndim == 2 and m.shape[0] >= d and m.shape[1] >= b:
            sub = m[c:d, a:b]
    return _roi_mean_curve(map_sess, 0, 0, b - a - 1, d - c - 1, None,
                           lambda mm: mm._model2plot(mm.axes_manager),
                           "Modell (ROI-Pixelkarte, Mittel)", mask=sub,
                           info=info)


def missing_curve_text(info: dict, what: str = "Modellkurve") -> str:
    """Verstaendliche Begruendung, warum keine gemittelte Kurve entstand."""
    reason = (info or {}).get("reason")
    if reason == "no_model":
        return (f"Keine {what}: Für das gewählte Modell ist kein gefittetes "
                "Modell geladen (Quantifizierung → 'Fit starten', ganze Karte).")
    if reason == "not_fitted":
        return (f"Keine {what}: Keines der {info.get('n_pixels', 0)} Pixel der "
                "ROI ist im Karten-Fit als gefittet markiert (chisq fehlt/NaN) "
                "- Modell im Quantifizierungs-Reiter als Karte fitten oder "
                "für ROI x Modell eine Pixelkarte fitten.")
    if reason == "error":
        return (f"Keine {what}: Die Auswertung des Modells ist an "
                f"{info.get('n_fitted', 0)} gefitteten Pixeln fehlgeschlagen "
                f"({info.get('error') or 'unbekannter Fehler'}).")
    return f"Keine {what}."


def pixel_spectra(
    session: EELSSession,
    col: int,
    row: int,
    include_model: bool = True,
    model_name: Optional[str] = None,
    include_background: bool = False,
) -> List[Tuple[Any, str]]:
    """Liste ``(signal, label)`` der Kurven am gewaehlten Pixel.

    Die Modellkurve wird bei Bedarf pixelweise ausgewertet (schnell); ein
    vorheriges „Modellkurven berechnen" ist nicht mehr noetig.

    ``model_name``: Modell fuer die Modellkurve (None -> aktives Modell).
    ``include_background``: zusaetzlich der gefittete Untergrund
    (Label ``Untergrund [col,row]``).
    """
    out: List[Tuple[Any, str]] = []
    if session.has_hl:
        # Anzeige-Quelle beruecksichtigen (roh oder PCA-entrauscht). Der Fit/das
        # Modell bleiben davon unberuehrt - nur die gezeigte HL-Kurve wechselt.
        hl_disp = session.hl_for_display()
        src_tag = " (PCA)" if session.hl_display_source == "pca" and session.has_hl_pca() else ""
        out.append((_pixel(hl_disp, col, row), f"HL{src_tag} [{col},{row}]"))
    if session.has_ll:
        out.append((_pixel(session.signal_ll, col, row), f"LL [{col},{row}]"))
    if include_model:
        curve = model_curve_at(session, col, row, model_name=model_name)
        if curve is not None:
            out.append((curve, f"Modell [{col},{row}]"))
    if include_background:
        bg = background_curve_at(session, col, row, model_name=model_name)
        if bg is not None:
            out.append((bg, f"Untergrund [{col},{row}]"))
    return out


def line_profile(data2d: Any, x0: float, y0: float, x1: float, y1: float,
                 n: Optional[int] = None):
    """Werte entlang der Linie (x0,y0)->(x1,y1) auf einer 2D-Karte.

    Gibt ``(distanz_px, werte)`` zurueck. Bilineare Interpolation ueber
    ``scipy.ndimage.map_coordinates``.
    """
    import numpy as np
    from scipy.ndimage import map_coordinates

    data = np.asarray(data2d, dtype=float)
    length = float(np.hypot(x1 - x0, y1 - y0))
    if n is None:
        n = max(int(round(length)) + 1, 2)
    xs = np.linspace(x0, x1, n)
    ys = np.linspace(y0, y1, n)
    # map_coordinates erwartet [Zeilen(y), Spalten(x)]; NaN vorher auf 0 fuer die
    # Interpolation ist unerwuenscht -> stattdessen mode='nearest' und danach
    # ungueltige (nicht-endliche) Quellwerte ignorieren.
    vals = map_coordinates(np.nan_to_num(data, nan=np.nan), np.vstack([ys, xs]),
                           order=1, mode="nearest", cval=np.nan)
    dist = np.linspace(0.0, length, n)
    return dist, vals
