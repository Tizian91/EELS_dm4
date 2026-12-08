"""MLLS-Referenzspektrum: gemessene Kantenform statt GOS fuer ausgewaehlte Elemente.

Motivation (MoS2/N): Die GOS-Kanten bilden die Mo-M-Weisslinien nicht ab. Der
Rest landet in der zeitgleich liegenden N-K-Kante -> Schein-N (auf N-freien
Proben ~30 at%). Abhilfe: das Spektrum einer Referenzprobe OHNE das gesuchte
Element (z. B. N0) als EINE skalierbare Komponente (``ScalableFixedPattern``)
ins Modell nehmen - sie bringt Weisslinien und echte Kantenform mit. Die GOS-
Kante von N nimmt dann nur noch auf, was die Probe ZUSAETZLICH hat.

Referenz = gemitteltes Core-Loss der Referenz-Session (optional nur Pixel in
einem t/λ-Fenster) minus Power-Law-Vorkanten-Untergrund minus (gefittete) Nur-
Fit-Kanten (z. B. S, C). Angleichung von Aufloesung + Mehrfachstreuung
(``mode``):

- ``"crossconv"`` (empfohlen): KREUZFALTUNG. Referenz wird mit dem normierten
  Low-Loss der Probe gefaltet, die Probe (HL + LL, einmalig, s.
  :func:`prepare_session`) mit dem normierten Low-Loss der Referenz. Danach
  tragen beide exakt dieselbe Verbreiterung (ZLP_ref ⊗ ZLP_probe + beide
  Plasmonen). Funktioniert auch, wenn die Referenz die SCHLECHTERE Aufloesung
  hat - eine Entfaltung auf die bessere Aufloesung ist dagegen schlecht
  gestellt (Rauschen explodiert).
- ``"deconvolve"`` (alt): Fourier-Ratio-Entfaltung, im Modell mit dem Low-Loss
  der Probe gefaltet. exspy faltet dabei mit einer Gauss-Kurve von der ZLP-
  Breite der REFERENZ zurueck -> Referenz breiter als die Daten.
- ``"none"``: keine Angleichung (nur bei gleicher Dicke + Aufloesung).

Intensitaets-Skala: Die GOS-Intensitaeten der Referenz-Elemente (aus einem Fit
der Referenz) stehen in ``metadata.MLLS.intensities``. Ist die Referenz I0-
normiert (``ll_norm``, Modi crossconv/none mit Low-Loss), gilt in der Probe je
Pixel ``I_el = yscale * I_el,ref * ll_norm / Σ LL(Pixel)`` - so bleibt die
Skala unabhaengig von Strahlstrom/Dwell/Pixelzahl dieselbe wie bei einem GOS-
Fit mit Low-Loss (k-Faktoren gelten). Ohne ``ll_norm`` (alte Referenzen,
entfaltete Referenz): ``I_el = yscale * I_el,ref``.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

COMP_NAME = "MLLS_ref"
SHIFT_LIMIT_EV = 3.0      # max. Energie-Versatz Referenz <-> Probe
_BG_BEFORE_EV = (35.0, 5.0)   # Vorkanten-Fenster: Onset-35 ... Onset-5 eV
MODES = ("crossconv", "deconvolve", "none")
MODE_LABELS = {"crossconv": "kreuzgefaltet", "deconvolve": "entfaltet (Fourier-Ratio)",
               "none": "ohne Angleichung"}
KERNEL_RANGE_EV = (-8.0, 150.0)   # Faltungskern: ZLP + Plasmonen


# ----------------------------------------------------------------------
# Komponenten / Metadaten
# ----------------------------------------------------------------------
def is_reference_component(comp: Any) -> bool:
    return (type(comp).__name__ == "ScalableFixedPattern"
            and str(getattr(comp, "name", "")).startswith("MLLS"))


def reference_components(model: Any) -> List[Any]:
    """Aktive MLLS-Referenzkomponenten eines Modells."""
    if model is None:
        return []
    return [c for c in model
            if is_reference_component(c) and getattr(c, "active", True)]


def reference_info(signal: Any) -> Dict[str, Any]:
    """``metadata.MLLS`` einer Referenz als Dict ({} wenn keine Referenz)."""
    if signal is None:
        return {}
    try:
        md = signal.metadata.get_item("MLLS")
    except Exception:  # noqa: BLE001
        return {}
    if md is None:
        return {}
    return md.as_dictionary() if hasattr(md, "as_dictionary") else dict(md)


def component_info(comp: Any) -> Dict[str, Any]:
    return reference_info(getattr(comp, "signal", None))


def reference_elements(info_or_signal: Any) -> List[str]:
    info = (info_or_signal if isinstance(info_or_signal, dict)
            else reference_info(info_or_signal))
    return list((info.get("intensities") or {}).keys())


def reference_mode(info_or_signal: Any) -> str:
    """'crossconv' | 'deconvolve' | 'none' (alte Referenzen: aus 'deconvolved')."""
    info = (info_or_signal if isinstance(info_or_signal, dict)
            else reference_info(info_or_signal))
    m = info.get("mode")
    if m in MODES:
        return str(m)
    return "deconvolve" if info.get("deconvolved") else "none"


def fixed_shift(info_or_signal: Any) -> Optional[float]:
    """Fest vorgegebener Energie-Versatz (eV) oder None (= frei fitten)."""
    info = (info_or_signal if isinstance(info_or_signal, dict)
            else reference_info(info_or_signal))
    v = info.get("fixed_shift_eV")
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if np.isfinite(v) else None


def _finite(v: Any) -> Optional[float]:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if np.isfinite(v) else None


def describe(signal: Any) -> str:
    """Kurztext fuer die GUI."""
    info = reference_info(signal)
    if not info:
        return "keine Referenz"
    els = reference_elements(info)
    inten = info.get("intensities") or {}
    parts = [f"{info.get('source', '?')} ({info.get('region', '')})",
             f"Elemente {', '.join(els)}",
             MODE_LABELS.get(reference_mode(info), "?")]
    removed = info.get("removed_fit_only")
    if removed is not None and len(removed):
        parts.append("ohne " + ", ".join(str(e) for e in removed))
    tl = _finite(info.get("t_lambda"))
    if tl is not None:
        parts.append(f"t/λ={tl:.2f}")
    try:  # nach .hspy-Laden evtl. ndarray statt Liste
        fr = np.asarray(info.get("fit_ranges_eV"), dtype=float).reshape(-1, 2)
        if fr.size:
            parts.append("Fit " + ", ".join(f"{a:g}-{b:g}" for a, b in fr) + " eV")
    except (TypeError, ValueError):
        pass
    if set(els) >= {"Mo", "S"} and inten.get("Mo"):
        # Das S/Mo der Referenz gilt 1:1 fuer jede Probe, die sie nutzt.
        parts.append(f"S/Mo fix={float(inten.get('S', 0.0)) / float(inten['Mo']):.2f}")
    fs = fixed_shift(info)
    parts.append(f"Versatz fest {fs:+.2f} eV" if fs is not None
                 else "Versatz frei (±%.0f eV)" % SHIFT_LIMIT_EV)
    return ", ".join(parts)


# ----------------------------------------------------------------------
# Pixelauswahl / Faltungskerne
# ----------------------------------------------------------------------
def _nav_shape(session: Any) -> Optional[Tuple[int, int]]:
    """(Zeilen, Spalten) des 2D-SI, sonst None."""
    sig = getattr(session, "signal_hl", None)
    if sig is None or sig.axes_manager.navigation_dimension != 2:
        return None
    nx, ny = sig.axes_manager.navigation_shape[:2]
    return int(ny), int(nx)


def _tlambda_array(session: Any, shape: Tuple[int, int]) -> Optional[np.ndarray]:
    t = getattr(session, "thickness_tlambda", None)
    if t is None:
        return None
    a = np.squeeze(np.asarray(t.data, dtype=float))
    if a.shape == shape:
        return a
    if a.T.shape == shape:
        return a.T
    return None


def reference_pixel_mask(session: Any,
                         tl_range: Optional[Sequence[float]] = None,
                         roi: Optional[Tuple[int, int, int, int]] = None,
                         use_exclusion: bool = True
                         ) -> Tuple[Optional[np.ndarray], Dict[str, Any]]:
    """Pixel, ueber die gemittelt wird -> ``(mask | None, stats)``.

    ``tl_range=(lo, hi)``: nur Pixel mit lo <= t/λ <= hi (braucht eine
    Dickenkarte). Zweck: Referenz und Probe mit aehnlicher Mehrfachstreuung
    vergleichen und dicke/duenne Ausreisser (z. B. Saeulen) weglassen.
    ``roi=(x0, y0, x1, y1)`` (inklusive) und der Pixel-Ausschluss
    (:mod:`.exclusion`) werden zusaetzlich angewandt. ``None`` als Maske = SI
    ohne 2D-Navigation (einzelnes Spektrum/Linie) -> alles mitteln.
    """
    shape = _nav_shape(session)
    if shape is None:
        if tl_range:
            raise ValueError("t/λ-Fenster braucht ein 2D-Spektrumbild.")
        return None, {"n_pixels": None, "n_total": None, "t_lambda": float("nan"),
                      "t_lambda_window": None, "region": "alle Pixel"}
    ny, nx = shape
    mask = np.ones(shape, dtype=bool)
    region = []
    if roi is not None:
        x0, y0, x1, y1 = (int(round(v)) for v in roi)
        a, b = sorted((x0, x1))
        c, d = sorted((y0, y1))
        r = np.zeros(shape, dtype=bool)
        r[max(0, c):min(ny, d + 1), max(0, a):min(nx, b + 1)] = True
        mask &= r
        region.append(f"x {a}-{b}, y {c}-{d}")
    if use_exclusion:
        from . import exclusion
        keep = exclusion.keep_mask(session, shape)
        if keep is not None:
            mask &= keep
            region.append("ohne ausgeschl. Pixel")
    t = _tlambda_array(session, shape)
    if tl_range:
        lo, hi = sorted(float(v) for v in tl_range)
        if t is None:
            raise ValueError(
                f"Session '{getattr(session, 'name', '?')}' hat keine Dickenkarte "
                "(t/λ) - dort zuerst in der Vorverarbeitung die Dicke bestimmen und "
                "speichern, oder das t/λ-Fenster abschalten.")
        mask &= np.isfinite(t) & (t >= lo) & (t <= hi)
        region.insert(0, f"t/λ {lo:.2f}–{hi:.2f}")
    n = int(mask.sum())
    if n == 0:
        raise ValueError("Keine Pixel in der Auswahl (t/λ-Fenster/ROI/Ausschluss "
                         "pruefen).")
    tl_mean = float(np.nanmean(t[mask])) if t is not None else float("nan")
    region.append(f"{n}/{ny * nx} Pixel")
    return mask, {"n_pixels": n, "n_total": ny * nx, "t_lambda": tl_mean,
                  "t_lambda_window": ([float(min(tl_range)), float(max(tl_range))]
                                      if tl_range else None),
                  "region": ", ".join(region)}


def zlp_fwhm(axis: np.ndarray, y: np.ndarray) -> float:
    """FWHM des ZLP (lineare Interpolation an der halben Hoehe)."""
    axis = np.asarray(axis, dtype=float)
    y = np.asarray(y, dtype=float)
    w = np.abs(axis) < 10.0
    if not w.any():
        return float("nan")
    idx = np.where(w)[0]
    i = int(idx[np.argmax(y[idx])])
    half = y[i] / 2.0
    j = i
    while j > 0 and y[j] > half:
        j -= 1
    k = i
    while k < y.size - 1 and y[k] > half:
        k += 1
    if j == i or k == i:
        return float("nan")
    xl = np.interp(half, [y[j], y[j + 1]], [axis[j], axis[j + 1]])
    xr = np.interp(half, [y[k], y[k - 1]], [axis[k], axis[k - 1]])
    return float(xr - xl)


def ll_kernel(ll_mean: Any, krange: Sequence[float] = KERNEL_RANGE_EV
              ) -> Dict[str, Any]:
    """Normierter Faltungskern aus einem (gemittelten) Low-Loss-Spektrum.

    ``k`` = LL im Fenster ``krange`` (ZLP + Plasmonen, negative Werte -> 0),
    auf Summe 1 normiert; ``off`` = Index des ersten Kern-Kanals relativ zu
    0 eV (negativ). ``ll_sum`` = Summe des GANZEN Low-Loss (I0-Skala, wie sie
    exspy bei der Faltung mit dem unnormierten Low-Loss verwendet).
    """
    ax = np.asarray(ll_mean.axes_manager.signal_axes[0].axis, dtype=float)
    scale = float(ll_mean.axes_manager.signal_axes[0].scale)
    raw = np.asarray(ll_mean.data, dtype=float)
    y = np.clip(raw, 0.0, None)
    lo, hi = float(krange[0]), float(krange[1])
    if lo >= 0 or hi <= 0:
        raise ValueError("Faltungskern muss 0 eV einschliessen (z. B. -8 … 150 eV).")
    m = (ax >= lo) & (ax <= hi)
    if int(m.sum()) < 3:
        raise ValueError("Low-Loss deckt den Kern-Bereich nicht ab.")
    k = y[m]
    s = float(k.sum())
    if not np.isfinite(s) or s <= 0:
        raise ValueError("Low-Loss-Kern ist leer.")
    first = int(np.argmax(m))
    zero = int(np.argmin(np.abs(ax)))
    return {"k": k / s, "off": first - zero, "scale": scale,
            "range": [lo, hi], "zlp_fwhm": zlp_fwhm(ax, raw),
            "ll_sum": float(np.nansum(raw))}


def _resample_kernel(k: np.ndarray, off: int, scale: float,
                     new_scale: float) -> Tuple[np.ndarray, int]:
    """Kern auf eine andere Kanalbreite umrechnen (Summe bleibt 1)."""
    k = np.asarray(k, dtype=float)
    if abs(float(scale) - float(new_scale)) < 1e-9 * max(1.0, abs(scale)):
        return k, int(off)
    e = (int(off) + np.arange(k.size)) * float(scale)
    i0 = int(np.ceil(e[0] / new_scale))
    i1 = int(np.floor(e[-1] / new_scale))
    e_new = np.arange(i0, i1 + 1) * float(new_scale)
    k_new = np.clip(np.interp(e_new, e, k), 0.0, None)
    s = float(k_new.sum())
    if s <= 0:
        raise ValueError("Kern laesst sich nicht auf die Kanalbreite umrechnen.")
    return k_new / s, i0


def convolve_energy(data: np.ndarray, k: np.ndarray, off: int,
                    pad: str = "edge", chunk: int = 512) -> np.ndarray:
    """Faltet entlang der letzten Achse: ``out[i] = Σ_t data[i-(t+off)] k[t]``.

    Energieachse bleibt unveraendert (Kern um 0 eV zentriert). An den Achsen-
    enden wird mit dem Mittel der 5 Randkanaele (``pad="edge"``) bzw. mit 0
    fortgesetzt - sonst fehlte am Achsenanfang die Plasmon-Faltung der
    (nicht gemessenen) Intensitaet darunter.
    """
    from scipy.signal import fftconvolve

    data = np.asarray(data)
    k = np.asarray(k, dtype=float)
    n = data.shape[-1]
    flat = data.reshape(-1, n).astype(float, copy=False)
    n_left = max(0, k.size - 1 + int(off))
    n_right = max(0, -int(off))
    out = np.empty(flat.shape, dtype=float)
    for s in range(0, flat.shape[0], max(1, int(chunk))):
        blk = flat[s:s + chunk]
        if pad == "edge":
            left = np.repeat(blk[:, :5].mean(axis=1, keepdims=True), n_left, axis=1)
            right = np.repeat(blk[:, -5:].mean(axis=1, keepdims=True), n_right, axis=1)
        else:
            left = np.zeros((blk.shape[0], n_left))
            right = np.zeros((blk.shape[0], n_right))
        padded = np.concatenate([left, blk, right], axis=1)
        full = fftconvolve(padded, k[None, :], axes=-1)
        a = n_left - int(off)
        out[s:s + chunk] = full[:, a:a + n]
    return out.reshape(data.shape)


def _convolve_signal(sig: Any, k: np.ndarray, off: int, scale: float) -> None:
    """Faltet ein HyperSpy-Signal IN PLACE (Datentyp: Gleitkomma bleibt)."""
    sc = float(sig.axes_manager.signal_axes[0].scale)
    kk, oo = _resample_kernel(k, off, scale, sc)
    arr = np.asarray(sig.data)
    dtype = arr.dtype if np.issubdtype(arr.dtype, np.floating) else np.float32
    sig.data = convolve_energy(arr, kk, oo).astype(dtype, copy=False)


# ----------------------------------------------------------------------
# Referenz erzeugen
# ----------------------------------------------------------------------
def _master_intensities(model: Any, elements: List[str]) -> Dict[str, float]:
    from .quantification import _edge_components
    out: Dict[str, float] = {}
    for c in _edge_components(model):
        if c.element in elements and getattr(c.intensity, "twin", None) is None:
            out[c.element] = out.get(c.element, 0.0) + float(c.intensity.value)
    return out


def _sample_kernel(sample_session: Any, krange: Sequence[float]) -> Dict[str, Any]:
    """Kern aus dem ORIGINAL-Low-Loss der Probe (nach einer Kreuzfaltung aus
    ``session.crossconv`` - das aktuelle LL traegt dann schon den Ref.-Kern)."""
    from . import quantification as q
    from . import exclusion
    cc = getattr(sample_session, "crossconv", None) or {}
    if cc.get("kernel_sample") is not None:
        return {"k": np.asarray(cc["kernel_sample"], dtype=float),
                "off": int(cc["kernel_sample_off"]),
                "scale": float(cc["kernel_sample_scale"]),
                "range": list(cc.get("kernel_range_eV") or krange),
                "zlp_fwhm": float(cc.get("zlp_fwhm_sample_eV", float("nan"))),
                "ll_sum": float(cc["ll_sum_sample"])}
    if sample_session is None or not getattr(sample_session, "has_ll", False):
        raise ValueError("Kreuzfaltung braucht das Low-Loss der PROBE (aktuelle "
                         "Session) - bitte Low-Loss laden.")
    shape = _nav_shape(sample_session)
    keep = exclusion.keep_mask(sample_session, shape) if shape else None
    ll = q.masked_mean_spectrum(sample_session.signal_ll, keep)
    return ll_kernel(ll, krange)


def make_reference(ref_session: Any, elements: List[str],
                   fit_only: Optional[List[str]] = None,
                   roi: Optional[Tuple[int, int, int, int]] = None,
                   deconvolve: bool = True,
                   mode: Optional[str] = None,
                   tl_range: Optional[Sequence[float]] = None,
                   use_exclusion: bool = True,
                   sample_session: Any = None,
                   kernel_range: Sequence[float] = KERNEL_RANGE_EV,
                   composition: Optional[Dict[str, float]] = None,
                   calib_fit_ranges: Optional[List[List[float]]] = None,
                   **fit_kwargs) -> Any:
    """Erzeugt ein MLLS-Referenzspektrum aus einer Referenz-Session.

    ``elements``: Elemente, die die Referenz VERTRITT (z. B. ``["Mo"]``).
    ``fit_only``: Elemente, die in der Referenz mitgefittet und dann ABGEZOGEN
    werden (z. B. S, C) - die Referenz enthaelt danach nur ``elements``.
    ``mode``: "crossconv" (empfohlen, braucht ``sample_session``), "deconvolve",
    "none"; ``None`` -> aus ``deconvolve`` (Altverhalten).
    ``tl_range``/``roi``/``use_exclusion``: welche Referenz-Pixel gemittelt
    werden (s. :func:`reference_pixel_mask`).
    ``composition``: bekannte Zusammensetzung der Referenz (z. B. ``{"Mo": 33.3,
    "S": 66.7}``) -> k-Faktoren in ``metadata.MLLS.calibration`` (Referenz-
    Elemente UND Nur-Fit-Elemente der Referenz zaehlen, z. B. S).
    ``calib_fit_ranges``: eigener Fitbereich (z. B. ``[[130, 215]]``) fuer die
    Kompositions-Elemente, die NICHT von der Referenz vertreten werden (S): Die
    Referenz-Session wird darin mit reinen GOS-Kanten gefittet - exakt wie das
    S-Modell der Probe. Nur so ist I_S(Referenz) mit I_S(Probe) vergleichbar
    (S/Mo_Probe = 2 · (I_S,Probe/I_S,Ref) / yscale); die Mo-GOS-Intensitaet der
    Referenz kuerzt sich dabei heraus.
    ``fit_kwargs``: wie ``quantification._fit_roi_model`` (gos, fit_ranges,
    use_low_loss, beam_energy, ..., free_edge_onsets) - fuer die GOS-
    Intensitaeten der Referenz (at%-Skala).
    """
    from . import quantification as q

    explicit_mode = mode in MODES
    if not explicit_mode:   # Altverhalten: ohne Low-Loss still nicht entfalten
        mode = ("deconvolve" if deconvolve and getattr(ref_session, "has_ll", False)
                else "none")
    elements = [e for e in elements if e]
    fit_only = [e for e in (fit_only or []) if e and e not in elements]
    if not elements:
        raise ValueError("Mindestens ein Referenz-Element angeben (z. B. Mo).")
    if not ref_session.has_hl:
        raise ValueError("Referenz-Session hat kein High-Loss-Signal.")
    if getattr(ref_session, "crossconv", None):
        raise ValueError("Die Referenz-Session ist selbst kreuzgefaltet - bitte "
                         "die Session der Referenz VOR der Kreuzfaltung verwenden.")

    fit_kwargs = dict(fit_kwargs)
    fit_kwargs.pop("reference", None)
    fit_kwargs.pop("method", None)
    # Ohne Fitbereich liefe der GOS-Fit ueber die GANZE Achse (inkl. ZLP-
    # Auslaeufer ab ~60 eV bis ~700 eV, ein PowerLaw dafuer) -> die gespeicherten
    # Intensitaeten und damit das S/Mo JEDER Probe, die diese Referenz nutzt,
    # werden falsch (gemessen: 0.27 statt 1.43). Daher Pflicht.
    if not fit_kwargs.get("fit_ranges"):
        raise ValueError(
            "Kein Fitbereich eingetragen - die Referenz-Intensitaeten (und damit "
            "das S/Mo aller Proben mit dieser Referenz) waeren ueber die ganze "
            "Energieachse gefittet und unbrauchbar. Bitte im Quantifizierungs-"
            "Reiter einen Fitbereich eintragen (z. B. 130-470).")
    if mode in ("crossconv", "deconvolve") and not ref_session.has_ll:
        raise ValueError("Referenz-Session hat kein Low-Loss - Kreuzfaltung/"
                         "Entfaltung nicht moeglich (Modus 'ohne Angleichung').")
    if mode == "crossconv":
        # I0-freie GOS-Intensitaeten (Fit mit Low-Loss) - die Probe wird ebenso
        # mit (gefaltetem) Low-Loss gefittet, sonst passen die Skalen nicht.
        fit_kwargs["use_low_loss"] = True
    uses_ll = bool(fit_kwargs.get("use_low_loss", True)) and ref_session.has_ll

    mask, stats = reference_pixel_mask(ref_session, tl_range=tl_range, roi=roi,
                                       use_exclusion=use_exclusion)
    model, hl = q._fit_roi_model(ref_session, 0, 0, 0, 0, elements + fit_only,
                                 mask=mask, **fit_kwargs)
    intens = _master_intensities(model, elements)
    fo_intens = _master_intensities(model, fit_only)
    missing = [e for e in elements if e not in intens]
    if missing:
        raise ValueError(f"Keine Kante fuer {missing} im Referenz-Fit.")
    onsets = {el: q._edge_onset_of(model, el) for el in elements}
    first = min(onsets.values())
    # Untergrund-Fenster VOR der ersten Kante ALLER gefitteten Elemente (inkl.
    # Nur-Fit): Bei einer Mo-only-Referenz (S als Nur-Fit) laege ein Fenster vor
    # Mo-M4,5 mitten im S-L2,3-Kontinuum -> S wuerde doppelt abgezogen
    # (Power-Law ueber dem S-Auslaeufer UND S-GOS).
    all_onsets = [first]
    for el in fit_only:
        try:
            all_onsets.append(q._edge_onset_of(model, el))
        except ValueError:
            pass
    fr_lo = min(float(a) for a, _b in fit_kwargs["fit_ranges"])
    bg_first = min([o for o in all_onsets if o > fr_lo + 10.0] or [first])

    ax = np.asarray(hl.axes_manager.signal_axes[0].axis, dtype=float)
    y = np.asarray(hl.data, dtype=float)
    lo = max(float(ax[0]), bg_first - _BG_BEFORE_EV[0])
    hi = bg_first - _BG_BEFORE_EV[1]
    if hi - lo < 5.0:
        raise ValueError(
            f"Kein Vorkanten-Fenster vor {bg_first:.0f} eV im Spektrum "
            f"(Achse beginnt bei {ax[0]:.0f} eV).")
    net = y - q._powerlaw_background(ax, y, lo, hi)
    if fit_only:
        comps = [c for c in model if getattr(c, "element", None) in fit_only]
        if comps:
            net = net - np.nan_to_num(np.asarray(
                q._model_as_signal(model, comps).data, dtype=float))
    zero_below = first - _BG_BEFORE_EV[1]
    net[ax < zero_below] = 0.0

    ll_ref = q.masked_mean_spectrum(ref_session.signal_ll, mask) \
        if ref_session.has_ll else None
    ref = hl.deepcopy()
    ref.data = net.copy()
    extra: Dict[str, Any] = {}
    deconvolved = False
    if mode == "deconvolve":
        lax = ll_ref.axes_manager.signal_axes[0]
        same_scale = abs(float(lax.scale) - float(hl.axes_manager.signal_axes[0].scale)) < 1e-6
        d = ref.fourier_ratio_deconvolution(ll_ref) if same_scale else None
        dd = np.asarray(d.data, dtype=float) if d is not None else None
        if dd is not None and dd.shape == net.shape and np.all(np.isfinite(dd)):
            dd[ax < zero_below] = 0.0
            # Normierung: exspy faltet im Modell mit dem UNNORMIERTEN Low-Loss
            # (Faktor ~I0). Die entfaltete Referenz so skalieren, dass sie -
            # mit dem Low-Loss der REFERENZ gefaltet - wieder das Roh-Netto-
            # spektrum ergibt. Dann ist yscale=1 <=> Referenz-Probe selbst und
            # yscale*I_ref bleibt auf der GOS-Intensitaetsskala.
            lld = np.asarray(ll_ref.data, dtype=float)
            z = int(np.argmin(np.abs(np.asarray(lax.axis, dtype=float))))
            conv = np.convolve(dd, lld)[z:z + dd.size]
            w = ax > zero_below
            f = float(np.sum(conv[w]) / np.sum(net[w])) if np.sum(net[w]) else 0.0
            if np.isfinite(f) and f > 0:
                ref.data = dd / f
                deconvolved = True
        if not deconvolved:
            raise ValueError("Fourier-Ratio-Entfaltung fehlgeschlagen (Kanalbreite "
                             "LL/HL verschieden?) - Kreuzfaltung verwenden.")
        extra["zlp_fwhm_reference_eV"] = zlp_fwhm(
            np.asarray(lax.axis, dtype=float), np.asarray(ll_ref.data, dtype=float))
    elif mode == "crossconv":
        kr = ll_kernel(ll_ref, kernel_range)
        ks = _sample_kernel(sample_session, kernel_range)
        hsc = float(hl.axes_manager.signal_axes[0].scale)
        k_s, off_s = _resample_kernel(ks["k"], ks["off"], ks["scale"], hsc)
        conv = convolve_energy(net, k_s, off_s, pad="edge")
        # I0-Normierung: Referenz auf Σ LL_ref = 1 bringen, auf die Probenskala
        # Σ LL_probe(Mittel) heben -> yscale ~ N_probe/N_ref, je Pixel mit
        # ll_norm/Σ LL(Pixel) korrigiert (reference_values/-maps).
        ref.data = conv * (ks["ll_sum"] / kr["ll_sum"])
        extra.update({
            "ll_norm": float(ks["ll_sum"]),
            "kernel_ref": np.asarray(kr["k"], dtype=float),
            "kernel_ref_off": int(kr["off"]),
            "kernel_ref_scale": float(kr["scale"]),
            "kernel_range_eV": [float(v) for v in kernel_range],
            "kernel_sample_source": str(getattr(sample_session, "name", "") or ""),
            "zlp_fwhm_reference_eV": float(kr["zlp_fwhm"]),
            "zlp_fwhm_sample_eV": float(ks["zlp_fwhm"]),
        })
    elif uses_ll:
        # Ohne Angleichung, aber I0-frei skalieren (Fit mit Low-Loss).
        ll_sum = float(np.nansum(np.asarray(ll_ref.data, dtype=float)))
        extra["ll_norm"] = ll_sum
    ref.metadata.General.title = f"MLLS-Referenz ({getattr(ref_session, 'name', '')})"
    info = {
        "source": str(getattr(ref_session, "name", "") or ""),
        "region": stats["region"],
        "n_pixels": stats["n_pixels"] if stats["n_pixels"] is not None else -1,
        "elements": list(elements),
        "intensities": {k: float(v) for k, v in intens.items()},
        "fit_only_intensities": {k: float(v) for k, v in fo_intens.items()},
        "onsets_eV": {k: float(v) for k, v in onsets.items()},
        "first_onset_eV": float(first),
        "bg_window_eV": [float(lo), float(hi)],
        "removed_fit_only": list(fit_only),
        "mode": mode,
        "deconvolved": bool(deconvolved),
        "gos": str(fit_kwargs.get("gos", "dft")),
        "fit_ranges_eV": [[float(a), float(b)] for a, b in fit_kwargs["fit_ranges"]],
        "t_lambda": stats["t_lambda"],
        **extra,
    }
    if stats["t_lambda_window"]:
        info["t_lambda_window"] = list(stats["t_lambda_window"])
    if composition:
        allint = {**info["intensities"], **info["fit_only_intensities"]}
        cal_els = [str(e) for e in composition if e not in elements]
        cal_txt = "reference fit"
        if calib_fit_ranges and cal_els:
            ckw = {**fit_kwargs, "fit_ranges": [[float(a), float(b)]
                                                for a, b in calib_fit_ranges]}
            cm, _ = q._fit_roi_model(ref_session, 0, 0, 0, 0, cal_els, mask=mask,
                                     **ckw)
            allint.update(_master_intensities(cm, cal_els))
            cal_txt = "GOS-only fit " + ", ".join(
                f"{a:g}-{b:g}" for a, b in ckw["fit_ranges"]) + " eV"
        k = q.calibration_factors(allint, {str(e): float(v)
                                           for e, v in composition.items()})
        if k:
            info["calibration"] = {
                "reference_at": {str(e): float(v) for e, v in composition.items()},
                "k_factors": k,
                "intensities": {e: float(allint[e]) for e in k},
                "intensity_source": cal_txt}
            if calib_fit_ranges and cal_els:
                info["calibration"]["fit_ranges_eV"] = [
                    [float(a), float(b)] for a, b in calib_fit_ranges]
    ref.metadata.set_item("MLLS", info)
    return ref


def with_fixed_shift(reference: Any, value: Optional[float]) -> Any:
    """Kopie der Referenz mit festem Energie-Versatz (``None`` = wieder frei)."""
    new = reference.deepcopy()
    info = reference_info(new)
    if value is None:
        info.pop("fixed_shift_eV", None)
    else:
        info["fixed_shift_eV"] = float(value)
    new.metadata.set_item("MLLS", info)   # ersetzt den ganzen MLLS-Knoten
    return new


# ----------------------------------------------------------------------
# Kreuzfaltung der Probe
# ----------------------------------------------------------------------
def _same_kernel(cc: Dict[str, Any], info: Dict[str, Any]) -> bool:
    try:
        a = np.asarray(cc.get("kernel_ref"), dtype=float)
        b = np.asarray(info.get("kernel_ref"), dtype=float)
        return (a.shape == b.shape and int(cc.get("kernel_ref_off")) ==
                int(info.get("kernel_ref_off"))
                and abs(float(cc.get("kernel_ref_scale")) -
                        float(info.get("kernel_ref_scale"))) < 1e-9
                and np.allclose(a, b, rtol=1e-6, atol=1e-12))
    except (TypeError, ValueError):
        return False


def prepare_session(session: Any, reference: Any) -> bool:
    """Probe fuer eine kreuzgefaltete Referenz vorbereiten (idempotent).

    Faltet HL + LL (+ PCA-HL) der Probe EINMALIG in place mit dem normierten
    Low-Loss-Kern der Referenz und merkt sich das in ``session.crossconv``
    (inkl. Original-Probenkern + Σ LL fuer weitere Referenzen). Alle Modelle
    der Session sehen danach die gefalteten Daten; GOS-Kanten bleiben
    konsistent, da sie mit dem ebenfalls gefalteten Low-Loss gefaltet werden.
    Rueckgabe True, wenn jetzt gefaltet wurde. Fehler, wenn die Probe schon mit
    einem ANDEREN Kern gefaltet ist (dann Rohdaten neu laden).
    """
    info = reference_info(reference)
    if reference_mode(info) != "crossconv":
        return False
    cc = getattr(session, "crossconv", None) or {}
    if cc:
        if _same_kernel(cc, info):
            return False
        raise ValueError(
            "Die Probe ist bereits mit dem Low-Loss einer ANDEREN Referenz "
            f"kreuzgefaltet ({cc.get('reference_source', '?')}, "
            f"{cc.get('reference_region', '')}). Fuer eine andere Referenz bzw. "
            "ein anderes t/λ-Fenster die Rohdaten neu laden (oder die Session "
            "von vor der Kreuzfaltung oeffnen).")
    if not (getattr(session, "has_hl", False) and getattr(session, "has_ll", False)):
        raise ValueError("Kreuzfaltung braucht High- UND Low-Loss der Probe.")
    if session.thickness_tlambda is None:
        session.add_log("Hinweis: Keine Dickenkarte - nach der Kreuzfaltung ist "
                        "t/λ nicht mehr bestimmbar (Low-Loss traegt dann auch die "
                        "Referenz-Streuung).")
    krange = list(info.get("kernel_range_eV") or KERNEL_RANGE_EV)
    ks = _sample_kernel(session, krange)   # Original, VOR dem Falten
    kr = np.asarray(info["kernel_ref"], dtype=float)
    off = int(info["kernel_ref_off"])
    sc = float(info["kernel_ref_scale"])
    for name in ("signal_hl", "signal_ll", "signal_hl_pca"):
        sig = getattr(session, name, None)
        if sig is not None:
            _convolve_signal(sig, kr, off, sc)
    if getattr(session, "_pca_signal", None) is not None:
        session._pca_signal = None   # Zerlegung passt nicht mehr -> verwerfen
    session.crossconv = {
        "kernel_ref": [float(v) for v in kr], "kernel_ref_off": off,
        "kernel_ref_scale": sc, "kernel_range_eV": [float(v) for v in krange],
        "reference_source": info.get("source"),
        "reference_region": info.get("region"),
        "kernel_sample": [float(v) for v in ks["k"]],
        "kernel_sample_off": int(ks["off"]),
        "kernel_sample_scale": float(ks["scale"]),
        "ll_sum_sample": float(ks["ll_sum"]),
        "zlp_fwhm_sample_eV": float(ks["zlp_fwhm"]),
        "zlp_fwhm_reference_eV": _finite(info.get("zlp_fwhm_reference_eV")),
    }
    fr = _finite(info.get("zlp_fwhm_reference_eV"))
    fs = _finite(ks["zlp_fwhm"])
    session.add_log(
        "Kreuzfaltung: HL+LL der Probe mit dem normierten Low-Loss der Referenz "
        f"'{info.get('source', '?')}' ({info.get('region', '')}) gefaltet, Kern "
        f"{krange[0]:g}…{krange[1]:g} eV"
        + (f"; ZLP-FWHM Referenz {fr:.2f} eV, Probe {fs:.2f} eV" if fr and fs else "")
        + ". Dicke/Dekonvolution sind ab jetzt gesperrt.")
    session.record(
        "cross_convolution",
        "Cross-convolution with the reference low-loss (resolution and plural-"
        "scattering matching for the MLLS reference)",
        method="sample HL and LL convolved with the normalised mean low-loss of "
               "the reference; reference core-loss convolved with the normalised "
               "mean low-loss of the sample",
        reference=info.get("source"), reference_pixels=info.get("region"),
        kernel_range_eV=[float(v) for v in krange],
        zlp_fwhm_reference_eV=fr, zlp_fwhm_sample_eV=fs)
    return True


def check_low_loss(reference: Any, low_loss: Any) -> None:
    """I0-normierte Referenz braucht das Low-Loss im Modell (Σ LL je Pixel)."""
    if reference is None:
        return
    info = reference_info(reference)
    if info.get("ll_norm") is not None and low_loss is None:
        raise ValueError(
            "Diese MLLS-Referenz ist auf das Low-Loss normiert (Kreuzfaltung bzw. "
            "Fit mit Low-Loss) - bitte 'Low-Loss einbeziehen' einschalten.")


# ----------------------------------------------------------------------
# Modell
# ----------------------------------------------------------------------
def set_convolution(model: Any) -> None:
    """Entfaltete Referenz -> mit dem Low-Loss der Probe falten; sonst nicht
    (sie traegt die Mehrfachstreuung schon - bei Kreuzfaltung die der Probe
    UND der Referenz, wie die gefaltete Probe). Nach dem Laden noetig
    (``convolved`` wird von HyperSpy nicht mitgespeichert)."""
    has_ll = getattr(model, "low_loss", None) is not None
    for c in reference_components(model):
        c.convolved = (reference_mode(component_info(c)) == "deconvolve") and has_ll


def attach(model: Any, reference: Any, shift_free: bool = True) -> Any:
    """Haengt die Referenz als ``ScalableFixedPattern`` an das Modell.

    Ist in der Referenz ein fester Versatz hinterlegt (δ-Scan), wird er
    gesetzt und NICHT gefittet."""
    from hyperspy.components1d import ScalableFixedPattern

    info = reference_info(reference)
    if not info:
        raise ValueError("Kein gueltiges MLLS-Referenzspektrum (metadata.MLLS fehlt).")
    comp = ScalableFixedPattern(reference, interpolate=True)
    comp.name = COMP_NAME
    comp.xscale.free = False
    fs = fixed_shift(info)
    comp.shift.free = bool(shift_free) and fs is None
    comp.shift.bmin, comp.shift.bmax = -SHIFT_LIMIT_EV, SHIFT_LIMIT_EV
    if fs is not None:
        comp.shift.value = fs
    model.append(comp)
    set_convolution(model)
    return comp


def _bg_window(model: Any, info: Dict[str, Any]) -> Tuple[float, float]:
    """Vorkanten-Fenster vor der ERSTEN Kante im Modell (Referenz ODER GOS-
    Kante, z. B. S-L2,3 vor einer Mo-only-Referenz), innerhalb des Fitbereichs."""
    from .quantification import _edge_components
    ax = np.asarray(model.axis.axis, dtype=float)
    try:
        sw = np.asarray(model._channel_switches, dtype=bool)
        start = float(ax[sw][0]) if sw.any() else float(ax[0])
    except Exception:  # noqa: BLE001
        start = float(ax[0])
    cands = [float(info.get("first_onset_eV", ax[0] + 40.0))]
    for c in _edge_components(model):
        try:
            cands.append(float(c.onset_energy.value))
        except Exception:  # noqa: BLE001
            continue
    inside = [o for o in cands if o > start + 10.0]
    # Faengt der Fitbereich erst HINTER dem Referenz-Onset an (z. B. N-Modell
    # 345-525 eV mit Mo-Referenz ab 227 eV), enthaelt die Referenz schon im
    # Bereich Struktur (Mo-M3 ab ~389 eV) -> Fenster direkt am Bereichsanfang,
    # hoechstens 30 eV breit.
    hi = min([o - _BG_BEFORE_EV[1] for o in inside] + [start + 30.0])
    lo = max(start, hi - (_BG_BEFORE_EV[0] - _BG_BEFORE_EV[1]))
    if hi - lo < 3.0:
        hi = lo + 3.0
    return lo, hi


def init_parameters(model: Any, only_current: bool = True) -> None:
    """Startwerte: Power-Law aus dem Vorkanten-Fenster, ``yscale`` aus dem
    Verhaeltnis (Daten - Untergrund)/Referenz kurz hinter dem ersten Onset.
    Ohne gute Startwerte laeuft der (nicht-smart) Fit leicht weg."""
    from .quantification import _mean_spectrum, _powerlaw_background

    comps = reference_components(model)
    if not comps:
        return
    info = component_info(comps[0])
    lo, hi = _bg_window(model, info)
    for b in model:
        if type(b).__name__ == "PowerLaw" and b.active:
            b.estimate_parameters(model.signal, lo, hi, only_current=only_current)
    # yscale-Start aus dem Mittelspektrum (linear -> ein Wert reicht als Start)
    sig = model.signal if not only_current else None
    if sig is not None:
        mean = _mean_spectrum(sig)
        y = np.asarray(mean.data, dtype=float)
    else:
        y = np.asarray(model.signal._get_current_data(), dtype=float)
    ax = np.asarray(model.axis.axis, dtype=float)
    first = float(info.get("first_onset_eV", ax[0]))
    net = y - _powerlaw_background(ax, y, lo, hi)
    for c in comps:
        rax = np.asarray(c.signal.axes_manager.signal_axes[0].axis, dtype=float)
        rw = (rax > first + 10) & (rax < first + 150)
        w = (ax > first + 10) & (ax < first + 150)
        r = float(np.mean(c.signal.data[rw])) if rw.any() else 0.0
        a0 = float(np.mean(net[w]) / r) if (w.any() and r > 0) else 1.0
        if not np.isfinite(a0) or a0 <= 0:
            a0 = 1.0
        c.yscale.value = a0
        if not only_current:
            c.yscale.map["values"][:] = a0
            c.yscale.map["is_set"][:] = True
            c.shift.map["values"][:] = c.shift.value
            c.shift.map["is_set"][:] = True


def fit_single(model: Any, delta: Optional[float] = None
               ) -> Tuple[Dict[str, float], float]:
    """Fit eines EINZELspektrums mit Referenz: Startwerte, gebundener Fit mit
    freiem Energie-Versatz (±3 eV) - ODER fester Versatz aus der Referenz
    (δ-Scan) -, Versatz fixieren, optional Onset-Grid fuer die GOS-Kanten,
    Schluss-Fit. Rueckgabe ``(onset_shifts, ref_shift_eV)``."""
    from .quantification import _grid_calibrate_onsets

    comps = reference_components(model)
    fs = fixed_shift(component_info(comps[0])) if comps else None
    if fs is not None:
        for c in comps:
            c.shift.value = fs
            c.shift.free = False
    init_parameters(model, only_current=True)
    if fs is None:
        for c in comps:
            c.shift.free = True
        model.fit(bounded=True)
        for c in comps:
            c.shift.free = False
    else:
        model.fit()
    shifts = _grid_calibrate_onsets(model, delta) if (delta and delta > 0) else {}
    model.fit()
    return shifts, (float(comps[0].shift.value) if comps else 0.0)


def fit_once(model: Any) -> None:
    """Pixel-Fit eines Modells mit Referenz (``smart_fit`` taugt hier nicht:
    sein Untergrund-Schritt fittet bis zur ersten GOS-Kante - quer durch die
    Referenzkanten)."""
    model.fit()


# ----------------------------------------------------------------------
# Intensitaeten (fuer at%)
# ----------------------------------------------------------------------
def _ll_sum_current(model: Any) -> Optional[float]:
    ll = getattr(model, "low_loss", None)
    if ll is None:
        return None
    data = np.asarray(ll.data, dtype=float)
    if data.ndim > 1:
        idx = tuple(int(i) for i in model.axes_manager.indices[::-1])
        data = data[idx]
    s = float(np.nansum(data))
    return s if np.isfinite(s) and s > 0 else None


def _ll_factor(model: Any, info: Dict[str, Any]) -> float:
    """``ll_norm / Σ LL(aktuelles Pixel)`` (1.0 ohne I0-Normierung)."""
    norm = _finite(info.get("ll_norm"))
    if norm is None:
        return 1.0
    s = _ll_sum_current(model)
    return norm / s if s else 1.0


def _ll_factor_map(model: Any, info: Dict[str, Any], shape) -> np.ndarray:
    norm = _finite(info.get("ll_norm"))
    ll = getattr(model, "low_loss", None)
    if norm is None or ll is None:
        return np.ones(shape, dtype=float)
    s = np.nansum(np.asarray(ll.data, dtype=float), axis=-1)
    with np.errstate(divide="ignore", invalid="ignore"):
        f = np.where(s > 0, norm / s, np.nan)
    return f.reshape(shape) if f.size == int(np.prod(shape)) else np.ones(shape)


def reference_values(model: Any) -> Dict[str, Tuple[float, float]]:
    """``{element: (I, sigma_I)}`` am aktuellen Pixel: ``yscale * I_ref`` (ggf.
    × ``ll_norm/Σ LL``)."""
    out: Dict[str, Tuple[float, float]] = {}
    for c in reference_components(model):
        info = component_info(c)
        f = _ll_factor(model, info)
        a = float(c.yscale.value) * f
        sa = c.yscale.std
        sa = float(sa) * f if sa is not None else 0.0
        for el, iref in (info.get("intensities") or {}).items():
            v, s = out.get(el, (0.0, 0.0))
            out[el] = (v + a * float(iref), float(np.hypot(s, sa * float(iref))))
    return out


def reference_intensity_maps(model: Any) -> Dict[str, Tuple[Any, np.ndarray]]:
    """``{element: (Signal2D I, std-Array)}`` ueber die Karte."""
    out: Dict[str, Tuple[Any, np.ndarray]] = {}
    for c in reference_components(model):
        info = component_info(c)
        ys = c.yscale.as_signal()
        f = _ll_factor_map(model, info, np.shape(ys.data))
        ys.data = np.asarray(ys.data, dtype=float) * f
        std = np.asarray(c.yscale.map["std"], dtype=float) * f
        for el, iref in (info.get("intensities") or {}).items():
            m = ys * float(iref)
            m.metadata.General.title = f"{el} Intensitaet (MLLS)"
            if el in out:
                prev, pstd = out[el]
                out[el] = (prev + m, np.hypot(pstd, std * float(iref)))
            else:
                out[el] = (m, std * float(iref))
    return out


def record_info(reference: Any) -> Dict[str, Any]:
    """Kompakte, englisch benannte Protokoll-Parameter."""
    info = reference_info(reference)
    if not info:
        return {}
    out = {"mlls_reference_source": info.get("source"),
           "mlls_reference_region": info.get("region"),
           "mlls_reference_elements": reference_elements(info),
           "mlls_reference_mode": reference_mode(info),
           "mlls_reference_deconvolved": bool(info.get("deconvolved")),
           "mlls_reference_bg_window_eV": info.get("bg_window_eV"),
           "mlls_reference_removed": info.get("removed_fit_only") or None,
           "mlls_reference_t_lambda": info.get("t_lambda"),
           "mlls_reference_shift_fixed_eV": fixed_shift(info)}
    tw = info.get("t_lambda_window")
    if tw is not None and len(tw):
        out["mlls_reference_t_lambda_window"] = [float(v) for v in tw]
    if reference_mode(info) == "crossconv":
        out["mlls_reference_kernel_range_eV"] = info.get("kernel_range_eV")
    if info.get("ll_norm") is not None:
        out["mlls_reference_i0_normalised"] = True
    return out


# ----------------------------------------------------------------------
# δ-Scan: Abhaengigkeit des Ergebnisses vom Energie-Versatz
# ----------------------------------------------------------------------
def xcorr_shift(sample_mean: Any, reference: Any, window: Sequence[float],
                bg_window: Optional[Sequence[float]] = None,
                search: float = 2.5, step: float = 0.02,
                smooth_channels: float = 2.0) -> Tuple[float, float]:
    """Versatz δ (eV), um den die Referenz verschoben werden muss, damit ihre
    Kantenflanke im ``window`` zur Probe passt (Kreuzkorrelation der
    Ableitungen, wie scan.py der Skript-Auswertung). Rueckgabe ``(δ, r)``.

    Unabhaengige Anker fuer δ, die NICHT vom N-Fit abhaengen - z. B. die Mo-M3-
    Flanke (389–396 eV) unterhalb des N-K-Onsets.
    """
    from scipy.ndimage import gaussian_filter1d
    from .quantification import _powerlaw_background

    lo, hi = float(min(window)), float(max(window))
    ax_s = np.asarray(sample_mean.axes_manager.signal_axes[0].axis, dtype=float)
    y_s = np.asarray(sample_mean.data, dtype=float)
    if bg_window is None:
        bg_window = (lo - 45.0, lo - 3.0)
    net_s = y_s - _powerlaw_background(ax_s, y_s, *bg_window)
    ax_r = np.asarray(reference.axes_manager.signal_axes[0].axis, dtype=float)
    y_r = np.asarray(reference.data, dtype=float)
    d_s = np.gradient(gaussian_filter1d(net_s, smooth_channels), ax_s)
    d_r = np.gradient(gaussian_filter1d(y_r, smooth_channels), ax_r)
    grid = np.arange(lo, hi, float(np.median(np.diff(ax_s))) / 2.0)
    if grid.size < 5:
        raise ValueError(f"Anker-Fenster {lo:g}-{hi:g} eV zu schmal.")
    target = np.interp(grid, ax_s, d_s)
    best = (0.0, -np.inf)
    for s in np.arange(-search, search + step / 2, step):
        cand = np.interp(grid, ax_r + s, d_r)
        if np.std(cand) == 0 or np.std(target) == 0:
            continue
        r = float(np.corrcoef(cand, target)[0, 1])
        if r > best[1]:
            best = (float(s), r)
    return best


def shift_scan(session: Any, elements: List[str], reference: Any,
               shifts: Sequence[float], gos: str = "dft",
               fit_ranges: Optional[List[List[float]]] = None,
               use_low_loss: bool = True, exclude: Optional[List[str]] = None,
               k_factors: Optional[Dict[str, float]] = None,
               anchor_windows: Optional[List[Sequence[float]]] = None,
               beam_energy: Optional[float] = None,
               convergence_angle: Optional[float] = None,
               collection_angle: Optional[float] = None,
               progress_cb: Optional[Callable[[int, int], None]] = None,
               **_ignored) -> Dict[str, Any]:
    """Fittet das Mittelspektrum der Probe fuer jeden Versatz δ (fest) und
    liefert χ² + at% je δ, dazu die Kreuzkorrelations-Anker.

    Zweck: Der Versatz der Referenz ist mit der N-Menge entartet (N/S aendert
    sich hier um ~0.12/eV). Statt ihn blind frei zu fitten, sieht man so, wie
    stark das Ergebnis an δ haengt und ob χ²-Minimum und die unabhaengigen
    Kanten-Anker zusammenpassen; dann δ fest vorgeben.
    """
    from . import exclusion
    from . import quantification as q

    if not getattr(session, "has_hl", False):
        raise ValueError("Kein High-Loss-Signal geladen.")
    prepare_session(session, reference)
    shape = _nav_shape(session)
    keep = exclusion.keep_mask(session, shape) if shape else None
    hl = q.masked_mean_spectrum(session.signal_hl, keep)
    ll = (q.masked_mean_spectrum(session.signal_ll, keep)
          if use_low_loss and session.has_ll else None)
    check_low_loss(reference, ll)
    mp = {k: v for k, v in (("beam_energy", beam_energy),
                            ("convergence_angle", convergence_angle),
                            ("collection_angle", collection_angle)) if v}
    if mp:
        hl.set_microscope_parameters(**mp)
    try:
        hl.elements = set()
        hl.subshells = set()
        hl.metadata.set_item("Sample.elements", [])
    except Exception:  # noqa: BLE001
        pass
    ref_els = reference_elements(reference)
    hl.add_elements(tuple(e for e in elements if e not in ref_els))
    model = hl.create_model(low_loss=ll, GOS=gos)
    if fit_ranges:
        axis = hl.axes_manager.signal_axes[0].axis
        lo, hi = float(axis.min()), float(axis.max())
        clean = [(max(float(a), lo), min(float(b), hi)) for a, b in fit_ranges
                 if min(float(b), hi) > max(float(a), lo)]
        if clean:
            model.set_signal_range(*clean[0])
            for a, b in clean[1:]:
                model.add_signal_range(a, b)
    comp = attach(model, reference, shift_free=False)
    rows = []
    shifts = [float(s) for s in shifts]
    for i, d in enumerate(shifts):
        comp.shift.value = d
        comp.shift.free = False
        init_parameters(model, only_current=True)
        model.fit()
        chisq = float(np.ravel(np.asarray(model.chisq.data, dtype=float))[0])
        at, at_sd = q.model_composition(model, exclude=exclude, k_factors=k_factors)
        rows.append({"shift": d, "chisq": chisq, "at": at, "at_std": at_sd})
        if progress_cb is not None:
            progress_cb(i + 1, len(shifts))
    anchors = []
    for w in anchor_windows or []:
        try:
            s, r = xcorr_shift(hl, reference, w)
            anchors.append({"window": [float(min(w)), float(max(w))],
                            "shift": s, "r": r})
        except Exception as exc:  # noqa: BLE001
            anchors.append({"window": [float(min(w)), float(max(w))],
                            "shift": float("nan"), "r": float("nan"),
                            "error": str(exc)})
    chis = np.array([r["chisq"] for r in rows])
    best = float(shifts[int(np.nanargmin(chis))]) if rows else float("nan")
    if len(rows) >= 3:   # Parabel durch die 3 Punkte um das Minimum
        j = int(np.nanargmin(chis))
        j = min(max(j, 1), len(rows) - 2)
        x = np.array(shifts[j - 1:j + 2])
        p = np.polyfit(x, chis[j - 1:j + 2], 2)
        if p[0] > 0:
            v = -p[1] / (2 * p[0])
            if x[0] <= v <= x[-1]:
                best = float(v)
    result = {"rows": rows, "anchors": anchors, "best_shift": best,
              "reference": reference_info(reference).get("source"),
              "elements": list(elements)}
    session.add_log(
        "δ-Scan MLLS-Referenz: χ²-Minimum bei δ=%+.2f eV" % best
        + ("; Anker " + ", ".join(
            f"{a['window'][0]:g}-{a['window'][1]:g} eV: {a['shift']:+.2f} eV"
            for a in anchors if np.isfinite(a["shift"])) if anchors else ""))
    session.record("mlls_shift_scan", "Sensitivity of the composition to the "
                   "energy offset of the MLLS reference",
                   shifts_eV=[shifts[0], shifts[-1], len(shifts)] if shifts else None,
                   chisq_min_shift_eV=best,
                   anchors=[{"window_eV": a["window"], "shift_eV": a["shift"]}
                            for a in anchors] or None)
    return result
