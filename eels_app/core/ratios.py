"""Verhaeltniskarten (z. B. N/Mo, S/Mo) innerhalb EINES Modells.

ZWECK: Homogenitaet zeigen und zwei Zustaende vergleichen. Zaehler und Nenner
kommen IMMER aus demselben Modell (gleicher Untergrund, gleiche Kanten-
Ueberlappung) - Mischen ueber Modelle hinweg ist Sache des Kombinieren-Reiters.

RECHNUNG (pixelweise, auf den gefitteten Intensitaeten):
1. Maske: Pixel-Ausschluss (ganze Karte) bzw. Ausschluss + t/λ-Fenster (ROI)
   und Nenner-Schwelle (Nenner < ``min_den_frac`` x Median -> ungueltig;
   wo der Nenner ~0 ist, explodiert das Verhaeltnis - Vakuum, Poren, Pt).
2. Optional Glaetten (Box ``smooth`` x ``smooth``) der INTENSITAETEN vor dem
   Teilen, nie des Verhaeltnisses (Verhaeltnis verrauschter Groessen ist
   schief verteilt).
3. ``r = Z / N`` (optional x k_Z/k_N aus der Kalibrierung des Modells).
4. Kennzahl ``sum_ratio = ΣZ / ΣN`` ueber die gueltigen Pixel (robuster als
   der Mittelwert der Pixelverhaeltnisse).
5. Normierung: ``none`` | ``self`` (auf die eigene sum_ratio -> Karte um 1)
   | ``factor`` (auf einen Referenzwert, z. B. ⟨N/Mo⟩ einer anderen Probe;
   Herkunft in ``factor_source``).

HOMOGENITAET (immer auf den UNGEGLAETTETEN Pixeln): robuste Streuung
(1.4826·MAD/Median) gegen das Pixelrauschen aus Differenzen benachbarter
Pixel (modellfrei). Quotient ≈ 1 -> homogen im Rahmen des Rauschens;
deutlich > 1 -> raeumliche Variation (Gradienten, Domaenen, Dicke ...).
Die aus den Fit-σ erwartete Streuung wird nur mit ausgegeben: HyperSpy-σ
ignorieren die Kopplung an den Untergrund und unterschaetzen das echte
Pixelrauschen typischerweise deutlich.

FESTHALTEN wie bei den Kombinationen (Stempel/Status aus :mod:`combos`):
``session.ratios``, gespeichert als ``ratios.json`` + ``ratios/<id>/*.hspy``.
:func:`read_references` liest die ``ratios.json`` eines ANDEREN Session-
Ordners (ohne dessen Signale) -> Normierfaktor mit Herkunft.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from . import combos
from .session import EELSSession

RATIOS_FILE = "ratios.json"
RATIOS_DIR = "ratios"
NORM_MODES = ("none", "self", "factor")
NORM_TEXT = {"none": "nicht normiert", "self": "auf eigenen Wert",
             "factor": "auf Referenzwert"}
STATUS_TEXT = combos.STATUS_TEXT

# Grenze fuer die Homogenitaets-Aussage (beobachtete / erwartete Streuung).
HOMOGENEOUS_MAX = 1.3


def default_recipe(**kw) -> Dict[str, Any]:
    r = {"roi": None, "model": None, "numerator": None, "denominator": None,
         "use_k": False, "min_den_frac": 0.1, "smooth": 1,
         "norm": "none", "factor": None, "factor_source": None}
    r.update(kw)
    return r


# ----------------------------------------------------------------------
# Datenquelle
# ----------------------------------------------------------------------
def available_models(session: EELSSession, roi: Optional[str] = None) -> List[str]:
    return combos.available_models(session, roi)


def model_elements(session: EELSSession, roi: Optional[str],
                   model: str) -> List[str]:
    """Elemente mit Karte im Modell (Intensitaet, sonst gespeicherte at%)."""
    try:
        v = combos.view(session, roi)
        mi = v.get_model_instance(model)
    except (KeyError, ValueError):
        return []
    from . import quantification as q
    els: List[str] = []
    if getattr(mi, "model", None) is not None:
        try:
            els = list(q._intensity_maps_from_model(mi.model))
        except Exception:  # noqa: BLE001
            els = []
    if not els:
        els = list(getattr(mi, "maps", None) or {})
    return els


def k_factors_of(session: EELSSession, roi: Optional[str],
                 model: str) -> Optional[Dict[str, float]]:
    """k-Faktoren der Kalibrierung des Modells (nur wenn aktiviert)."""
    try:
        mi = combos.view(session, roi).get_model_instance(model)
    except (KeyError, ValueError):
        return None
    cal = (getattr(mi, "quant_params", None) or {}).get("calibration") or {}
    if not cal.get("enabled"):
        return None
    k = cal.get("k_factors") or None
    return {str(el): float(v) for el, v in k.items()} if k else None


def _element_data(v, model: str, num: str, den: str):
    """``(Z, N, sZ, sN, template, basis)``; sZ/sN None, wenn keine std."""
    from . import quantification as q
    mi = v.get_model_instance(model)
    m = getattr(mi, "model", None)
    if m is not None:
        im = q._intensity_maps_from_model(m)
        if num in im and den in im:
            stds = q._intensity_std_maps_from_model(m)
            return (np.asarray(im[num].data, dtype=float),
                    np.asarray(im[den].data, dtype=float),
                    stds.get(num), stds.get(den), im[den], "intensity")
    maps = getattr(mi, "maps", None) or {}
    if num in maps and den in maps:
        return (np.asarray(maps[num].data, dtype=float),
                np.asarray(maps[den].data, dtype=float),
                None, None, maps[den], "at%")
    missing = [el for el in (num, den) if el not in (maps or {})]
    raise ValueError(f"Modell '{model}' hat keine Karte für "
                     f"{', '.join(missing) or num + '/' + den}.")


def _pixel_size(sig):
    """(Pixelgroesse, Einheit) der Karte oder None (unkalibriert)."""
    try:
        ax = sig.axes_manager.signal_axes[0]
        units = str(ax.units or "")
        if not units or "undefined" in units:
            return None
        return float(ax.scale), units
    except Exception:  # noqa: BLE001
        return None


def _same_mlls_component(v, model: str, num: str, den: str) -> bool:
    """True, wenn Zaehler und Nenner aus EINER MLLS-Referenz stammen
    (dann ist das Verhaeltnis konstant = das der Referenz)."""
    try:
        from . import mlls
        m = v.get_model_instance(model).model
        for c in mlls.reference_components(m):
            ints = mlls.component_info(c).get("intensities") or {}
            if num in ints and den in ints:
                return True
    except Exception:  # noqa: BLE001
        pass
    return False


def _smooth_valid(a: np.ndarray, valid: np.ndarray, w: int) -> np.ndarray:
    """Mittel der GUELTIGEN Pixel im w x w-Fenster (ungueltige zaehlen nicht)."""
    from scipy.ndimage import uniform_filter
    filled = np.where(valid, a, 0.0)
    n = uniform_filter(valid.astype(float), size=w, mode="nearest")
    s = uniform_filter(filled, size=w, mode="nearest")
    with np.errstate(divide="ignore", invalid="ignore"):
        return s / n


# ----------------------------------------------------------------------
# Rechnung
# ----------------------------------------------------------------------
def ratio_arrays(Z, N, sZ=None, sN=None, keep=None, min_den_frac: float = 0.1,
                 smooth: int = 1, k_ratio: float = 1.0) -> Dict[str, Any]:
    """Reine Array-Rechnung (GUI-/HyperSpy-frei, testbar).

    Rueckgabe: ``ratio`` (Anzeige; bei ``smooth`` > 1 aus geglaetteten
    Intensitaeten; NaN = ungueltig), ``ratio_raw`` (ungeglaettet, gleiche
    Pixel - Grundlage der Homogenitaets-Kennzahl), ``valid``, ``sum_ratio``,
    ``rel_sigma`` (relative Fit-Unsicherheit je Pixel, ungeglaettet, oder
    None), ``n_kept`` (nach Ausschluss), ``n_below`` (unter der Schwelle)."""
    Z = np.asarray(Z, dtype=float)
    N = np.asarray(N, dtype=float)
    if Z.shape != N.shape:
        raise ValueError("Zähler- und Nennerkarte haben verschiedene Formen.")
    base = np.isfinite(Z) & np.isfinite(N)
    if keep is not None and getattr(keep, "shape", None) == Z.shape:
        base &= np.asarray(keep, dtype=bool)
    n_kept = int(base.sum())
    med = float(np.median(N[base])) if n_kept else float("nan")
    thr = float(min_den_frac or 0.0) * med if np.isfinite(med) else 0.0
    valid = base & (N > max(thr, 0.0))
    n_below = int(n_kept - valid.sum())
    with np.errstate(divide="ignore", invalid="ignore"):
        raw = np.where(valid, k_ratio * Z / N, np.nan)
    w = int(smooth or 1)
    if w > 1 and valid.any():
        Zs, Ns = _smooth_valid(Z, valid, w), _smooth_valid(N, valid, w)
        with np.errstate(divide="ignore", invalid="ignore"):
            ratio = np.where(valid, k_ratio * Zs / Ns, np.nan)
    else:
        ratio = raw
    rel = None
    if sZ is not None and sN is not None:
        sZ = np.asarray(sZ, dtype=float)
        sN = np.asarray(sN, dtype=float)
        if sZ.shape == Z.shape and sN.shape == N.shape:
            with np.errstate(divide="ignore", invalid="ignore"):
                rel = np.sqrt((sZ / Z) ** 2 + (sN / N) ** 2)
            rel = np.where(valid, rel, np.nan)
    sN_sum = float(np.sum(N[valid])) if valid.any() else 0.0
    sum_ratio = (k_ratio * float(np.sum(Z[valid])) / sN_sum
                 if sN_sum else float("nan"))
    return {"ratio": ratio, "ratio_raw": raw, "valid": valid,
            "sum_ratio": sum_ratio, "rel_sigma": rel, "n_kept": n_kept,
            "n_below": n_below}


def _robust_cv(d: np.ndarray) -> float:
    med = float(np.median(d))
    if not med:
        return float("nan")
    return 1.4826 * float(np.median(np.abs(d - med))) / abs(med)


def neighbor_noise_cv(ratio) -> float:
    """Pixelrauschen (relativ) aus Differenzen direkt benachbarter Pixel:
    robuste Std der Differenzen / sqrt(2) / Median. Modellfrei; glatte
    raeumliche Variation (Gradienten, Domaenen > 1 Pixel) faellt heraus,
    Struktur auf Pixelskala zaehlt mit (-> eher konservativ). Die
    Differenzen werden JE RICHTUNG um ihren Median zentriert - sonst blaest
    ein Gradient in nur einer Richtung (waagerechte Differenzen verschoben,
    senkrechte nicht) die Schaetzung auf."""
    r = np.asarray(ratio, dtype=float)
    if r.ndim == 1:
        r = r[None, :]
    diffs = [(r[:, 1:] - r[:, :-1]).ravel()]
    if r.shape[0] > 1:
        diffs.append((r[1:, :] - r[:-1, :]).ravel())
    centred = []
    for d in diffs:
        d = d[np.isfinite(d)]
        if d.size:
            centred.append(d - np.median(d))
    d = np.concatenate(centred) if centred else np.zeros(0)
    vals = r[np.isfinite(r)]
    if d.size < 10 or not vals.size:
        return float("nan")
    med = float(np.median(vals))
    if not med:
        return float("nan")
    mad = float(np.median(np.abs(d)))
    return float(1.4826 * mad / np.sqrt(2.0) / abs(med))


# Binning-Stufen der Skalen-Analyse und Mindestzahl vollstaendiger Bloecke,
# unter der eine Stufe nicht ausgewertet wird (Nachbar-Rauschen zu unsicher).
BIN_SCALES = (1, 2, 4, 8)
MIN_BLOCKS = 25


def bin_blocks(a, b: int) -> np.ndarray:
    """Summe je b x b-Block (Rest am Rand abgeschnitten)."""
    a = np.asarray(a, dtype=float)
    ny, nx = (a.shape[0] // b) * b, (a.shape[1] // b) * b
    return a[:ny, :nx].reshape(ny // b, b, nx // b, b).sum(axis=(1, 3))


def scale_analysis(Z, N, valid, k_ratio: float = 1.0, bins=BIN_SCALES,
                   pixel=None) -> List[Dict[str, Any]]:
    """Homogenitaet auf mehreren Laengenskalen: Intensitaeten in b x b-Bloecke
    BINNEN (nicht ueberlappend, nur VOLLSTAENDIG gueltige Bloecke), dann
    Z/N je Block.

    Kennzahl je Stufe = Streuung der Bloecke / ERWARTETES Rauschen
    ``white_noise_cv`` = Rauschen(1 x 1, Nachbarn) / b (b² Pixel summiert,
    unkorreliertes Pixelrauschen). Reines Rauschen: Quotient bleibt ~1;
    Struktur groesser als ein Pixel: Streuung bleibt, Rauschen sinkt ->
    Quotient steigt mit b. NICHT das Nachbar-Rauschen der Bloecke als Nenner:
    sobald die Bloecke so gross wie die Struktur sind, liegen Nachbarbloecke
    in verschiedenen Domaenen und die Differenzen messen die Struktur mit
    (Kennzahl wird blind). ``noise_cv`` der Bloecke bleibt als Kontrolle.
    VORAUSSETZUNG unkorreliertes Pixelrauschen (pixelweise Fits der Roh-
    daten); bei PCA-Daten ist es korreliert -> Struktur wird ueberschaetzt.

    ``pixel=(scale, units)`` -> Blockgroesse als Laenge (``size``)."""
    Z = np.asarray(Z, dtype=float)
    N = np.asarray(N, dtype=float)
    valid = np.asarray(valid, dtype=bool)
    if Z.ndim != 2:
        return []
    out: List[Dict[str, Any]] = []
    noise1 = None
    for b in bins:
        b = int(b)
        if b < 1 or b > min(Z.shape):
            continue
        if b == 1:
            r = np.where(valid, k_ratio * Z / np.where(valid, N, 1.0), np.nan)
            nb = int(valid.sum())
        else:
            cnt = bin_blocks(valid, b)
            full = cnt >= b * b
            zs = bin_blocks(np.where(valid, Z, 0.0), b)
            ns = bin_blocks(np.where(valid, N, 0.0), b)
            with np.errstate(divide="ignore", invalid="ignore"):
                r = np.where(full & (ns > 0), k_ratio * zs / ns, np.nan)
            nb = int(np.isfinite(r).sum())
        row: Dict[str, Any] = {"bin": b, "blocks": nb}
        if pixel and pixel[0]:
            row["size"] = float(pixel[0]) * b
            row["units"] = pixel[1]
        if nb < (MIN_BLOCKS if b > 1 else 2):
            row.update({"pixel_cv": None, "noise_cv": None, "homogeneity": None,
                        "white_noise_cv": None, "too_few": True})
            out.append(row)
            continue
        d = r[np.isfinite(r)]
        pcv = _robust_cv(d)
        ncv = neighbor_noise_cv(r)
        if b == 1:
            noise1 = ncv
        white = (float(noise1 / b) if noise1 is not None and np.isfinite(noise1)
                 else None)
        ref = ncv if b == 1 else white
        row.update({
            "pixel_cv": pcv, "noise_cv": ncv, "white_noise_cv": white,
            "homogeneity": (float(pcv / ref) if ref is not None and np.isfinite(ref)
                            and ref > 0 else None)})
        out.append(row)
    return out


def _scale_name(row: Dict[str, Any]) -> str:
    b = row.get("bin")
    txt = f"{b}×{b}"
    if row.get("size") and row.get("units"):
        size, units = float(row["size"]), str(row["units"])
        if units in ("µm", "um", "μm") and size < 1:
            size, units = size * 1000.0, "nm"
        txt += f" ({size:.3g} {units})"
    return txt


def scale_verdict(rows: List[Dict[str, Any]]) -> str:
    """Kurzurteil ueber die Skalen: ab welcher Blockgroesse Variation."""
    ok = [r for r in rows or [] if r.get("homogeneity") is not None]
    if not ok:
        return ""
    first = next((r for r in ok if r["homogeneity"] > HOMOGENEOUS_MAX), None)
    if first is None:
        return ("homogen im Rahmen des Rauschens auf allen geprüften Skalen "
                f"(bis {_scale_name(ok[-1])})")
    rising = (len(ok) > 1 and ok[-1]["homogeneity"] > 1.2 * ok[0]["homogeneity"])
    txt = f"räumliche Variation ab {_scale_name(first)}"
    if rising:
        txt += " - Streuung/Rauschen steigt mit dem Binning (Struktur größer als die Pixel)"
    return txt


def scales_text(rows: List[Dict[str, Any]]) -> str:
    """Eine Zeile je Binning-Stufe (fuer Anzeige/Protokoll)."""
    lines = []
    for r in rows or []:
        name = _scale_name(r)
        if r.get("too_few"):
            lines.append(f"{name}: zu wenige vollständige Blöcke ({r.get('blocks')})")
            continue
        h = r.get("homogeneity")
        if r.get("bin", 1) == 1:
            noise = f"Rauschen {_pct(r.get('noise_cv'))}"
        else:
            noise = (f"Rauschen erwartet {_pct(r.get('white_noise_cv'))} "
                     f"(Nachbarblöcke {_pct(r.get('noise_cv'))})")
        lines.append(
            f"{name}: {r.get('blocks')} {'Pixel' if r.get('bin', 1) == 1 else 'Blöcke'}"
            f" · Streuung {_pct(r.get('pixel_cv'))} · {noise}"
            + (f" · Streuung/Rauschen {h:.2f}" if h is not None else ""))
    return "\n".join(lines)


def thickness_short(th, key: str = "r") -> str:
    """Kompakt: '1×1 +0.12 · 2×2 +0.30 ...' fuer ``key`` der Dicken-Stufen."""
    out = []
    for r in (th or {}).get("scales") or []:
        v = r.get(key)
        if r.get("too_few") or v is None:
            continue
        out.append(f"{r['bin']}×{r['bin']} " + (f"{v:+.2f}" if key == "r" else f"{v:.2f}"))
    return " · ".join(out)


def scales_short(rows: List[Dict[str, Any]]) -> str:
    """Kompakt fuer Tabellen: '1×1 1.1 · 2×2 1.4 · ...'."""
    return " · ".join(f"{r['bin']}×{r['bin']} {r['homogeneity']:.2f}"
                      for r in rows or [] if r.get("homogeneity") is not None)


# ----------------------------------------------------------------------
# Korrelation mit der Dickenkarte (gleiche Bloecke wie scale_analysis)
# ----------------------------------------------------------------------
# Signifikanz-/Staerke-Grenzen fuer das Kurzurteil.
THICK_P_MAX = 0.01
THICK_R2_MIN = 0.25


def binned_pair(Z, N, valid, t, k_ratio: float = 1.0, b: int = 1):
    """``(r_b, t_b)`` je b x b-Block: Verhaeltnis aus SUMMEN der Intensitaeten,
    Dicke gemittelt; nur Bloecke, in denen ALLE Pixel gueltig sind (Verhaelt-
    nis gueltig UND Dicke endlich > 0). Ungueltig = NaN."""
    Z = np.asarray(Z, dtype=float)
    N = np.asarray(N, dtype=float)
    t = np.asarray(t, dtype=float)
    with np.errstate(invalid="ignore"):
        ok = np.asarray(valid, dtype=bool) & np.isfinite(t) & (t > 0)
    b = int(b)
    if b <= 1:
        with np.errstate(divide="ignore", invalid="ignore"):
            r = np.where(ok, k_ratio * Z / np.where(ok, N, 1.0), np.nan)
        return r, np.where(ok, t, np.nan)
    full = bin_blocks(ok, b) >= b * b
    zs = bin_blocks(np.where(ok, Z, 0.0), b)
    ns = bin_blocks(np.where(ok, N, 0.0), b)
    ts = bin_blocks(np.where(ok, t, 0.0), b)
    with np.errstate(divide="ignore", invalid="ignore"):
        r = np.where(full & (ns > 0), k_ratio * zs / ns, np.nan)
    return r, np.where(np.isfinite(r), ts / (b * b), np.nan)


def thickness_trend(r, tb, base: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """Pearson-r (+ p), robuster linearer Trend r = a·t + c (Sigma-Clipping,
    wie die Dicken-Normierung) und das RESIDUUM r − Trend (+ Median, gleiches
    Niveau). ``delta_rel`` = Aenderung des Verhaeltnisses ueber die Dicken-
    spanne P5→P95, relativ zu ``base`` (Bezugswert in den Einheiten von r,
    z. B. der Referenzwert der Normierung; None = Median). None bei zu
    wenigen Werten."""
    from scipy import stats as _st
    from . import quantification as q
    r = np.asarray(r, dtype=float)
    tb = np.asarray(tb, dtype=float)
    m = np.isfinite(r) & np.isfinite(tb)
    x, y = tb[m], r[m]
    if x.size < 3 or np.std(x) == 0 or np.std(y) == 0:
        return None
    pr = _st.pearsonr(x, y)
    fit = q._robust_linear_fit(x, y)
    if fit is None:
        return None
    a, c, _keep = fit
    med = float(np.median(y))
    ref = float(base) if base else med
    resid = np.where(m, r - (a * tb + c) + med, np.nan)
    t5, t95 = (float(v) for v in np.percentile(x, [5, 95]))
    return {"r": float(pr[0]), "p": float(pr[1]), "slope": float(a),
            "intercept": float(c), "n": int(x.size), "t_p5": t5, "t_p95": t95,
            "median": med, "base": ref,
            "delta_rel": (float(a * (t95 - t5) / ref) if ref else float("nan")),
            "residual": resid}


def thickness_scale_analysis(Z, N, valid, t, k_ratio: float = 1.0,
                             bins=BIN_SCALES, pixel=None,
                             norm: Optional[float] = None) -> List[Dict[str, Any]]:
    """Je Binning-Stufe (dieselben Bloecke fuer Verhaeltnis UND Dicke):
    ``r``/``p`` mit der Dicke, ``delta_rel`` (Trend ueber die Dickenspanne),
    Streuung/Rauschen des Verhaeltnisses VOR (``homogeneity``) und NACH Abzug
    des Dickentrends (``homogeneity_detrended``) sowie die Skalen-Kennzahl der
    Dicke selbst (``t_cv``, ``t_homogeneity``). Rauschen wie scale_analysis:
    1x1 aus Nachbarn, Stufe b = Rauschen(1x1)/b. ``norm`` = Bezugswert fuer
    ``delta_rel`` (Referenzwert der Normierung, None = Median je Stufe); r und
    Streuung/Rauschen sind davon unabhaengig."""
    Z = np.asarray(Z, dtype=float)
    t = np.asarray(t, dtype=float)
    if Z.ndim != 2 or t.shape != Z.shape:
        return []
    r1, t1 = binned_pair(Z, N, valid, t, k_ratio, 1)
    noise1 = neighbor_noise_cv(r1)
    tnoise1 = neighbor_noise_cv(t1)
    out: List[Dict[str, Any]] = []
    for b in bins:
        b = int(b)
        if b < 1 or b > min(Z.shape):
            continue
        r, tb = (r1, t1) if b == 1 else binned_pair(Z, N, valid, t, k_ratio, b)
        nb = int(np.isfinite(r).sum())
        row: Dict[str, Any] = {"bin": b, "blocks": nb}
        if pixel and pixel[0]:
            row["size"] = float(pixel[0]) * b
            row["units"] = pixel[1]
        tr = (thickness_trend(r, tb, base=norm)
              if nb >= (MIN_BLOCKS if b > 1 else 3) else None)
        if tr is None:
            row["too_few"] = True
            out.append(row)
            continue
        ref = noise1 / b if np.isfinite(noise1) else float("nan")
        tref = tnoise1 / b if np.isfinite(tnoise1) else float("nan")
        fin = np.isfinite(r)
        pcv = _robust_cv(r[fin])
        pcv_res = _robust_cv(tr["residual"][fin])
        t_cv = _robust_cv(tb[np.isfinite(tb)])

        def _q(num, den):
            return float(num / den) if np.isfinite(den) and den > 0 else None

        row.update({k: tr[k] for k in ("r", "p", "slope", "intercept",
                                       "delta_rel", "t_p5", "t_p95")})
        row.update({"r2": tr["r"] ** 2, "pixel_cv": pcv,
                    "pixel_cv_detrended": pcv_res, "noise_cv": ref,
                    "homogeneity": _q(pcv, ref),
                    "homogeneity_detrended": _q(pcv_res, ref),
                    "t_cv": t_cv, "t_noise_cv": tref,
                    "t_homogeneity": _q(t_cv, tref)})
        out.append(row)
    return out


def thickness_blocks(arrays: Dict[str, Any], b: int = 1) -> Optional[Dict[str, Any]]:
    """Daten fuer Dialog/CSV einer Binning-Stufe aus ``result["_arrays"]``:
    ``ratio``, ``t``, ``residual`` (2D, NaN = ungueltig), ``deviation``
    (Abweichung vom Dickentrend in % des Bezugswerts) und ``trend`` (r, p,
    slope ...). Ist ``arrays["norm"]`` gesetzt (Normierung der Karte), sind
    ``ratio``/``residual``/``trend`` NORMIERT (r / norm) und der Bezugswert
    ist 1 (= der Referenzwert), sonst der Median."""
    if not arrays or arrays.get("t") is None:
        return None
    r, tb = binned_pair(arrays["Z"], arrays["N"], arrays["valid"], arrays["t"],
                       float(arrays.get("k_ratio") or 1.0), int(b))
    norm = arrays.get("norm")
    if norm:
        r = r / float(norm)
    tr = thickness_trend(r, tb, base=1.0 if norm else None)
    out = {"bin": int(b), "ratio": r, "t": tb, "trend": tr,
           "residual": None, "deviation": None, "norm": norm,
           "t_label": arrays.get("t_label") or "t"}
    if tr is not None and tr["base"]:
        out["residual"] = tr["residual"]
        out["deviation"] = (tr["residual"] - tr["median"]) / tr["base"] * 100.0
    return out


def base_text(norm_mode: Optional[str]) -> str:
    """Bezugswert der Dicken-Prozentangaben je Normierung (Genitiv)."""
    return {"factor": "des Referenzwerts",
            "self": "von ΣZ/ΣN"}.get(norm_mode or "none", "des Medians")


def write_blocks_csv(arrays: Dict[str, Any], b: int, path: str,
                     label: str = "Z/N") -> int:
    """Bloecke einer Binning-Stufe als CSV (Semikolon, deutsches Komma):
    Spalte, Zeile, Verhaeltnis, Dicke, Rest nach Dickentrend, Abweichung %."""
    import csv
    d = thickness_blocks(arrays, b)
    if d is None:
        raise ValueError("Keine Dickenkarte.")
    n = 0
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        norm = d.get("norm")
        lab = f"{label} / {float(norm):.4g}" if norm else label
        w.writerow([f"# {label}, Binning {b}×{b}, Dicke {d['t_label']}"
                    + (f", normiert auf {float(norm):.6g}" if norm else "")])
        w.writerow(["Spalte (Block)", "Zeile (Block)", lab, d["t_label"],
                    f"{lab} ohne Dickentrend",
                    "Abweichung vom Trend (% " + ("des Referenzwerts)" if norm
                                                   else "des Medians)")])
        res = d["residual"] if d["residual"] is not None else np.full_like(d["ratio"], np.nan)
        dev = d["deviation"] if d["deviation"] is not None else np.full_like(d["ratio"], np.nan)
        for (iy, ix), v in np.ndenumerate(d["ratio"]):
            if not np.isfinite(v):
                continue
            w.writerow([ix, iy, _fmt(v), _fmt(d["t"][iy, ix]), _fmt(res[iy, ix]),
                        _fmt(dev[iy, ix])])
            n += 1
    return n


def _thickness_checksum(t) -> Optional[str]:
    import hashlib
    if t is None:
        return None
    a = np.nan_to_num(np.asarray(t, dtype=np.float32))
    return hashlib.sha1(a.tobytes()).hexdigest()[:16]


def thickness_map(session: EELSSession, roi: Optional[str], loc=None):
    """Dickenkarte passend zur Verhaeltniskarte: ``(Array, Label)`` oder None
    (ganze Karte bzw. auf den ROI-Ausschnitt zugeschnitten)."""
    from . import quantification as q
    if roi and not (loc and len(loc) == 4):
        return None
    return q.thickness_reference(session, loc=loc if roi else None)


def _p_text(p) -> str:
    if p is None or not np.isfinite(p):
        return "–"
    return "p < 0.001" if p < 0.001 else f"p = {p:.3f}"


def thickness_text(th: Dict[str, Any]) -> str:
    """Zeilen je Binning: Korrelation, Trend, Streuung/Rauschen vorher → nachher."""
    lines = []
    lab = th.get("label") or "t"
    bt = base_text(th.get("norm_mode"))
    for r in th.get("scales") or []:
        name = _scale_name(r)
        if r.get("too_few"):
            lines.append(f"{name}: zu wenige vollständige Blöcke ({r.get('blocks')})")
            continue
        h, hd = r.get("homogeneity"), r.get("homogeneity_detrended")
        th_ = r.get("t_homogeneity")
        lines.append(
            f"{name}: r = {r['r']:+.2f} ({_p_text(r.get('p'))}, {r['blocks']} "
            f"{'Pixel' if r['bin'] == 1 else 'Blöcke'}) · Trend über {lab}-Spanne "
            f"{r['delta_rel']:+.1%} {bt} · Streuung/Rauschen "
            + (f"{h:.2f} → {hd:.2f} ohne Dickentrend" if h is not None and hd is not None
               else "–")
            + f" · {lab}: Streuung {_pct(r.get('t_cv'))}"
            + (f", Streuung/Rauschen {th_:.2f}" if th_ is not None else ""))
    return "\n".join(lines)


def thickness_verdict(th: Dict[str, Any]) -> str:
    """Kurzurteil auf der groessten auswertbaren Binning-Stufe."""
    ok = [r for r in (th or {}).get("scales") or [] if not r.get("too_few")]
    if not ok:
        return ""
    r = ok[-1]
    name = _scale_name(r)
    sig = (r.get("p") is not None and r["p"] < THICK_P_MAX
           and r.get("r2", 0) >= THICK_R2_MIN)
    h, hd = r.get("homogeneity"), r.get("homogeneity_detrended")
    if sig:
        share = "überwiegend" if r["r2"] >= 0.75 else "teilweise"
        txt = (f"dickenabhängig bei {name}: r = {r['r']:+.2f}, die Dicke erklärt "
               f"{share} ({r['r2']:.0%}) die Streuung, Trend {r['delta_rel']:+.1%} "
               f"{base_text(th.get('norm_mode'))} über die Dickenspanne")
        if hd is not None and hd <= HOMOGENEOUS_MAX:
            return txt + " - nach Abzug des Dickentrends homogen im Rahmen des Rauschens"
        if hd is not None:
            return txt + (f" - nach Abzug bleibt Variation über dem Rauschen "
                          f"(Streuung/Rauschen {h:.2f} → {hd:.2f})")
        return txt
    if h is not None and h > HOMOGENEOUS_MAX:
        return (f"keine wesentliche Dickenabhängigkeit bei {name} (r = {r['r']:+.2f})"
                f" - die Variation (Streuung/Rauschen {h:.2f}) kommt nicht von der Dicke")
    return f"keine wesentliche Dickenabhängigkeit bei {name} (r = {r['r']:+.2f})"


def _pct(v) -> str:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return "–"
    return f"{v:.1%}" if np.isfinite(v) else "–"


_STAT_KEYS = ("mean", "median", "std", "cv", "robust_cv", "pixel_cv",
              "noise_cv", "expected_cv", "homogeneity")


def ratio_stats(ratio, ratio_raw=None, rel_sigma=None) -> Dict[str, Any]:
    """Kennzahlen einer Verhaeltniskarte (NaN = ungueltig).

    Karte (``ratio``, ggf. geglaettet): mean/median/std/cv/robust_cv.
    Homogenitaet IMMER auf den ungeglaetteten Pixeln (``ratio_raw``, sonst
    ``ratio``): ``pixel_cv`` (robuste Streuung), ``noise_cv`` (Nachbar-
    Differenzen, :func:`neighbor_noise_cv`), ``expected_cv`` (aus den Fit-σ;
    HyperSpy-σ ignorieren die Kopplung an den Untergrund und sind oft zu
    klein - nur Zusatzinfo), ``homogeneity`` = pixel_cv / noise_cv."""
    r = np.asarray(ratio, dtype=float)
    d = r[np.isfinite(r)]
    out: Dict[str, Any] = {"n": int(d.size)}
    if not d.size:
        out.update({k: float("nan") for k in _STAT_KEYS})
        return out
    mean = float(np.mean(d))
    std = float(np.std(d))
    out.update({"mean": mean, "median": float(np.median(d)), "std": std,
                "cv": std / abs(mean) if mean else float("nan"),
                "robust_cv": _robust_cv(d)})
    raw = np.asarray(ratio_raw if ratio_raw is not None else ratio, dtype=float)
    ok = np.isfinite(raw)
    out["pixel_cv"] = _robust_cv(raw[ok]) if ok.any() else float("nan")
    out["noise_cv"] = neighbor_noise_cv(raw)
    exp = float("nan")
    if rel_sigma is not None:
        rs = np.asarray(rel_sigma, dtype=float)[ok]
        rs = rs[np.isfinite(rs)]
        if rs.size:
            exp = float(np.sqrt(np.median(rs ** 2)))
    out["expected_cv"] = exp
    nc = out["noise_cv"]
    out["homogeneity"] = (float(out["pixel_cv"] / nc)
                          if np.isfinite(nc) and nc > 0 else float("nan"))
    return out


def homogeneity_text(st: Dict[str, Any]) -> str:
    """Kurzurteil: Streuung der Pixel gegen das Pixelrauschen."""
    h = st.get("homogeneity")
    if h is None or not np.isfinite(h):
        return "Homogenität nicht bestimmbar (zu wenige Nachbarpixel)"
    if h <= HOMOGENEOUS_MAX:
        return f"homogen im Rahmen des Pixelrauschens (Streuung/Rauschen = {h:.2f})"
    return (f"Streuung über dem Pixelrauschen (Streuung/Rauschen = {h:.2f}) - "
            "räumliche Variation")


def ratio_label(recipe: Dict[str, Any]) -> str:
    return f"{recipe.get('numerator')}/{recipe.get('denominator')}"


def norm_value(recipe: Dict[str, Any], sum_ratio: float) -> Optional[float]:
    mode = recipe.get("norm") or "none"
    if mode == "self":
        return sum_ratio if np.isfinite(sum_ratio) and sum_ratio else None
    if mode == "factor":
        try:
            f = float(recipe.get("factor"))
        except (TypeError, ValueError):
            return None
        return f if np.isfinite(f) and f != 0 else None
    return None


def compute(session: EELSSession, recipe: Dict[str, Any]) -> Dict[str, Any]:
    """Verhaeltniskarte nach ``recipe`` berechnen.

    Rueckgabe ``{"maps", "ratio", "normalized", "norm_value", "stats",
    "sum_ratio", "loc", "mask", "stamps", "basis", "k_ratio", "warnings",
    "n_kept", "n_below"}``. ``maps`` = Anzeige-Dict (normierte Karte, falls
    normiert, sonst Rohverhaeltnis). Wirft ValueError bei ungueltigem Rezept.
    """
    roi = recipe.get("roi") or None
    model = recipe.get("model")
    num, den = recipe.get("numerator"), recipe.get("denominator")
    if not model or not num or not den:
        raise ValueError("Modell, Zähler und Nenner wählen.")
    if num == den:
        raise ValueError("Zähler und Nenner sind dasselbe Element.")
    if (recipe.get("norm") or "none") not in NORM_MODES:
        raise ValueError(f"Unbekannte Normierung '{recipe.get('norm')}'.")
    v = combos.view(session, roi)
    if model not in v.model_names():
        where = f"ROI '{roi}'" if roi else "der Session"
        raise ValueError(f"Modell '{model}' hat keine Karten in {where}.")
    loc = combos.common_loc(v, [model])
    Z, N, sZ, sN, tpl, basis = _element_data(v, model, num, den)
    shape = Z.shape if Z.ndim == 2 else None
    keep = combos.keep_mask(session, roi, shape, loc) if shape else None
    warnings: List[str] = []
    k_ratio = 1.0
    if recipe.get("use_k"):
        k = k_factors_of(session, roi, model) or {}
        if basis == "at%":
            warnings.append("Kein Live-Modell: Verhältnis aus den gespeicherten "
                            "at%-Karten (k-Faktoren dort schon enthalten).")
        elif num in k and den in k:
            k_ratio = float(k[num]) / float(k[den])
        else:
            warnings.append("Keine k-Faktoren für beide Elemente - ohne k gerechnet.")
    if basis == "at%" and not recipe.get("use_k"):
        warnings.append("Kein Live-Modell: Verhältnis aus den gespeicherten "
                        "at%-Karten, keine Fit-Unsicherheiten.")
    try:
        src = combos.stamp(session, roi, model, v=v).get("data_source")
    except Exception:  # noqa: BLE001
        src = None
    if src == "pca":
        warnings.append("Fit auf PCA-Daten: das Pixelrauschen ist räumlich "
                        "korreliert - die Homogenitäts-Kennzahlen (vor allem je "
                        "Binning) überschätzen die Struktur. Für die Aussage "
                        "ein Modell auf den Rohdaten verwenden.")
    if _same_mlls_component(v, model, num, den):
        warnings.append(f"{num} und {den} stammen aus EINER MLLS-Referenz - das "
                        "Verhältnis ist dann konstant (= das der Referenz).")
    arr = ratio_arrays(Z, N, sZ, sN, keep=keep,
                       min_den_frac=float(recipe.get("min_den_frac") or 0.0),
                       smooth=int(recipe.get("smooth") or 1), k_ratio=k_ratio)
    if not arr["valid"].any():
        raise ValueError("Keine gültigen Pixel (Maske/Nenner-Schwelle zu streng?).")
    st = ratio_stats(arr["ratio"], arr["ratio_raw"], arr["rel_sigma"])
    st["sum_ratio"] = arr["sum_ratio"]
    st["scales"] = scale_analysis(Z, N, arr["valid"], k_ratio,
                                  pixel=_pixel_size(tpl))
    nv = norm_value(recipe, arr["sum_ratio"])
    if (recipe.get("norm") or "none") != "none" and nv is None:
        raise ValueError("Normierung gewählt, aber kein gültiger Faktor.")
    tinfo = thickness_map(session, roi, loc)
    t_arr, t_label = (tinfo if tinfo is not None else (None, None))
    if t_arr is not None and np.shape(t_arr) != Z.shape:
        warnings.append(f"Dickenkarte {np.shape(t_arr)} passt nicht zur Karte "
                        f"{Z.shape} - keine Dicken-Korrelation.")
        t_arr = None
    if t_arr is not None:
        st["thickness"] = {
            "label": t_label, "checksum": _thickness_checksum(t_arr),
            "norm_mode": (recipe.get("norm") or "none") if nv is not None else "none",
            "norm": nv,
            "scales": thickness_scale_analysis(Z, N, arr["valid"], t_arr, k_ratio,
                                               pixel=_pixel_size(tpl), norm=nv)}
    lab = ratio_label(recipe)
    rsig = tpl.deepcopy()
    rsig.data = arr["ratio"]
    rsig.metadata.General.title = f"{lab} ({model})"
    nsig = None
    if nv is not None:
        nsig = tpl.deepcopy()
        nsig.data = arr["ratio"] / nv
        nsig.metadata.General.title = f"{lab} / {nv:.4g} ({model})"
        st["normalized_mean"] = float(np.nanmean(nsig.data))
        st["normalized_sum"] = arr["sum_ratio"] / nv
    disp_name = (f"{lab} normiert" if nsig is not None else lab)
    return {"maps": {disp_name: nsig if nsig is not None else rsig},
            "ratio": rsig, "normalized": nsig, "norm_value": nv,
            "stats": st, "sum_ratio": arr["sum_ratio"], "loc": loc,
            "mask": arr["valid"], "stamps": {model: combos.stamp(session, roi, model, v=v)},
            "basis": basis, "k_ratio": k_ratio, "warnings": warnings,
            "n_kept": arr["n_kept"], "n_below": arr["n_below"],
            # Rohdaten fuer den Dicken-Dialog (nicht gespeichert)
            "_arrays": {"Z": Z, "N": N, "valid": arr["valid"], "t": t_arr,
                        "t_label": t_label, "k_ratio": k_ratio,
                        "norm": nv, "norm_mode": (recipe.get("norm") or "none"),
                        "pixel": _pixel_size(tpl)}}


# ----------------------------------------------------------------------
# Festgehaltene Eintraege
# ----------------------------------------------------------------------
def entries(session: EELSSession) -> List[Dict[str, Any]]:
    if not isinstance(getattr(session, "ratios", None), list):
        session.ratios = []
    return session.ratios


def entries_for(session: EELSSession, roi: Optional[str]) -> List[Dict[str, Any]]:
    """Eintraege einer Datenquelle (None = ganze Karte)."""
    return [e for e in entries(session)
            if ((e.get("recipe") or {}).get("roi") or None) == (roi or None)]


def _now() -> str:
    return _dt.datetime.now().strftime("%Y-%m-%d %H:%M")


def _new_id(session: EELSSession) -> str:
    used = {e.get("id") for e in entries(session)}
    i = 1
    while f"r{i}" in used:
        i += 1
    return f"r{i}"


_KEY_IGNORE = ("factor", "factor_source")


def recipe_key(recipe: Dict[str, Any]) -> str:
    """Gleiches Rezept = gleicher Eintrag. Ein anderer Referenzwert ersetzt
    den Eintrag (neue Referenz), statt einen zweiten anzulegen."""
    r = {k: v for k, v in recipe.items() if k not in _KEY_IGNORE}
    return json.dumps(combos._jsonable(r), sort_keys=True)


def norm_text(recipe: Dict[str, Any], value: Optional[float] = None) -> str:
    mode = recipe.get("norm") or "none"
    if mode == "none":
        return NORM_TEXT["none"]
    if mode == "self":
        return (f"auf eigenen Wert ({value:.4g})" if value is not None
                else NORM_TEXT["self"])
    src = recipe.get("factor_source") or {}
    origin = source_label(src) if src else "manuell"
    f = recipe.get("factor")
    try:
        ftxt = f"{float(f):.4g}"
    except (TypeError, ValueError):
        ftxt = "?"
    return f"auf {ftxt} ({origin})"


def source_label(src: Dict[str, Any]) -> str:
    """Kurztext zur Herkunft eines Referenzwerts."""
    if not src:
        return "manuell"
    if src.get("text") and not src.get("session"):
        return str(src["text"])
    parts = [str(src.get("session") or "?")]
    if src.get("source"):
        parts.append(str(src["source"]))
    if src.get("model"):
        parts.append(str(src["model"]))
    return ", ".join(parts)


def auto_label(e: Dict[str, Any]) -> str:
    r = e.get("recipe") or {}
    src = f"ROI {r['roi']}" if r.get("roi") else combos.WHOLE_LABEL
    txt = f"{src} · {r.get('model')}: {ratio_label(r)}"
    mode = r.get("norm") or "none"
    if mode == "self":
        txt += " · /eigen"
    elif mode == "factor":
        txt += " · /Ref"
    return txt


def hold(session: EELSSession, recipe: Dict[str, Any],
         result: Dict[str, Any], eid: Optional[str] = None) -> Dict[str, Any]:
    """Berechnetes Verhaeltnis (``result`` von :func:`compute`) festhalten.
    Gleiches Rezept bzw. ``eid`` -> ersetzt den Eintrag (Id/Name bleiben)."""
    maps = {"ratio": result["ratio"].deepcopy()}
    if result.get("normalized") is not None:
        maps["normalized"] = result["normalized"].deepcopy()
    e = {"recipe": combos._jsonable(dict(recipe)),
         "loc": list(result["loc"]) if result.get("loc") else None,
         "stamps": combos._jsonable(result.get("stamps") or {}),
         "stats": combos._jsonable(result.get("stats") or {}),
         "norm_value": combos._jsonable(result.get("norm_value")),
         "basis": result.get("basis"),
         "k_ratio": combos._jsonable(result.get("k_ratio")),
         "warnings": list(result.get("warnings") or []),
         "n_below": int(result.get("n_below") or 0),
         "held": _now(), "_maps": maps}
    lst = entries(session)
    key = recipe_key(e["recipe"])
    for i, old in enumerate(lst):
        if (eid and old.get("id") == eid) or (
                not eid and recipe_key(old.get("recipe") or {}) == key):
            e["id"] = old.get("id")
            old_auto = old.get("label") == auto_label(old)
            e["label"] = auto_label(e) if old_auto else old.get("label")
            lst[i] = e
            break
    else:
        e["id"] = _new_id(session)
        e["label"] = auto_label(e)
        lst.append(e)
    r, st = e["recipe"], e["stats"]
    fs = r.get("factor_source") or None
    session.record(
        "ratio_hold", f"Ratio map kept: {e['label']}",
        source=combos.source_text(r.get("roi"), e.get("loc")),
        model=r.get("model"), numerator=r.get("numerator"),
        denominator=r.get("denominator"), basis=e["basis"],
        k_ratio=(e["k_ratio"] if r.get("use_k") else None),
        denominator_threshold_frac=r.get("min_den_frac"),
        smoothing_window=(r.get("smooth") if int(r.get("smooth") or 1) > 1 else None),
        thickness_map=((st.get("thickness") or {}).get("label")),
        thickness_r_by_binning={
            f"{x['bin']}x{x['bin']}": _round(x.get("r"), 3)
            for x in (st.get("thickness") or {}).get("scales") or []
            if not x.get("too_few")} or None,
        spread_to_noise_after_thickness_trend={
            f"{x['bin']}x{x['bin']}": _round(x.get("homogeneity_detrended"), 3)
            for x in (st.get("thickness") or {}).get("scales") or []
            if x.get("homogeneity_detrended") is not None} or None,
        normalization=r.get("norm"),
        normalization_value=e["norm_value"],
        normalization_source=(source_label(fs) if fs else
                              ("manual" if r.get("norm") == "factor" else None)),
        sum_ratio=_round(st.get("sum_ratio")),
        median=_round(st.get("median")),
        pixel_spread_rel=_round(st.get("pixel_cv")),
        neighbor_noise_rel=_round(st.get("noise_cv")),
        fit_sigma_rel=_round(st.get("expected_cv")),
        spread_to_noise=_round(st.get("homogeneity"), 3),
        spread_to_noise_by_binning={
            f"{r['bin']}x{r['bin']}": _round(r.get("homogeneity"), 3)
            for r in st.get("scales") or [] if r.get("homogeneity") is not None}
        or None,
        pixels=st.get("n"), pixels_below_threshold=e["n_below"])
    return e


def _round(v, n=5):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return round(f, n) if np.isfinite(f) else None


def get(session: EELSSession, eid: str) -> Optional[Dict[str, Any]]:
    for e in entries(session):
        if e.get("id") == eid:
            return e
    return None


def remove(session: EELSSession, eid: str) -> None:
    session.ratios = [e for e in entries(session) if e.get("id") != eid]


def maps_of(e: Dict[str, Any]) -> Dict[str, Any]:
    """Anzeige-Dict eines Eintrags (normierte Karte, sonst Rohverhaeltnis)."""
    m = e.get("_maps") or {}
    r = e.get("recipe") or {}
    lab = ratio_label(r)
    if m.get("normalized") is not None:
        return {f"{lab} normiert": m["normalized"]}
    if m.get("ratio") is not None:
        return {lab: m["ratio"]}
    return {}


def status(session: EELSSession, e: Dict[str, Any]):
    """Wie :func:`combos.status`, zusaetzlich: Dickenkarte seit dem Fest-
    halten geaendert (neu bestimmt) -> veraltet."""
    code, reasons = combos.status(session, e)
    old = ((e.get("stats") or {}).get("thickness") or {}).get("checksum")
    if old and code in ("ok", None):
        r = e.get("recipe") or {}
        try:
            tinfo = thickness_map(session, r.get("roi"), e.get("loc"))
        except Exception:  # noqa: BLE001
            tinfo = None
        now = _thickness_checksum(tinfo[0]) if tinfo is not None else None
        if now != old:
            return "stale", list(reasons) + [
                "Dickenkarte geändert" if now else "Dickenkarte fehlt"]
    return code, reasons


def rename_roi(session: EELSSession, old: str, new: str) -> None:
    for e in entries(session):
        r = e.get("recipe") or {}
        if r.get("roi") == old:
            auto = e.get("label") == auto_label(e)
            r["roi"] = new
            if auto:
                e["label"] = auto_label(e)


def rename_model(session: EELSSession, old: str, new: str) -> None:
    for e in entries(session):
        r = e.get("recipe") or {}
        if r.get("model") != old:
            continue
        auto = e.get("label") == auto_label(e)
        r["model"] = new
        e["stamps"] = {(new if m == old else m): s
                       for m, s in (e.get("stamps") or {}).items()}
        if auto:
            e["label"] = auto_label(e)


# ----------------------------------------------------------------------
# Referenzwert (aus dieser oder einer anderen Session)
# ----------------------------------------------------------------------
def reference_of(e: Dict[str, Any], session_name: str = "") -> Dict[str, Any]:
    """Referenz-Beschreibung eines festgehaltenen Eintrags (ΣZ/ΣN + Herkunft)."""
    r = e.get("recipe") or {}
    st = e.get("stats") or {}
    return {"value": _round(st.get("sum_ratio"), 8),
            "session": session_name,
            "entry": e.get("label"),
            "source": combos.source_text(r.get("roi"), e.get("loc")),
            "model": r.get("model"),
            "numerator": r.get("numerator"),
            "denominator": r.get("denominator"),
            "use_k": bool(r.get("use_k")),
            "held": e.get("held")}


def read_references(folder: str) -> List[Dict[str, Any]]:
    """Referenzwerte aus dem Session-Ordner ``folder`` (nur ``ratios.json`` +
    Name aus ``session.json`` - keine Signale). Leere Liste, wenn keine."""
    fpath = os.path.join(folder, RATIOS_FILE)
    if not os.path.exists(fpath):
        return []
    name = os.path.basename(os.path.normpath(folder))
    try:
        with open(os.path.join(folder, "session.json"), "r", encoding="utf-8") as f:
            name = json.load(f).get("name") or name
    except Exception:  # noqa: BLE001
        pass
    with open(fpath, "r", encoding="utf-8") as f:
        raw = json.load(f) or []
    out = []
    for e in raw:
        ref = reference_of(e, name)
        if ref["value"] is not None:
            ref["folder"] = folder
            out.append(ref)
    return out


def matching_references(refs: List[Dict[str, Any]],
                        recipe: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Referenzen mit demselben Zaehler/Nenner (und k-Einstellung) zuerst."""
    def score(ref):
        s = 0
        if ref.get("numerator") == recipe.get("numerator") and \
                ref.get("denominator") == recipe.get("denominator"):
            s -= 2
        if bool(ref.get("use_k")) == bool(recipe.get("use_k")):
            s -= 1
        return s
    return sorted(refs, key=score)


def reference_warnings(ref: Dict[str, Any], recipe: Dict[str, Any]) -> List[str]:
    """Hinweise, wenn die Referenz nicht zum Rezept passt."""
    out = []
    if (ref.get("numerator"), ref.get("denominator")) != \
            (recipe.get("numerator"), recipe.get("denominator")):
        out.append(f"Referenz ist {ref.get('numerator')}/{ref.get('denominator')}, "
                   f"hier {ratio_label(recipe)}.")
    if bool(ref.get("use_k")) != bool(recipe.get("use_k")):
        out.append("Referenz und Karte unterscheiden sich in der k-Kalibrierung.")
    return out


# ----------------------------------------------------------------------
# Export
# ----------------------------------------------------------------------
def _fmt(v) -> str:
    return combos._fmt(v)


def write_csv(session: EELSSession, items: List[Dict[str, Any]], path: str) -> int:
    """Festgehaltene Verhaeltnisse als CSV (Semikolon, deutsches Komma)."""
    import csv
    head = ["Name", "Quelle", "Modell", "Verhältnis", "Σ-Verhältnis", "Median",
            "Mittel", "Std", "Streuung Pixel (rel.)", "Pixelrauschen (rel.)",
            "Streuung/Rauschen", "Streuung/Rauschen je Binning", "Fit-σ (rel.)",
            "Dickenkarte", "r mit Dicke je Binning",
            "Streuung/Rauschen ohne Dickentrend je Binning", "Pixel", "unter Schwelle", "Normierung", "Normierfaktor",
            "k angewandt", "Glätten", "Nenner-Schwelle", "Herkunft", "Status",
            "Festgehalten"]
    n = 0
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(head)
        for e in items:
            r = e.get("recipe") or {}
            st = e.get("stats") or {}
            code, _ = status(session, e)
            w.writerow([e.get("label", ""),
                        combos.source_text(r.get("roi"), e.get("loc")),
                        r.get("model", ""), ratio_label(r),
                        _fmt(st.get("sum_ratio")), _fmt(st.get("median")),
                        _fmt(st.get("mean")), _fmt(st.get("std")),
                        _fmt(st.get("pixel_cv")), _fmt(st.get("noise_cv")),
                        _fmt(st.get("homogeneity")),
                        scales_short(st.get("scales")).replace(".", ","),
                        _fmt(st.get("expected_cv")),
                        (st.get("thickness") or {}).get("label") or "",
                        thickness_short(st.get("thickness"), "r").replace(".", ","),
                        thickness_short(st.get("thickness"),
                                        "homogeneity_detrended").replace(".", ","),
                        st.get("n", ""),
                        e.get("n_below", ""), norm_text(r, e.get("norm_value")),
                        _fmt(e.get("norm_value")),
                        "ja" if r.get("use_k") else "nein",
                        r.get("smooth", 1), _fmt(r.get("min_den_frac")),
                        combos.stamps_text(e), STATUS_TEXT.get(code, ""),
                        e.get("held", "")])
            n += 1
    return n


# ----------------------------------------------------------------------
# Persistenz (ratios.json + ratios/<id>/{ratio,normalized}.hspy)
# ----------------------------------------------------------------------
def save(session: EELSSession, path: str) -> None:
    import shutil
    from .session import _sanitize_signal_metadata
    fpath = os.path.join(path, RATIOS_FILE)
    rdir = os.path.join(path, RATIOS_DIR)
    lst = entries(session)
    if not lst:
        if os.path.exists(fpath):
            os.remove(fpath)
        shutil.rmtree(rdir, ignore_errors=True)
        return
    out, keep_dirs = [], set()
    for e in lst:
        d = {k: v for k, v in e.items() if not str(k).startswith("_")}
        files = {}
        maps = {k: s for k, s in (e.get("_maps") or {}).items() if s is not None}
        if maps:
            edir = os.path.join(rdir, e["id"])
            os.makedirs(edir, exist_ok=True)
            keep_dirs.add(e["id"])
            for key, s in maps.items():
                fname = f"{key}.hspy"
                _sanitize_signal_metadata(s)
                s.save(os.path.join(edir, fname), overwrite=True)
                files[key] = fname
        d["map_files"] = files
        out.append(combos._jsonable(d))
    if os.path.isdir(rdir):
        for name in os.listdir(rdir):
            if name not in keep_dirs:
                shutil.rmtree(os.path.join(rdir, name), ignore_errors=True)
    with open(fpath, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)


def load(session: EELSSession, path: str) -> None:
    session.ratios = []
    fpath = os.path.join(path, RATIOS_FILE)
    if not os.path.exists(fpath):
        return
    import hyperspy.api as hs
    with open(fpath, "r", encoding="utf-8") as f:
        raw = json.load(f)
    for e in raw or []:
        maps = {}
        for key, fname in (e.pop("map_files", None) or {}).items():
            p = os.path.join(path, RATIOS_DIR, e.get("id", ""), fname)
            if os.path.exists(p):
                try:
                    maps[key] = hs.load(p)
                except Exception:  # noqa: BLE001
                    pass
        e["_maps"] = maps
        session.ratios.append(e)
