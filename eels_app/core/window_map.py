"""Energiefenster-Karte (klassische Zwei-Fenster-Methode, ohne Modell-Fit).

Je Pixel wird im **Vorkanten-Fenster** ein Power-Law ``A·E^-r`` gefittet
(lineare Regression in log-log), unter das **Integrations-Fenster**
extrapoliert und abgezogen; die Netto-Flaeche ist die Karte.

Schnell und modellfrei, aber nur sauber fuer **frei stehende** Kanten: liegt
eine weitere Kante im Vorkanten- oder im Integrations-Fenster (z. B. Mo-M3 bei
~392 eV unter N-K bei 401 eV), steckt deren Signal mit in der Karte. Darum
prueft :func:`overlapping_edges` die Fenster gegen die Kanten-Datenbank.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

MIN_CHANNELS = 3


def suggest_windows(onset: float) -> Tuple[Tuple[float, float], Tuple[float, float]]:
    """Startvorschlag ``(vorkante, integration)`` fuer eine Kante bei ``onset``."""
    return (onset - 40.0, onset - 5.0), (onset, onset + 30.0)


def _channels(energy: np.ndarray, win: Sequence[float]) -> np.ndarray:
    lo, hi = sorted(float(v) for v in win)
    return (energy >= lo) & (energy <= hi)


def _fit_power_law(e_pre: np.ndarray, data_pre: np.ndarray):
    """Vektorisierter Power-Law-Fit: ``(lnA, r, gueltig)`` je Spektrum.

    ``data_pre``: (..., n_pre). Spektren mit nicht-positiven Werten im Fenster
    sind ungueltig (log nicht definiert) -> NaN.
    """
    x = np.log(e_pre)
    valid = np.all(data_pre > 0, axis=-1) & np.all(np.isfinite(data_pre), axis=-1)
    y = np.log(np.where(data_pre > 0, data_pre, 1.0))
    xm = x.mean()
    ym = y.mean(axis=-1)
    sxx = float(((x - xm) ** 2).sum())
    sxy = ((y - ym[..., None]) * (x - xm)).sum(axis=-1)
    slope = sxy / sxx
    r = -slope
    ln_a = ym - slope * xm
    r = np.where(valid, r, np.nan)
    ln_a = np.where(valid, ln_a, np.nan)
    return ln_a, r, valid


def compute(energy: Sequence[float], data: np.ndarray,
            pre: Sequence[float], integ: Sequence[float]) -> Dict[str, Any]:
    """Zwei-Fenster-Auswertung fuer ein Spektrum oder ein Spektrenbild.

    ``data``: (..., n_E). Rueckgabe (Arrays in Navigationsform):
    ``net`` (Netto-Flaeche), ``background`` (abgezogene Flaeche), ``total``
    (Flaeche der Daten), ``snr`` (net/√(total+background), Zaehlstatistik),
    ``exponent`` (r), ``invalid`` (Anzahl ungueltiger Spektren), sowie die
    Fensterkanaele.
    """
    e = np.asarray(energy, dtype=float)
    d = np.asarray(data, dtype=float)
    m_pre = _channels(e, pre)
    m_int = _channels(e, integ)
    if m_pre.sum() < MIN_CHANNELS:
        raise ValueError(f"Vorkanten-Fenster {pre[0]:g}–{pre[1]:g} eV enthält "
                         f"weniger als {MIN_CHANNELS} Kanäle.")
    if m_int.sum() < MIN_CHANNELS:
        raise ValueError(f"Integrations-Fenster {integ[0]:g}–{integ[1]:g} eV "
                         f"enthält weniger als {MIN_CHANNELS} Kanäle.")
    if max(pre) > min(integ):
        raise ValueError("Das Vorkanten-Fenster muss vor dem "
                         "Integrations-Fenster liegen.")
    de = float(np.median(np.diff(e))) if e.size > 1 else 1.0
    ln_a, r, valid = _fit_power_law(e[m_pre], d[..., m_pre])
    e_int = e[m_int]
    bg = np.exp(ln_a[..., None] - r[..., None] * np.log(e_int))
    bg_area = bg.sum(axis=-1) * de
    total = d[..., m_int].sum(axis=-1) * de
    net = total - bg_area
    with np.errstate(invalid="ignore", divide="ignore"):
        noise = np.sqrt(np.clip(total + bg_area, 0, None) / de)
        snr = np.where(noise > 0, (net / de) / noise, np.nan)
    return {"net": net, "background": bg_area, "total": total, "snr": snr,
            "exponent": r, "ln_a": ln_a,
            "invalid": int(np.size(valid) - np.count_nonzero(valid)),
            "pre_mask": m_pre, "int_mask": m_int}


def background_curve(energy: Sequence[float], ln_a: float, r: float,
                     e_from: float, e_to: float) -> Tuple[np.ndarray, np.ndarray]:
    """Extrapolierter Untergrund ``(E, I)`` zwischen ``e_from`` und ``e_to``."""
    e = np.asarray(energy, dtype=float)
    m = (e >= min(e_from, e_to)) & (e <= max(e_from, e_to))
    return e[m], np.exp(ln_a - r * np.log(e[m]))


def overlapping_edges(elements: Sequence[str], target: Optional[str],
                      pre: Sequence[float], integ: Sequence[float]
                      ) -> List[Dict[str, Any]]:
    """Kanten (auch Unterschalen) anderer Elemente in den Fenstern.

    Rueckgabe ``[{energy, label, window: "pre"|"int"}]``. Eine Kante im
    Vorkanten-Fenster verfaelscht den Untergrund-Fit; eine im Integrations-
    Fenster landet als Signal in der Karte. Kanten von ``target`` selbst
    (z. B. N-K im Integrations-Fenster) sind erwuenscht und fehlen hier -
    ausser sie liegen im Vorkanten-Fenster.
    """
    from .edges import edge_positions

    lo = min(min(pre), min(integ))
    hi = max(max(pre), max(integ))
    out = []
    for e, lbl in edge_positions(list(elements), only_major=False,
                                 e_range=(lo, hi)):
        el = lbl.split("-")[0]
        if min(pre) <= e <= max(pre):
            out.append({"energy": e, "label": lbl, "window": "pre"})
        elif min(integ) <= e <= max(integ) and el != target:
            out.append({"energy": e, "label": lbl, "window": "int"})
    return out


def compute_maps(session: Any, pre: Sequence[float], integ: Sequence[float],
                 source: str = "raw") -> Dict[str, Any]:
    """Fensterkarte des HL-Signals der Session (``source`` 'raw' oder 'pca').

    Rueckgabe: ``{"maps": {name: Signal2D}, "result": compute(...),
    "mean": compute(...) des Mittelspektrums, "energy": E, "mean_data": I}``.
    """
    import hyperspy.api as hs

    sig = session.signal_hl_pca if source == "pca" else session.signal_hl
    if sig is None:
        raise ValueError("Kein High-Loss-Signal" + (" (PCA)" if source == "pca"
                                                    else "") + " geladen.")
    ax = sig.axes_manager.signal_axes[0]
    energy = np.asarray(ax.axis, dtype=float)
    data = np.asarray(sig.data, dtype=float)
    res = compute(energy, data, pre, integ)
    nav = sig.axes_manager.navigation_axes
    maps = {}
    for key, name in (("net", "Netto-Fläche"), ("snr", "S/N"),
                      ("background", "Untergrund-Fläche")):
        arr = np.asarray(res[key], dtype=float)
        if arr.ndim != 2:
            continue
        s2 = hs.signals.Signal2D(arr)
        s2.metadata.General.title = name
        for i, a in enumerate(nav[:2]):
            tgt = s2.axes_manager.signal_axes[i]
            tgt.scale, tgt.offset, tgt.units = a.scale, a.offset, a.units
        maps[name] = s2
    mean_data = data.reshape(-1, data.shape[-1]).mean(axis=0)
    mean = compute(energy, mean_data, pre, integ)
    return {"maps": maps, "result": res, "mean": mean, "energy": energy,
            "mean_data": mean_data}
