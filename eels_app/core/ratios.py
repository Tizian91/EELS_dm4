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


def scales_short(rows: List[Dict[str, Any]]) -> str:
    """Kompakt fuer Tabellen: '1×1 1.1 · 2×2 1.4 · ...'."""
    return " · ".join(f"{r['bin']}×{r['bin']} {r['homogeneity']:.2f}"
                      for r in rows or [] if r.get("homogeneity") is not None)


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
    lab = ratio_label(recipe)
    rsig = tpl.deepcopy()
    rsig.data = arr["ratio"]
    rsig.metadata.General.title = f"{lab} ({model})"
    nv = norm_value(recipe, arr["sum_ratio"])
    if (recipe.get("norm") or "none") != "none" and nv is None:
        raise ValueError("Normierung gewählt, aber kein gültiger Faktor.")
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
            "n_kept": arr["n_kept"], "n_below": arr["n_below"]}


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
    return combos.status(session, e)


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
            "Pixel", "unter Schwelle", "Normierung", "Normierfaktor",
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
