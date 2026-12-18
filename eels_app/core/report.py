"""Auswertungs-Zusammenfassung: was an den Daten gemacht wurde (fuer Paper).

GUI-unabhaengig. Baut aus dem AKTUELLEN Zustand der Session (Signale,
Modelle, Parameter) und dem strukturierten Verarbeitungsprotokoll
(``session.processing``, s. ``EELSSession.record``) eine Zusammenfassung:

- ``build_report(session)``  -> JSON-faehiges Dict (``processing.json``)
- ``report_markdown(rep)``    -> deutsche Markdown-Seite (``summary.md``)
- ``methods_text(rep)``       -> englischer Methods-Textbaustein

Der Zustand ist massgeblich (funktioniert auch fuer aeltere Sessions ohne
Protokoll); das Protokoll liefert Details, die nicht im Zustand stehen
(z. B. Onset-Verschiebungen, Dicken-λ-Quelle, ELNES-Methode) und den Ablauf.

Liest Modelle/Signale -> NICHT waehrend einer Berechnung aufrufen (HyperSpy
ist nicht thread-sicher; die GUI prueft ``busy``).
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import platform
import re
from typing import Any, Dict, List, Optional

import numpy as np

from . import metadata as meta

_PACKAGES = ("hyperspy", "exspy", "rosettasciio", "numpy", "scipy")

_GOS_TEXT = {
    "dft": "DFT-calculated generalised oscillator strengths (GOSH database "
           "distributed with eXSpy)",
    "dirac": "relativistic (Dirac) generalised oscillator strengths (GOSH "
             "database distributed with eXSpy)",
    "hydrogenic": "hydrogenic generalised oscillator strengths",
    "Hartree-Slater": "Hartree-Slater generalised oscillator strengths",
}


# ----------------------------------------------------------------------
# Helfer
# ----------------------------------------------------------------------
def software_versions() -> Dict[str, str]:
    """Versionen der Auswerte-Software (fuer die Reproduzierbarkeit)."""
    import importlib.metadata as im

    out = {"python": platform.python_version()}
    for pkg in _PACKAGES:
        try:
            out[pkg] = im.version(pkg)
        except Exception:  # noqa: BLE001
            pass
    return out


def _records(session, step: str, model: Optional[str] = None) -> List[Dict]:
    out = []
    for r in getattr(session, "processing", None) or []:
        if r.get("step") != step:
            continue
        if model is not None and r.get("model", model) != model:
            continue
        out.append(r)
    return out


def _last(session, step: str, model: Optional[str] = None) -> Optional[Dict]:
    recs = _records(session, step, model)
    return recs[-1] if recs else None


def _ranges_from_switches(model) -> List[List[float]]:
    """Zusammenhaengende Fit-Bereiche (eV) aus den Kanal-Schaltern des Modells."""
    try:
        sw = np.asarray(model._channel_switches, dtype=bool).ravel()
        axis = np.asarray(model.axis.axis, dtype=float)
    except Exception:  # noqa: BLE001
        return []
    if sw.size != axis.size or not sw.any():
        return []
    out, start = [], None
    for i, on in enumerate(sw):
        if on and start is None:
            start = i
        if (not on or i == sw.size - 1) and start is not None:
            end = i if on else i - 1
            out.append([round(float(axis[start]), 2), round(float(axis[end]), 2)])
            start = None
    return out


def _fmt_ranges(ranges) -> str:
    if not ranges or isinstance(ranges, str):
        return str(ranges or "full range")
    return ", ".join(f"{a:g}–{b:g}" for a, b in ranges)


def _fmt_time(t: float) -> str:
    """0.909 -> '0.909 s', 0.05 -> '50 ms', 5e-6 -> '5 µs'."""
    if t >= 1.0:
        return f"{t:.3g} s"
    if t >= 1e-3:
        return f"{t * 1e3:.3g} ms" if t < 0.1 else f"{t:.3g} s"
    return f"{t * 1e6:.3g} µs"


def _num(v) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if np.isfinite(f) else None


# ----------------------------------------------------------------------
# Bausteine
# ----------------------------------------------------------------------
def acquisition_section(session, rows=None) -> Dict[str, Any]:
    """Messparameter (Datei + manuell) als {key: {...}}."""
    ll = getattr(session, "signal_ll", None)
    hl = getattr(session, "signal_hl", None)
    if ll is None and hl is None:
        return {}
    fw = None
    if ll is not None:
        try:
            fw = meta.zlp_fwhm(ll)
        except Exception:  # noqa: BLE001
            fw = None
    if rows is None:
        res = dict(getattr(session, "results", None) or {})
        rows = meta.overview(ll, hl, res, fw,
                             getattr(session, "manual_metadata", None))
    out = {}
    for r in rows:
        out[r.key] = {"label": r.label, "section": r.section, "level": r.level,
                      "value": r.final, "low_loss": r.ll.value,
                      "high_loss": r.hl.value, "manual": r.manual,
                      "note": r.note}
    # Zahlen fuer den Methods-Text (sprachneutral)
    sig = hl if hl is not None else ll
    nums: Dict[str, Any] = {}
    try:
        md = sig.metadata
        nums["beam_energy_keV"] = _num(md.get_item(
            "Acquisition_instrument.TEM.beam_energy"))
        nums["convergence_mrad"] = _num(md.get_item(
            "Acquisition_instrument.TEM.convergence_angle"))
        nums["collection_mrad"] = _num(md.get_item(
            "Acquisition_instrument.TEM.Detector.EELS.collection_angle"))
        ax = sig.axes_manager.signal_axes[0]
        nums["dispersion_eV"] = float(ax.scale)
        nums["energy_range_eV"] = [float(ax.offset),
                                   float(ax.offset + ax.scale * (ax.size - 1))]
        nav = sig.axes_manager.navigation_axes
        nums["si_shape"] = [int(a.size) for a in nav]
        info = meta.acquisition_info(sig)
        for k in ("exposure", "pixel_size", "beam_current"):
            if k in info:
                nums[k] = info[k].num
    except Exception:  # noqa: BLE001
        pass
    if fw:
        nums["zlp_fwhm_eV"] = [fw["mean"], fw["std"]]
    out["_numbers"] = nums
    return out


def preprocessing_section(session) -> Dict[str, Any]:
    """ZLP, Dicke, Dekonvolution, PCA, Plasmon - Zustand + Protokoll."""
    out: Dict[str, Any] = {}
    rec = _last(session, "load")
    out["files"] = {"low_loss": getattr(session, "path_ll", None),
                    "high_loss": getattr(session, "path_hl", None)}
    if rec and rec["params"].get("intensity_calibration"):
        out["files"]["velox_intensity_calibration"] = \
            rec["params"]["intensity_calibration"]
    if getattr(session, "zlp_aligned", False):
        r = _last(session, "align_zlp")
        out["zlp_alignment"] = dict(r["params"]) if r else {
            "window_eV": getattr(session, "zlp_range", None),
            "calibrate_energy_axis": getattr(session, "calibrated", None)}
    res = getattr(session, "results", None) or {}
    if res.get("t_lambda_mean") is not None:
        r = _last(session, "thickness")
        th = dict(r["params"]) if r else {}
        th.setdefault("method", "log-ratio")
        th.setdefault("t_lambda_mean", res.get("t_lambda_mean"))
        if res.get("t_lambda_std") is not None:
            th.setdefault("t_lambda_std", res.get("t_lambda_std"))
        if res.get("t_mean_nm") is not None:
            th.setdefault("t_mean_nm", res.get("t_mean_nm"))
            th.setdefault("mean_free_path_nm", getattr(session, "mean_free_path", None))
            th.setdefault("density_g_cm3", getattr(session, "density", None))
        out["thickness"] = {k: v for k, v in th.items() if v is not None}
    if getattr(session, "deconv_range", None):
        r = _last(session, "deconvolution")
        out["deconvolution"] = dict(r["params"]) if r else {
            "method": "Fourier-log", "range_eV": session.deconv_range}
    pca = getattr(session, "pca_params", None) or {}
    if pca.get("n_components"):
        out["pca"] = dict(pca)
    cc = getattr(session, "crossconv", None) or {}
    if cc:
        r = _last(session, "cross_convolution")
        out["cross_convolution"] = dict(r["params"]) if r else {
            "reference": cc.get("reference_source"),
            "reference_pixels": cc.get("reference_region"),
            "kernel_range_eV": cc.get("kernel_range_eV"),
            "zlp_fwhm_reference_eV": cc.get("zlp_fwhm_reference_eV"),
            "zlp_fwhm_sample_eV": cc.get("zlp_fwhm_sample_eV")}
    if res.get("avg_plasmon_energy") is not None:
        r = _last(session, "plasmon")
        out["plasmon"] = dict(r["params"]) if r else {
            "plasmon_energy_mean_eV": res.get("avg_plasmon_energy"),
            **(getattr(session, "plasmon_params", None) or {})}
    return out


def model_section(session, name: str) -> Dict[str, Any]:
    """Ein Quant-Modell: Zustand (live Modell + quant_params) + Protokoll."""
    mi = session.get_model_instance(name)
    qp = dict(mi.quant_params or {})
    info: Dict[str, Any] = {
        "name": name,
        "elements_quantified": list(qp.get("elements") or
                                    [e for e in mi.elements
                                     if e not in (mi.fit_only_elements or [])]),
        "elements_fit_only": list(mi.fit_only_elements or
                                  qp.get("fit_only_elements") or []),
        "data_source": "PCA-denoised" if mi.source_signal == "pca" else "raw",
        "gos": qp.get("gos"),
        "fine_structure": qp.get("fine_structure"),
        "low_loss_convolution": qp.get("use_low_loss"),
        "fit_mode": ("explicit two-step (background window, then edges)"
                     if qp.get("explicit") else "simultaneous (background + edges)"),
        "fit_method": qp.get("method"),
        "onset_grid_delta_eV": qp.get("free_edge_onsets"),
        "microscope_parameters_override": {
            k: qp.get(k) for k in ("beam_energy", "convergence_angle",
                                   "collection_angle") if qp.get(k)},
    }
    cal = qp.get("calibration") or {}
    if isinstance(cal, dict) and (cal.get("k_factors") or cal.get("reference")):
        info["calibration"] = cal
    build = _last(session, "build_model", name)
    if build:
        p = build["params"]
        for k in ("edges", "background", "fit_ranges_eV", "onset_shifts_eV",
                  "beam_energy", "convergence_angle", "collection_angle"):
            if p.get(k) is not None:
                info.setdefault(k, p[k])
        if info.get("gos") is None:
            info["gos"] = p.get("gos")
        if info.get("low_loss_convolution") is None:
            info["low_loss_convolution"] = p.get("low_loss_convolution")
        ref = {k[len("mlls_reference_"):]: v for k, v in p.items()
               if k.startswith("mlls_reference_") and v is not None}
        if p.get("mlls_reference_shift_eV") is not None:
            ref["shift_eV"] = p["mlls_reference_shift_eV"]
        if ref and qp.get("mlls", True):
            info["mlls_reference"] = ref
    model = mi.model
    if model is not None:
        try:
            edges = [c for c in model if hasattr(c, "onset_energy")
                     and hasattr(c, "intensity")]
            info["edges"] = [c.name for c in edges]
            info["edge_onsets_eV"] = {c.name: round(float(c.onset_energy.value), 2)
                                      for c in edges}
            info["background"] = ", ".join(
                type(c).__name__ for c in model
                if type(c).__name__ in ("PowerLaw", "Polynomial", "Exponential",
                                        "Offset")) or "none"
            info["low_loss_convolution"] = bool(
                getattr(model, "low_loss", None) is not None
                and getattr(model, "convolved", False))
            info["fine_structure"] = any(
                getattr(c, "fine_structure_active", False) for c in edges)
            rng = _ranges_from_switches(model)
            if rng:
                info["fit_ranges_eV"] = rng
            md = model.signal.metadata
            info["beam_energy"] = md.get_item("Acquisition_instrument.TEM.beam_energy")
            info["convergence_angle"] = md.get_item(
                "Acquisition_instrument.TEM.convergence_angle")
            info["collection_angle"] = md.get_item(
                "Acquisition_instrument.TEM.Detector.EELS.collection_angle")
            info["n_spectra"] = int(model.axes_manager.navigation_size or 1)
        except Exception:  # noqa: BLE001
            pass
    fit = _last(session, "fit_map", name) or _last(session, "fit_explicit", name)
    if fit:
        info["fit"] = dict(fit["params"])
    maps = None
    for r in reversed(_records(session, "maps", name)):
        if r["params"].get("kind") == "at%":
            maps = r["params"]
            break
    if maps is None and mi.maps:
        try:
            titles = " ".join(str(m.metadata.General.title) for m in mi.maps.values())
            if "at%" in titles:
                maps = {"kind": "at%",
                        "mean": {el: float(np.nanmean(m.data)) for el, m in mi.maps.items()},
                        "std": {el: float(np.nanstd(m.data)) for el, m in mi.maps.items()}}
        except Exception:  # noqa: BLE001
            maps = None
    if maps:
        info["composition_at_percent"] = {
            el: [maps["mean"][el], (maps.get("std") or {}).get(el)]
            for el in maps.get("mean", {})}
        if maps.get("excluded_from_at_percent"):
            info["excluded_from_at_percent"] = maps["excluded_from_at_percent"]
        if maps.get("k_factors"):
            info["k_factors_used"] = maps["k_factors"]
    info = {k: _plain(v) for k, v in info.items()}
    return {k: v for k, v in info.items() if not _is_empty(v)}


def _plain(v: Any) -> Any:
    """numpy -> Python (nach dem Laden sind Metadaten/Parameter oft numpy)."""
    if isinstance(v, np.ndarray):
        return v.tolist()
    if isinstance(v, np.generic):
        return v.item()
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    return v


def _is_empty(v: Any) -> bool:
    return v is None or (isinstance(v, (dict, list, tuple, str)) and len(v) == 0)


def ratio_section(session) -> List[Dict[str, Any]]:
    """Festgehaltene Verhaeltniskarten (core/ratios.py) - ohne Karten."""
    from . import combos as _combos
    from . import ratios as _ratios
    out = []
    for e in _ratios.entries(session):
        r = e.get("recipe") or {}
        st = e.get("stats") or {}
        fs = r.get("factor_source") or None
        out.append({
            "label": e.get("label"),
            "source": _combos.source_text(r.get("roi"), e.get("loc")),
            "model": r.get("model"),
            "ratio": _ratios.ratio_label(r),
            "numerator": r.get("numerator"), "denominator": r.get("denominator"),
            "basis": e.get("basis"),
            "k_ratio": e.get("k_ratio") if r.get("use_k") else None,
            "denominator_threshold_frac": r.get("min_den_frac"),
            "smoothing_window": r.get("smooth"),
            "normalization": r.get("norm"),
            "normalization_value": e.get("norm_value"),
            "normalization_source": (_ratios.source_label(fs) if fs else None),
            "normalization_text": _ratios.norm_text(r, e.get("norm_value")),
            "sum_ratio": st.get("sum_ratio"), "median": st.get("median"),
            "pixel_spread_rel": st.get("pixel_cv"),
            "neighbor_noise_rel": st.get("noise_cv"),
            "fit_sigma_rel": st.get("expected_cv"),
            "spread_to_noise": st.get("homogeneity"),
            "spread_to_noise_by_binning": {
                f"{s['bin']}x{s['bin']}": s.get("homogeneity")
                for s in st.get("scales") or []
                if s.get("homogeneity") is not None} or None,
            "scale_verdict": _ratios.scale_verdict(st.get("scales") or []) or None,
            "thickness_map": (st.get("thickness") or {}).get("label"),
            "thickness_r_by_binning": {
                f"{s['bin']}x{s['bin']}": s.get("r")
                for s in (st.get("thickness") or {}).get("scales") or []
                if not s.get("too_few")} or None,
            "spread_to_noise_after_thickness_trend": {
                f"{s['bin']}x{s['bin']}": s.get("homogeneity_detrended")
                for s in (st.get("thickness") or {}).get("scales") or []
                if s.get("homogeneity_detrended") is not None} or None,
            "thickness_verdict": _ratios.thickness_verdict(st.get("thickness") or {})
            or None,
            "pixels": st.get("n"), "held": e.get("held")})
    return out


def build_report(session) -> Dict[str, Any]:
    """Vollstaendige Zusammenfassung als JSON-faehiges Dict."""
    models = []
    for name in session.model_names():
        mi = session.get_model_instance(name)
        if mi.model is None and not mi.maps and not mi.quant_params:
            continue
        models.append(model_section(session, name))
    from . import rois as _rois
    return {
        "generated": _dt.datetime.now().isoformat(timespec="seconds"),
        "session": getattr(session, "name", ""),
        "software": software_versions(),
        "acquisition": acquisition_section(session),
        "preprocessing": preprocessing_section(session),
        "models": models,
        "roi_fits": [r for r in getattr(session, "processing", None) or []
                     if r.get("step") in ("roi_fit", "roi_map_fit", "elnes",
                                          "roi_map", "roi_elnes")],
        "roi_maps": [{k: e.get(k) for k in ("roi", "model", "loc", "fingerprint",
                                            "template", "time")}
                     for e in _rois.map_entries(session, include_virtual=False)],
        "rois": [dict(r) for r in getattr(session, "rois", None) or []],
        "ratios": ratio_section(session),
        "notes": getattr(session, "notes", "") or "",
        "processing_log": list(getattr(session, "processing", None) or []),
    }


# ----------------------------------------------------------------------
# Markdown (deutsch) + Methods-Text (englisch)
# ----------------------------------------------------------------------
def _yn(v) -> str:
    return "ja" if v else "nein"


def _pm(mean, std, digits=3) -> str:
    if mean is None:
        return "—"
    s = f"{mean:.{digits}g}"
    return s + (f" ± {std:.2g}" if std is not None else "")


def report_markdown(rep: Dict[str, Any]) -> str:
    """Deutsche Zusammenfassungsseite (Markdown)."""
    L: List[str] = [f"# Auswertungs-Zusammenfassung – {rep.get('session', '')}",
                    "", f"*Erstellt: {rep.get('generated', '')}*", ""]
    acq = rep.get("acquisition") or {}
    if acq:
        L += ["## Messung", "", "| Angabe | Wert | Quelle/Hinweis |", "|---|---|---|"]
        for key, a in acq.items():
            if key.startswith("_"):
                continue
            val = a.get("value") or "— (fehlt)"
            src = "manuell" if a.get("manual") else ""
            note = "; ".join(x for x in (src, a.get("note") or "") if x)
            flag = " ⚠" if a.get("level") == meta.ESSENTIAL and not a.get("value") else ""
            L.append(f"| {a.get('label', key)}{flag} | {val} | {note} |")
        L.append("")

    pre = rep.get("preprocessing") or {}
    L += ["## Vorverarbeitung", ""]
    files = pre.get("files") or {}
    for k, lbl in (("low_loss", "Low-Loss-Datei"), ("high_loss", "High-Loss-Datei")):
        if files.get(k):
            L.append(f"- **{lbl}:** `{files[k]}`")
    if files.get("velox_intensity_calibration"):
        L.append(f"- **Velox-Intensitätskalibrierung:** "
                 f"{files['velox_intensity_calibration']}")
    z = pre.get("zlp_alignment")
    L.append(f"- **ZLP-Ausrichtung:** " + (
        f"Fenster {z.get('window_eV')} eV, Energieachse kalibriert: "
        f"{_yn(z.get('calibrate_energy_axis'))}, High-Loss mitverschoben: "
        f"{_yn(z.get('also_aligned_high_loss', True))}"
        + (f", {z['iterations']} Iteration(en)" if z.get("iterations") else "")
        if z else "nicht durchgeführt"))
    th = pre.get("thickness")
    if th:
        txt = f"Log-Ratio, t/λ = {_pm(th.get('t_lambda_mean'), th.get('t_lambda_std'))}"
        if th.get("t_mean_nm") is not None:
            txt += f", t = {_pm(th.get('t_mean_nm'), th.get('t_std_nm'))} nm"
            if th.get("mfp_source"):
                txt += f" (λ: {th['mfp_source']}"
                if th.get("mean_free_path_nm"):
                    txt += f", λ = {th['mean_free_path_nm']} nm"
                if th.get("density_g_cm3"):
                    txt += f", ρ = {th['density_g_cm3']} g/cm³"
                txt += ")"
        L.append(f"- **Dicke:** {txt}")
    else:
        L.append("- **Dicke:** nicht bestimmt")
    d = pre.get("deconvolution")
    L.append("- **Fourier-Log-Dekonvolution (Low-Loss):** " + (
        f"Bereich {d.get('range_eV')} eV, ZLP wieder addiert: "
        f"{_yn(d.get('zlp_added_back'))} – nur für die Plasmon-Auswertung"
        if d else "nein"))
    p = pre.get("pca")
    L.append("- **PCA-Rauschfilter:** " + (
        f"{p.get('algorithm')}, Poisson-Normierung {_yn(p.get('normalize_poisson'))}, "
        f"{p.get('n_components')} Komponenten" + _pca_hint_de(p) if p else "nein"))
    xc = pre.get("cross_convolution")
    if xc:
        fr, fs = xc.get("zlp_fwhm_reference_eV"), xc.get("zlp_fwhm_sample_eV")
        L.append(f"- **Kreuzfaltung (MLLS-Referenz):** HL+LL mit dem normierten "
                 f"Low-Loss der Referenz „{xc.get('reference')}“ "
                 f"({xc.get('reference_pixels', '')}) gefaltet, Kern "
                 f"{xc.get('kernel_range_eV')} eV"
                 + (f"; ZLP-FWHM Referenz {fr:.2f} eV / Probe {fs:.2f} eV"
                    if _num(fr) and _num(fs) else ""))
    pl = pre.get("plasmon")
    if pl:
        L.append(f"- **Plasmon:** Lorentz-Fit {pl.get('fit_range_eV') or pl.get('fit_range')} eV, "
                 f"E_p = {_pm(pl.get('plasmon_energy_mean_eV'), pl.get('plasmon_energy_std_eV'))} eV")
    L.append("")

    for m in rep.get("models") or []:
        L += [f"## Quantifizierung – Modell „{m['name']}“", ""]
        L.append(f"- **Elemente (at%):** {', '.join(m.get('elements_quantified', [])) or '—'}"
                 + (f"; nur mitgefittet: {', '.join(m['elements_fit_only'])}"
                    if m.get("elements_fit_only") else ""))
        if m.get("edges"):
            ons = m.get("edge_onsets_eV") or {}
            L.append("- **Kanten:** " + ", ".join(
                f"{e} ({ons[e]:g} eV)" if e in ons else e for e in m["edges"]))
        L.append(f"- **Wirkungsquerschnitte (GOS):** {m.get('gos', '—')}")
        L.append(f"- **Untergrund:** {m.get('background', 'PowerLaw')} – "
                 f"{m.get('fit_mode', '')}")
        L.append(f"- **Fit-Bereich(e):** {_fmt_ranges(m.get('fit_ranges_eV'))} eV")
        L.append(f"- **Mehrfachstreuung:** " + (
            "Modell mit dem Low-Loss desselben Pixels gefaltet"
            if m.get("low_loss_convolution") else "keine Korrektur (Low-Loss nicht eingebunden)"))
        L.append(f"- **Feinstruktur (ELNES) modelliert:** {_yn(m.get('fine_structure'))}")
        if m.get("onset_grid_delta_eV"):
            sh = m.get("onset_shifts_eV") or {}
            L.append(f"- **Onset-Kalibrierung:** Grid ±{m['onset_grid_delta_eV']} eV"
                     + (": " + ", ".join(f"{k} {v:+.2f} eV" for k, v in sh.items())
                        if sh else ""))
        L.append(f"- **Datenquelle:** {m.get('data_source', 'raw')}")
        ref = m.get("mlls_reference")
        if ref:
            sh = ref.get("shift_fixed_eV")
            L.append(
                f"- **MLLS-Referenz:** {ref.get('source')} ({ref.get('region')}), "
                f"vertritt {', '.join(ref.get('elements') or [])}, Modus "
                f"{ref.get('mode', '—')}"
                + (f", ohne {', '.join(ref['removed'])}" if ref.get("removed") else "")
                + (f", Versatz {ref['shift_eV']:+.2f} eV" if _num(ref.get("shift_eV")) else "")
                + (" (fest vorgegeben)" if _num(sh) else " (gefittet)"))
        mp = [f"E₀ = {m['beam_energy']:g} kV" if _num(m.get("beam_energy")) else None,
              f"α = {m['convergence_angle']:g} mrad" if _num(m.get("convergence_angle")) else None,
              f"β = {m['collection_angle']:g} mrad" if _num(m.get("collection_angle")) else None]
        if any(mp):
            L.append("- **Im Modell verwendet:** " + ", ".join(x for x in mp if x))
        fit = m.get("fit") or {}
        if fit:
            L.append(f"- **Fit:** {fit.get('method', '')}"
                     + (f", {fit['n_pixels']} Spektren" if fit.get("n_pixels") else ""))
        if m.get("calibration") or m.get("k_factors_used"):
            k = m.get("k_factors_used") or (m.get("calibration") or {}).get("k_factors")
            L.append(f"- **Kalibrierung (k-Faktoren):** {k}")
        if m.get("excluded_from_at_percent"):
            L.append(f"- **Nicht in at% normiert:** {', '.join(m['excluded_from_at_percent'])}")
        comp = m.get("composition_at_percent")
        if comp:
            L.append("- **Zusammensetzung (Mittel ± σ über die Karte):** " + ", ".join(
                f"{el} {_pm(v[0], v[1])} at%" for el, v in comp.items()))
        L.append("")

    named = [r for r in rep.get("rois") or [] if r.get("results")]
    if named:
        L += ["## ROI-Ergebnisse (Mittelspektrum, Rohdaten-Summe)", ""]
        els: list = []
        for r in named:
            for res in r["results"].values():
                els += [e for e in res.get("at", {}) if e not in els]
        L.append("| ROI | Region | Modell | " + " | ".join(
            f"{e} (at%)" for e in els) + " | Fingerabdruck |")
        L.append("|" + "---|" * (len(els) + 4))
        for r in named:
            reg0 = (f"x {r.get('x0')}-{r.get('x1')}, "
                    f"y {r.get('y0')}-{r.get('y1')}")
            for mname, res in r["results"].items():
                reg = reg0 + (f"; {res['selection']}" if res.get("selection")
                              else "")
                cells = [_pm(res["at"][e], res.get("sigma", {}).get(e, 0.0))
                         if e in res.get("at", {}) else "–" for e in els]
                L.append(f"| {r['name']} | {reg} | {mname} | "
                         + " | ".join(cells)
                         + f" | {res.get('fingerprint') or '–'} |")
        L.append("")

    pmaps = rep.get("roi_maps") or []
    if pmaps:
        L += ["## ROI-Pixelkarten (pixelweiser Fit des Ausschnitts)", "",
              "| ROI | Modell | Lage (a, c, b, d) | Fingerabdruck | Zeit |",
              "|---|---|---|---|---|"]
        for e in pmaps:
            fp = e.get("fingerprint") or "–"
            if e.get("template"):
                fp += f" ({e['template']})"
            L.append(f"| {e.get('roi')} | {e.get('model')} | {e.get('loc')} | "
                     f"{fp} | {(e.get('time') or '').replace('T', ' ')} |")
        L.append("")

    rat = rep.get("ratios") or []
    if rat:
        L += ["## Verhältniskarten (Zähler und Nenner aus einem Modell)", "",
              "| Name | Quelle | Modell | Verhältnis | ΣZ/ΣN | Median | "
              "Streuung Pixel | Pixelrauschen | Streuung/Rauschen | "
              "je Binning | r mit Dicke | ohne Dickentrend | Normierung |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]

        def _g(v, fmt):
            v = _num(v)
            return fmt.format(v) if v is not None else "–"

        verdicts: list = []

        for x in rat:
            L.append(f"| {x.get('label')} | {x.get('source')} | {x.get('model')} | "
                     f"{x.get('ratio')} | {_g(x.get('sum_ratio'), '{:.4g}')} | "
                     f"{_g(x.get('median'), '{:.4g}')} | "
                     f"{_g(x.get('pixel_spread_rel'), '{:.1%}')} | "
                     f"{_g(x.get('neighbor_noise_rel'), '{:.1%}')} | "
                     f"{_g(x.get('spread_to_noise'), '{:.2f}')} | "
                     + (" · ".join(f"{k.replace('x', '×')} {v:.2f}" for k, v in
                                   (x.get("spread_to_noise_by_binning") or {}).items())
                        or "–")
                     + " | " + (" · ".join(f"{k.replace('x', '×')} {v:+.2f}" for k, v in
                                           (x.get("thickness_r_by_binning") or {}).items())
                                or "–")
                     + " | " + (" · ".join(
                         f"{k.replace('x', '×')} {v:.2f}" for k, v in
                         (x.get("spread_to_noise_after_thickness_trend") or {}).items())
                         or "–")
                     + f" | {x.get('normalization_text')} |")
            if x.get("thickness_verdict"):
                verdicts.append(f"- {x.get('label')}: {x['thickness_verdict']}")
        L += ["", "Streuung/Rauschen ≈ 1: homogen im Rahmen des Pixelrauschens "
              "(Rauschen aus Differenzen benachbarter Pixel); deutlich > 1: "
              "räumliche Variation. „je Binning“: dieselbe Kennzahl nach "
              "Summieren der Intensitäten in b×b-Blöcken - steigt sie mit b, "
              "ist die Struktur größer als ein Pixel. „r mit Dicke“: Pearson-r "
              "mit der Dickenkarte auf denselben Blöcken; „ohne Dickentrend“: "
              "Streuung/Rauschen nach Abzug eines robusten linearen Dicken-"
              "trends.", ""]
        if verdicts:
            L += ["**Dicken-Korrelation:**", ""] + verdicts + [""]

    roi = rep.get("roi_fits") or []
    if roi:
        L += ["## ROI / ELNES", ""]
        for r in roi:
            p = r.get("params", {})
            L.append(f"- {r.get('time', '')} – **{r.get('text', '')}**: "
                     + ", ".join(f"{k}={v}" for k, v in p.items()
                                 if k not in ("at_percent_sigma",)))
        L.append("")

    sw = rep.get("software") or {}
    L += ["## Software", "", "- " + ", ".join(f"{k} {v}" for k, v in sw.items()), ""]
    log = rep.get("processing_log") or []
    if log:
        L += ["## Verarbeitungsprotokoll (chronologisch)", ""]
        for r in log:
            mdl = f" [{r['model']}]" if r.get("model") else ""
            L.append(f"1. `{r.get('time', '')}`{mdl} **{r.get('step')}** – {r.get('text', '')}")
        L.append("")
    L += ["## Methods-Textbaustein (englisch)", "", methods_text(rep), ""]
    return "\n".join(L)


def methods_text(rep: Dict[str, Any]) -> str:
    """Englischer Methods-Entwurf aus der Zusammenfassung (bitte gegenlesen)."""
    acq = rep.get("acquisition") or {}
    nums = acq.get("_numbers") or {}

    def val(key):
        a = acq.get(key) or {}
        return a.get("manual") or a.get("value")

    S: List[str] = []
    mic = val("microscope") or "[microscope]"
    e0 = nums.get("beam_energy_keV")
    sent = f"EELS spectrum images were acquired on a {mic}"
    sent += f" operated at {e0:g} kV" if e0 else " operated at [E0] kV"
    mode = val("mode")
    sent += f" in {mode} mode" if mode else ""
    src = (acq.get("source") or {}).get("manual") or val("source")
    sent += f" ({src})" if src else ""
    a_ = (acq.get("convergence_angle") or {}).get("manual") or (
        f"{nums['convergence_mrad']:.3g} mrad" if nums.get("convergence_mrad") else None)
    b_ = (acq.get("collection_angle") or {}).get("manual") or (
        f"{nums['collection_mrad']:.3g} mrad" if nums.get("collection_mrad") else None)
    sent += (f", with a convergence semi-angle of {a_ or '[α]'} and a collection "
             f"semi-angle of {b_ or '[β]'}.")
    S.append(sent)
    spec = val("spectrometer") or "[spectrometer]"
    det = val("detector")
    if det and not (acq.get("detector") or {}).get("manual"):
        # Seriennummer (lange Ziffernfolge) gehoert nicht ins Paper
        det = re.sub(r",\s*[^,()]*\d{5,}[^,()]*", "", det)
    disp = nums.get("dispersion_eV")
    sent = f"Spectra were recorded with a {spec} spectrometer"
    if det:
        sent += f" ({det})" if "detector" in det.lower() else f" ({det} detector)"
    sent += f" at a dispersion of {disp:.3g} eV/channel" if disp else ""
    if val("dual_eels") == "ja":
        sent += ", acquiring low-loss and core-loss spectra simultaneously (dual EELS)"
    S.append(sent + ".")
    exp = (acq.get("exposure") or {}).get("manual") or (
        _fmt_time(nums["exposure"]) if nums.get("exposure") else None)
    shape = nums.get("si_shape")
    pix = (acq.get("pixel_size") or {}).get("manual") or (
        f"{nums['pixel_size']:.3g} nm" if nums.get("pixel_size") else None)
    if shape:
        S.append(f"The spectrum images comprised {' × '.join(str(s) for s in shape)} "
                 "pixels" + (f" with a step size of {pix}" if pix else "") + ".")
    cur = (acq.get("beam_current") or {}).get("manual") or (
        f"{nums['beam_current']:.3g} nA" if nums.get("beam_current") else None)
    cond = [x for x in (f"an exposure time of {exp} per spectrum" if exp else None,
                        f"a probe current of {cur}" if cur else None) if x]
    if cond:
        S.append("Spectra were acquired with " + " and ".join(cond) + ".")
    dose = (acq.get("dose") or {}).get("value")
    if dose:
        S.append(f"This corresponds to an electron dose of {dose.replace('e⁻/Å²', 'e⁻ Å⁻²')}.")
    res_manual = (acq.get("energy_resolution") or {}).get("manual")
    if res_manual:
        S.append(f"The energy resolution, measured as the FWHM of the zero-loss "
                 f"peak, was {res_manual}.")
    elif nums.get("zlp_fwhm_eV"):
        m_, s_ = nums["zlp_fwhm_eV"]
        S.append(f"The FWHM of the zero-loss peak in the spectrum images was "
                 f"{m_:.2g} ± {s_:.1g} eV.")
    else:
        S.append("The energy resolution (FWHM of the zero-loss peak) was [ΔE] eV.")

    sw = rep.get("software") or {}
    P: List[str] = []
    P.append("Data were processed with HyperSpy"
             + (f" {sw['hyperspy']}" if sw.get("hyperspy") else "")
             + " and eXSpy" + (f" {sw['exspy']}" if sw.get("exspy") else "")
             + " [cite HyperSpy/eXSpy as recommended on hyperspy.org].")
    pre = rep.get("preprocessing") or {}
    z = pre.get("zlp_alignment")
    if z:
        P.append("The zero-loss peak was aligned pixel by pixel (sub-pixel "
                 "cross-correlation)"
                 + (", applying the same shift to the simultaneously acquired "
                    "core-loss spectra" if z.get("also_aligned_high_loss", True) else "")
                 + ".")
    th = pre.get("thickness")
    if th:
        t = (f"The relative thickness was determined by the log-ratio method "
             f"(t/λ = {_pm(th.get('t_lambda_mean'), th.get('t_lambda_std'), 2)})")
        if th.get("t_mean_nm") is not None:
            t += f", corresponding to t = {_pm(th.get('t_mean_nm'), th.get('t_std_nm'), 3)} nm"
            if th.get("mean_free_path_nm"):
                t += f" for λ = {th['mean_free_path_nm']:g} nm"
            elif th.get("density_g_cm3"):
                t += (f" using the inelastic mean free path estimated after "
                      f"Iakoubovskii et al. (Microsc. Res. Tech. 71, 626 (2008)) "
                      f"for ρ = {th['density_g_cm3']:g} g cm⁻³")
        P.append(t + ".")
    p = pre.get("pca")
    if p:
        P.append(f"Noise in the core-loss data was reduced by principal component "
                 f"analysis ({p.get('algorithm', 'SVD')}"
                 + (", Poisson-normalised" if p.get("normalize_poisson") else "")
                 + f"), retaining {p.get('n_components')} components."
                 + (" The number of components was chosen from the scree plot "
                    "and the spatial structure (nearest-neighbour correlation) "
                    "of the component loadings."
                    if p.get("assessment") else ""))
    xc = pre.get("cross_convolution")
    if xc:
        P.append("To compare the sample with the reference spectrum at identical "
                 "energy resolution and plural scattering, the core-loss and "
                 "low-loss spectra of the sample were convolved with the normalised "
                 f"mean low-loss spectrum of the reference ({xc.get('kernel_range_eV')} "
                 "eV), and the reference core-loss with that of the sample.")
    pl = pre.get("plasmon")
    if pl and pre.get("deconvolution"):
        P.append("For the plasmon analysis, plural scattering was removed from the "
                 "low-loss spectra by Fourier-log deconvolution and the bulk "
                 "plasmon peak was fitted with a Lorentzian.")

    Q: List[str] = []
    for m in rep.get("models") or []:
        els = m.get("elements_quantified") or []
        fit_only = m.get("elements_fit_only") or []
        q = (f"Elemental quantification"
             + (f" (model “{m['name']}”)" if len(rep.get("models") or []) > 1 else "")
             + f" was performed by model-based fitting of the core-loss spectra in "
               f"the range {_fmt_ranges(m.get('fit_ranges_eV'))} eV. The model "
               f"comprised a {('power-law' if 'PowerLaw' in str(m.get('background', 'PowerLaw')) else m.get('background'))} "
               f"background and ionisation edges of {', '.join(els + fit_only)}")
        if m.get("edges"):
            q += f" ({', '.join(e.replace('_', ' ') for e in m['edges'])})"
        q += f" computed from {_GOS_TEXT.get(m.get('gos'), str(m.get('gos') or '[GOS]'))}"
        q += (", convolved with the low-loss spectrum of the same pixel to account "
              "for plural scattering" if m.get("low_loss_convolution")
              else "; no plural-scattering correction was applied")
        q += "."
        if m.get("fit_mode", "").startswith("explicit"):
            q += (" The background was first fitted in a pre-edge window and then "
                  "fixed while fitting the edges.")
        else:
            q += " Background and edge intensities were fitted simultaneously."
        q += (" Near-edge fine structure was modelled with spline coefficients."
              if m.get("fine_structure") else
              " Near-edge fine structure was not modelled.")
        if m.get("onset_grid_delta_eV"):
            sh = m.get("onset_shifts_eV") or {}
            q += (f" Edge onsets were calibrated on the mean spectrum by a grid "
                  f"search within ±{m['onset_grid_delta_eV']:g} eV"
                  + (" (" + ", ".join(f"{k} {v:+.2f} eV" for k, v in sh.items()) + ")"
                     if sh else "") + " and then fixed.")
        if m.get("data_source") == "PCA-denoised":
            q += " The fit was performed on the PCA-denoised data."
        ref = m.get("mlls_reference")
        if ref:
            q += (f" Instead of calculated cross-sections, the edges of "
                  f"{', '.join(ref.get('elements') or [])} were represented by the "
                  f"background-subtracted mean spectrum of the reference sample "
                  f"“{ref.get('source')}” ({ref.get('region')})"
                  + (f" after subtraction of the fitted {', '.join(ref['removed'])} "
                     f"edges" if ref.get("removed") else "")
                  + " as a scalable fixed pattern (MLLS)")
            if ref.get("mode") == "crossconv":
                q += (", with energy resolution and plural scattering matched by "
                      "cross-convolution (reference convolved with the normalised "
                      "low-loss of the sample and vice versa)")
            elif ref.get("mode") == "deconvolve":
                q += (", Fourier-ratio deconvolved and reconvolved with the "
                      "low-loss of each pixel")
            if _num(ref.get("shift_eV")):
                q += (f"; its energy offset was {'fixed at' if _num(ref.get('shift_fixed_eV')) else 'fitted to'} "
                      f"{ref['shift_eV']:+.2f} eV")
            q += ". Edge intensities of the reference elements were scaled with " \
                 "the reference's own cross-section fit."
        k = m.get("k_factors_used") or (m.get("calibration") or {}).get("k_factors")
        q += (f" Atomic fractions were obtained from the fitted edge intensities "
              + ("after calibration with k-factors from a reference "
                 f"({', '.join(f'{e} {v:.3g}' for e, v in k.items())})"
                 if k else "without standards (cross-section ratios only)")
              + ".")
        if fit_only or m.get("excluded_from_at_percent"):
            ex = sorted(set(fit_only) | set(m.get("excluded_from_at_percent") or []))
            q += f" {', '.join(ex)} {'was' if len(ex) == 1 else 'were'} fitted but excluded from the normalisation."
        comp = m.get("composition_at_percent")
        if comp:
            q += (" The mean composition (± standard deviation over the map) was "
                  + ", ".join(f"{el} {_pm(v[0], v[1], 3)} at.%" for el, v in comp.items())
                  + ".")
        Q.append(q)

    rat = rep.get("ratios") or []
    if rat:
        names = sorted({x.get("ratio") for x in rat if x.get("ratio")})
        thr = sorted({x.get("denominator_threshold_frac") for x in rat
                      if _num(x.get("denominator_threshold_frac"))})
        sm = sorted({int(x.get("smoothing_window") or 1) for x in rat} - {1})
        r = (f"Elemental ratio maps ({', '.join(names)}) were calculated pixel by "
             "pixel from the fitted edge intensities, with numerator and "
             "denominator always taken from the same model")
        if thr:
            r += (f"; pixels where the denominator fell below "
                  f"{', '.join(f'{t * 100:g}' for t in thr)} % of its median were "
                  "discarded")
        if sm:
            r += (f", and the intensities were averaged over "
                  f"{', '.join(f'{w}×{w}' for w in sm)} pixels before division")
        r += (". Map-average ratios are given as the ratio of the summed "
              "intensities. Spatial homogeneity was assessed by comparing the "
              "robust pixel-to-pixel spread (1.4826·MAD/median) with the pixel "
              "noise estimated from differences between neighbouring pixels")
        bins = sorted({int(k.split("x")[0]) for x in rat
                       for k in (x.get("spread_to_noise_by_binning") or {})})
        if len(bins) > 1:
            r += (", repeated after summing the intensities in non-overlapping "
                  f"b×b blocks (b = {', '.join(str(b) for b in bins)}) to probe "
                  "the length scale of any variation")
        tmaps = sorted({x.get("thickness_map") for x in rat
                        if x.get("thickness_r_by_binning") and x.get("thickness_map")})
        if tmaps:
            r += (f"; the correlation with the thickness map ({', '.join(tmaps)}) "
                  "was evaluated on the same blocks (Pearson r), and the homogeneity measure was "
                  "recomputed after subtracting a robust linear thickness trend")
        r += "."
        ext = [x for x in rat if x.get("normalization") == "factor"
               and _num(x.get("normalization_value"))]
        if ext:
            r += (" For comparison between samples, ratio maps were normalised to "
                  + "; ".join(f"the {x.get('ratio')} of "
                              f"{x.get('normalization_source') or 'a reference'} "
                              f"({float(x['normalization_value']):.4g})"
                              for x in ext[:3]) + ".")
        Q.append(r)

    paras = [" ".join(S), " ".join(P)] + Q
    return "\n\n".join(x for x in paras if x.strip())


def write_report_files(session, folder: str) -> Dict[str, str]:
    """Schreibt ``summary.md`` + ``processing.json`` in ``folder``."""
    rep = build_report(session)
    os.makedirs(folder, exist_ok=True)
    md_path = os.path.join(folder, "summary.md")
    js_path = os.path.join(folder, "processing.json")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(report_markdown(rep))
    with open(js_path, "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=2, ensure_ascii=False, default=_json_default)
    return {"summary": md_path, "processing": js_path}


def _json_default(obj: Any) -> Any:
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.floating):
        return float(obj)
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    return str(obj)


def _pca_hint_de(p: dict) -> str:
    """Bewertungs-Hinweise der PCA (Vorschlag/Knick/Rauschboden) als Text."""
    a = (p or {}).get("assessment") or {}
    parts = []
    if a.get("suggested_n"):
        parts.append(f"Struktur-Kriterium n = {a['suggested_n']}")
    if a.get("elbow_n"):
        parts.append(f"Scree-Knick n = {a['elbow_n']}")
    if a.get("floor_n"):
        parts.append(f"über Rauschboden n = {a['floor_n']}")
    return f" ({'; '.join(parts)})" if parts else ""
