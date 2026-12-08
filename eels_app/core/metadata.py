"""Mess-Metadaten (Gatan DM / Velox EMD) lesen + Publikations-Checkliste.

GUI-unabhaengig. Liest aus ``metadata`` (HyperSpy-normiert, das, was der Fit
benutzt) und ``original_metadata`` (Rohtags der Datei) dieselben Kenngroessen in
einheitliche Felder - egal ob DM4 oder Velox - und markiert, welche Angaben in
einer EELS-Publikation ueblich/noetig sind und fehlen.

Was in Papern zu EELS ueblicherweise genannt wird (Grundlage der Checkliste,
vgl. Egerton, *EELS in the Electron Microscope*, und gaengige Methods-Teile):

- Mikroskop, Beschleunigungsspannung, Modus (STEM), Quelle/Monochromator
- Konvergenz- (α) und Sammelhalbwinkel (β) - bestimmen Wirkungsquerschnitte
- Spektrometer + Detektor, Dispersion (eV/Kanal), Energiebereich
- **Energieauflösung** (ZLP-FWHM) - steht NICHT in der Datei, wird gemessen
- Belichtung/Verweilzeit je Pixel, SI-Groesse, Pixelgroesse, Strahlstrom
  (-> Dosis), Dual-EELS
- Auswertung (Phase 2, Verarbeitungsprotokoll): ZLP-Ausrichtung, Dicke t/λ
  (+ λ-Quelle), Rauschfilter (PCA), Untergrundmodell + Fenster, Mehrfach-
  streuung (Fourier-Log ODER Faltung mit Low-Loss), Wirkungsquerschnitte (GOS),
  Kanten/Fit-Bereiche, Feinstruktur, Kalibrierung/k-Faktoren, Unsicherheiten,
  Software + Versionen.
"""

from __future__ import annotations

import datetime as _dt
import json
import re
from dataclasses import dataclass
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

import numpy as np

# Pflicht-Stufen fuer die Publikations-Spalte
ESSENTIAL = "essential"     # gehoert in jedes Methods-Kapitel
RECOMMENDED = "recommended"  # ueblich/hilfreich (Dosis, Datum, Blende ...)
INFO = "info"                # Zusatzinfo, selten berichtet

# (Abschnitt, Schluessel, Beschriftung, Stufe, Hinweis wenn fehlt)
FIELDS: List[Tuple[str, str, str, str, str]] = [
    ("Instrument", "microscope", "Mikroskop", ESSENTIAL,
     "Modell manuell angeben"),
    ("Instrument", "source", "Elektronenquelle", RECOMMENDED,
     "z. B. X-FEG / Cold-FEG, Monochromator ja/nein"),
    ("Instrument", "beam_energy", "Beschleunigungsspannung", ESSENTIAL, ""),
    ("Instrument", "mode", "Betriebsmodus", ESSENTIAL, ""),
    ("Instrument", "beam_current", "Strahlstrom", RECOMMENDED,
     "nicht erfasst (0 in Datei) - für die Dosis messen/angeben"),
    ("Instrument", "camera_length", "Kameralänge", RECOMMENDED, ""),
    ("Instrument", "magnification", "Vergrößerung (angezeigt)", INFO, ""),
    ("Winkel", "convergence_angle", "Konvergenzhalbwinkel α", ESSENTIAL,
     "fehlt - für die Wirkungsquerschnitte nötig"),
    ("Winkel", "collection_angle", "Sammelhalbwinkel β", ESSENTIAL,
     "fehlt - für die Wirkungsquerschnitte nötig"),
    ("Winkel", "aperture", "Spektrometer-Eintrittsblende", RECOMMENDED, ""),
    ("Spektrometer & Detektor", "spectrometer", "Spektrometer", ESSENTIAL,
     "Modell manuell angeben (z. B. Gatan Continuum)"),
    ("Spektrometer & Detektor", "detector", "Detektor / Kamera", ESSENTIAL, ""),
    ("Spektrometer & Detektor", "binning", "Binning", INFO, ""),
    ("Spektrometer & Detektor", "dispersion", "Dispersion", ESSENTIAL, ""),
    ("Spektrometer & Detektor", "energy_range", "Energiebereich (Kanäle)",
     ESSENTIAL, ""),
    ("Spektrometer & Detektor", "energy_shift", "Energieverschiebung (Drift-Tube)",
     INFO, ""),
    ("Spektrometer & Detektor", "dual_eels", "Dual-EELS (LL + HL simultan)",
     RECOMMENDED, ""),
    ("Spektrometer & Detektor", "dark_correction", "Dunkel-/Gain-Korrektur",
     INFO, ""),
    ("Spektrumbild", "exposure", "Belichtung je Spektrum", ESSENTIAL, ""),
    ("Spektrumbild", "pixel_time", "Pixelzeit (inkl. Auslese)", INFO, ""),
    ("Spektrumbild", "si_size", "SI-Größe (x × y)", ESSENTIAL, ""),
    ("Spektrumbild", "pixel_size", "Pixelgröße (Schrittweite)", ESSENTIAL,
     "keine Raumkalibrierung in der Datei"),
    ("Spektrumbild", "subpixel", "Subpixel-Abtastung", INFO, ""),
    ("Spektrumbild", "date", "Aufnahmedatum", RECOMMENDED, ""),
    ("Spektrumbild", "operator", "Bediener", INFO, ""),
    ("Spektrumbild", "software", "Aufnahmesoftware", RECOMMENDED, ""),
    ("Spektrumbild", "sample", "Probe (laut Datei)", INFO,
     "DM-Eingabefeld - oft veraltet"),
    ("Aus den Daten bestimmt", "energy_resolution",
     "Energieauflösung (ZLP-FWHM)", ESSENTIAL,
     "braucht ein Low-Loss mit ZLP"),
    ("Aus den Daten bestimmt", "dose", "Elektronendosis", RECOMMENDED,
     "braucht Strahlstrom + Pixelgröße + Belichtung"),
    ("Aus den Daten bestimmt", "thickness", "Dicke t/λ (Mittel ± σ)",
     RECOMMENDED, "erst nach „Dicke bestimmen“"),
]

# Kennzeichen fuer die Velox-Rohmetadaten (JSON) in ``original_metadata``.
VELOX_KEY = "Velox.metadata_json"


@dataclass
class Item:
    """Ein Wert der Uebersicht (``value`` None = fehlt)."""
    value: Optional[str] = None
    source: str = ""
    note: str = ""
    num: Optional[float] = None   # Zahlenwert (fuer abgeleitete Groessen)


# ----------------------------------------------------------------------
# Kleine Helfer
# ----------------------------------------------------------------------
def _dget(d: Any, path: str) -> Any:
    """Verschachteltes Dict per Punkt-Pfad lesen (None, wenn nicht da)."""
    cur = d
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def _num(v: Any) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if np.isfinite(f) else None


def _fmt(v: Optional[float], unit: str = "", digits: int = 3) -> Optional[str]:
    if v is None:
        return None
    return f"{v:.{digits}g} {unit}".strip()


def _md_dict(signal: Any, attr: str) -> Dict[str, Any]:
    try:
        return getattr(signal, attr).as_dictionary()
    except Exception:  # noqa: BLE001
        return {}


def _norm(key: Any) -> str:
    """DM-Tagname normalisieren: 'Collection semi-angle (mrad)' -> 'collectionsemianglemrad'."""
    return re.sub(r"[^a-z0-9]", "", str(key).lower())


def _norm_keys(d: Any) -> Any:
    if isinstance(d, dict):
        return {_norm(k): _norm_keys(v) for k, v in d.items()}
    return d


def _tget(tags: Dict[str, Any], path: str) -> Any:
    """DM-Tag per Punkt-Pfad, unabhaengig von Leerzeichen/Klammern/Schreibweise."""
    return _dget(tags, ".".join(_norm(p) for p in path.split(".")))


def _dm_tags(om: Dict[str, Any]) -> Dict[str, Any]:
    """Die ``ImageTags`` des Datenbilds einer DM-Datei (nicht des Thumbnails).

    Schluessel normalisiert (s. ``_norm``) - mit ``_tget`` lesen.
    """
    groups = _dget(om, "ImageList")
    if not isinstance(groups, dict):
        return {}
    best: Dict[str, Any] = {}
    for g in groups.values():
        tags = g.get("ImageTags") if isinstance(g, dict) else None
        if not isinstance(tags, dict):
            continue
        tags = _norm_keys(tags)
        if "eels" in tags or "microscopeinfo" in tags or "eelsspectrometer" in tags:
            return tags
        if len(tags) > len(best):
            best = tags
    return best


def velox_metadata(signal: Any) -> Dict[str, Any]:
    """Die beim Laden abgelegten Velox-Rohmetadaten (leer bei DM-Dateien)."""
    try:
        raw = signal.original_metadata.get_item(VELOX_KEY)
    except Exception:  # noqa: BLE001
        raw = None
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return {}


def _velox_custom(meta: Dict[str, Any], key: str) -> Any:
    """``CustomProperties[key].value`` (Velox speichert {type, value})."""
    cp = meta.get("CustomProperties") or {}
    v = cp.get(key)
    return v.get("value") if isinstance(v, dict) else v


def _velox_range_index(meta: Dict[str, Any], signal: Any) -> int:
    """Index des Velox-Energiefensters, das zu ``signal`` passt (Offset-Abgleich)."""
    try:
        off = float(signal.axes_manager.signal_axes[0].offset)
    except Exception:  # noqa: BLE001
        return 0
    best, best_d = 0, np.inf
    for i in range(8):
        v = _num(_velox_custom(
            meta, f"AnalyticalDetector[EELS].SpectrumOffsetEnergy[{i}]"))
        if v is None:
            break
        if abs(v - off) < best_d:
            best, best_d = i, abs(v - off)
    return best


def _length_nm(scale: float, units: str) -> Optional[float]:
    f = {"m": 1e9, "mm": 1e6, "µm": 1e3, "um": 1e3, "nm": 1.0, "Å": 0.1,
         "A": 0.1, "pm": 1e-3}.get(str(units).strip())
    return scale * f if f is not None else None


# ----------------------------------------------------------------------
# Energieaufloesung aus dem ZLP
# ----------------------------------------------------------------------
def zlp_fwhm(signal: Any, search_max: float = 50.0, half_width: float = 8.0
             ) -> Optional[Dict[str, float]]:
    """ZLP-Halbwertsbreite je Pixel (vektorisiert) -> Mittel/σ/Median/Anzahl.

    Der ZLP wird JE PIXEL als Maximum unterhalb ``search_max`` eV gesucht (vor
    der ZLP-Ausrichtung kann er ueber das Bild um >10 eV wandern), dann die
    linear interpolierten Halbmaximum-Durchgaenge innerhalb ±``half_width`` eV.
    Die Dispersion begrenzt die Genauigkeit (FWHM nahe 2-3 Kanaelen =
    abtastbegrenzt).
    """
    if signal is None:
        return None
    axis = np.asarray(signal.axes_manager.signal_axes[0].axis, dtype=float)
    sel = axis <= search_max
    if int(sel.sum()) < 5:
        return None
    x = axis[sel]
    d = np.asarray(signal.data[..., sel], dtype=np.float32).reshape(
        -1, int(sel.sum()))
    n, m = d.shape
    w = max(2, int(round(half_width / abs(x[1] - x[0]))))
    am = np.argmax(d, axis=1)
    peak = d[np.arange(n), am]
    half = peak / 2.0
    idx = np.arange(m)[None, :]
    below = d < half[:, None]
    near = np.abs(idx - am[:, None]) <= w
    left = np.where(below & near & (idx < am[:, None]), idx, -1).max(axis=1)
    right = np.where(below & near & (idx > am[:, None]), idx, m).min(axis=1)
    # Nur Spektren mit echtem ZLP: Peak deutlich ueber dem Spektrum-Median UND
    # ueber dem Kanal-zu-Kanal-Rauschen (ohne ZLP - z. B. zu kurze Belichtung -
    # ist das „Maximum“ nur ein Rauschausreisser; nach Dunkelabzug liegt der
    # Median bei ~0, der Median-Test allein greift dann nicht).
    noise = np.median(np.abs(np.diff(d, axis=1)), axis=1)
    has_zlp = ((peak > 5.0 * np.maximum(np.median(d, axis=1), 0.0))
               & (peak > 30.0 * np.maximum(noise, 1e-12)))
    ok = (left >= 0) & (right < m) & (peak > 0) & has_zlp
    if not ok.any():
        return None
    r = np.arange(n)[ok]
    l, rr, h = left[ok], right[ok], half[ok]

    def cross(i0, i1):
        y0, y1 = d[r, i0], d[r, i1]
        with np.errstate(divide="ignore", invalid="ignore"):
            t = np.where(y1 != y0, (h - y0) / (y1 - y0), 0.0)
        return x[i0] + t * (x[i1] - x[i0])

    fw = cross(rr - 1, rr) - cross(l, l + 1)
    fw = fw[np.isfinite(fw) & (fw > 0)]
    if fw.size == 0:
        return None
    return {"mean": float(fw.mean()), "std": float(fw.std()),
            "median": float(np.median(fw)), "n": int(fw.size), "n_total": int(n),
            "dispersion": float(abs(x[1] - x[0]))}


# ----------------------------------------------------------------------
# Kuratierte Uebersicht je Signal
# ----------------------------------------------------------------------
def acquisition_info(signal: Any) -> Dict[str, Item]:
    """Einheitliche Mess-Kenngroessen eines EELS-Signals (DM ODER Velox).

    Primaer zaehlt ``metadata`` (das nutzt der Fit); Rohtags der Datei dienen
    als Ergaenzung und werden bei Abweichung im Hinweis genannt.
    """
    out: Dict[str, Item] = {}
    if signal is None:
        return out
    md = _md_dict(signal, "metadata")
    om = _md_dict(signal, "original_metadata")
    tem = _dget(md, "Acquisition_instrument.TEM") or {}
    det = _dget(tem, "Detector.EELS") or {}
    tags = _dm_tags(om)
    vx = velox_metadata(signal)
    vi = _velox_range_index(vx, signal) if vx else 0

    def put(key, value, source="", note="", num=None):
        if value is not None and str(value).strip() != "":
            out[key] = Item(str(value), source, note, num)

    # --- Instrument ---
    mic = tem.get("microscope")
    if vx:
        mic = " ".join(str(v) for v in (_dget(vx, "Instrument.Manufacturer"),
                                         _dget(vx, "Instrument.InstrumentClass"),
                                         _dget(vx, "Instrument.InstrumentModel"))
                       if v) or mic
    put("microscope", mic, "Velox Instrument" if vx else "metadata")
    if vx:
        src = _dget(vx, "Acquisition.SourceType")
        if src and _velox_custom(vx, "CFEGFlashTimeStamp") is not None:
            src = "Cold-FEG"     # CFEG-Flash-Zeitstempel vorhanden
        put("source", src, "Velox Acquisition.SourceType")
    e0 = _num(tem.get("beam_energy"))
    put("beam_energy", _fmt(e0, "kV"), "metadata")
    mode = tem.get("acquisition_mode") or _tget(tags, "Microscope_Info.Illumination_Mode")
    if vx and not mode:
        mode = "STEM" if _dget(vx, "Optics.IlluminationMode") == "Probe" else None
    put("mode", mode, "metadata")
    cur = _num(tem.get("beam_current"))
    if vx:
        cur = (_num(_dget(vx, "Optics.BeamCurrent")) or 0.0) * 1e9 or cur
    put("beam_current", _fmt(cur, "nA") if cur else None,
        "Velox Optics.BeamCurrent" if vx else "metadata", num=cur)
    cl = _num(tem.get("camera_length"))
    if vx and _num(_dget(vx, "Optics.CameraLength")):
        cl = _num(_dget(vx, "Optics.CameraLength")) * 1000.0
    put("camera_length", _fmt(cl, "mm"), "metadata")
    mag = _num(tem.get("magnification"))
    put("magnification", f"{mag / 1000:.4g} kx" if mag else None, "metadata")

    # --- Winkel ---
    # α steht unter TEM, β unter TEM.Detector.EELS (HyperSpy-Konvention).
    for key, v, tag in (
            ("convergence_angle", _num(tem.get("convergence_angle")),
             "Convergence_semiangle_mrad"),
            ("collection_angle", _num(det.get("collection_angle")),
             "Collection_semiangle_mrad")):
        raw = _num(_tget(tags, f"EELS.Experimental_Conditions.{tag}"))
        note = ""
        if raw is not None and v is not None and abs(raw - v) > 1e-6:
            note = f"Datei: {raw:g} mrad (in der GUI überschrieben)"
        elif raw is not None:
            note = "in DM eingetragen - bitte prüfen"
        put(key, _fmt(v, "mrad"), "metadata", note)
    ap = _tget(tags, "EELS_Spectrometer.Aperture_label")
    if not ap and _num(det.get("aperture_size")):
        ap = f"{_num(det.get('aperture_size')):g} mm"
    put("aperture", ap, "DM EELS_Spectrometer")

    # --- Spektrometer & Detektor ---
    put("spectrometer", det.get("spectrometer")
        or _tget(tags, "EELS_Spectrometer.Instrument_name"), "metadata")
    dev = _tget(tags, "Acquisition.Device.Name")
    if dev:
        model = _tget(tags, "Acquisition.Device.Source_Model")
        sid = _tget(tags, "Acquisition.Device.Source_ID")
        dev = f"{dev}" + (f" ({model}" + (f", {sid}" if sid else "") + ")"
                          if model else "")
    if vx:
        dev = (_velox_custom(vx, "AnalyticalDetector[EELS].DetectorName")
               or _dget(vx, "BinaryResult.Detector") or dev)
    put("detector", dev, "Velox" if vx else "DM Acquisition.Device")
    binning = _tget(tags, "Acquisition.Parameters.High_Level.Binning")
    if isinstance(binning, (list, tuple)) and len(binning) == 2:
        binning = f"{binning[0]} × {binning[1]}"
    put("binning", binning, "DM")
    ax = signal.axes_manager.signal_axes[0]
    put("dispersion", f"{float(ax.scale):.4g} eV/Kanal", "Energieachse",
        _velox_disp_note(vx, vi, float(ax.scale)) if vx else "")
    lo = float(ax.offset)
    hi = lo + float(ax.scale) * (int(ax.size) - 1)
    put("energy_range", f"{lo:.1f} … {hi:.1f} eV ({int(ax.size)} Kanäle)",
        "Energieachse")
    shift = _num(_tget(tags, "EELS_Spectrometer.Energy_loss_eV"))
    put("energy_shift", _fmt(shift, "eV") if shift is not None else None, "DM")
    dual = _tget(tags, "EELS.Acquisition.Dual_acquire_enabled")
    if dual is not None:
        dual = "ja" if int(dual) else "nein"
    if vx:
        cnt = _num(_velox_custom(vx, "AnalyticalDetector[EELS].EnergyRangeCount"))
        dual = ("ja" if cnt and cnt >= 2 else "nein") if cnt else dual
    put("dual_eels", dual, "Datei")
    dark = _tget(tags, "EELS.Acquisition.HQ_Dark_Correction.Applied")
    if dark is not None:
        dark = "HQ-Dunkelkorrektur" if int(dark) else "nein"
    if vx:
        t = _velox_custom(vx, 'AnalyticalDetector["EELS"].DarkGainCorrectionType')
        dark = f"Typ {t}" if t is not None else dark
    put("dark_correction", dark, "Datei")

    # --- Spektrumbild ---
    exp = _num(det.get("dwell_time")) or _num(_tget(tags, "EELS.Acquisition.Exposure_s"))
    if vx:
        exp = _num(_velox_custom(
            vx, f"AnalyticalDetector[EELS].DetectorExposureTime[{vi}]")) or exp
    put("exposure", _fmt(exp, "s", 4), "metadata", num=exp)
    put("pixel_time", _fmt(_num(_tget(tags, "SI.Acquisition.Pixel_time_s")), "s", 4),
        "DM SI.Acquisition")
    nav = signal.axes_manager.navigation_axes
    if nav:
        put("si_size", " × ".join(str(a.size) for a in nav)
            + f"  ({int(np.prod([a.size for a in nav]))} Spektren)", "Navigation")
        p_nm = _length_nm(float(nav[0].scale), nav[0].units)
        if p_nm is not None:
            put("pixel_size", f"{p_nm:.4g} nm", "Navigationsachse", num=p_nm)
    sub = _tget(tags, "SI.Acquisition.Scan_Options.Subpixel_sampling")
    if sub is not None and _num(_tget(tags, "SI.Acquisition.Scan_Options.Scan_subpixel")):
        put("subpixel", f"{sub} Subpixel", "DM")
    date = _dget(md, "General.date")
    if date:
        date = f"{date} {_dget(md, 'General.time') or ''}".strip()
    if vx and not date:
        ts = _num(_dget(vx, "Acquisition.AcquisitionStartDatetime.DateTime")) or \
            _num(_dget(vx, "Acquisition.AcquisitionDatetime.DateTime"))
        if ts:
            date = _dt.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")
    put("date", date, "metadata")
    put("operator", _dget(md, "General.authors"), "metadata")
    sw = _tget(tags, "GMS_Version.Saved")
    sw = f"GMS {sw}" if sw else None
    if vx and _dget(vx, "Instrument.ControlSoftwareVersion"):
        sw = f"Velox / TEM-Server {_dget(vx, 'Instrument.ControlSoftwareVersion')}"
    put("software", sw, "Datei")
    put("sample", _dget(md, "Sample.description"), "metadata",
        "DM-Eingabefeld - auf Aktualität prüfen")
    return out


def _velox_disp_note(vx: Dict[str, Any], vi: int, scale: float) -> str:
    v = _num(_velox_custom(vx, f"AnalyticalDetector[EELS].SpectrumDispersion[{vi}]"))
    if v is not None and abs(v - scale) > 1e-6:
        return f"Velox nominal: {v:g} eV/Kanal"
    return ""


def derived_info(signal: Any, low_loss: Any = None,
                 results: Optional[Dict[str, Any]] = None,
                 fwhm: Optional[Dict[str, float]] = None,
                 manual: Optional[Dict[str, str]] = None) -> Dict[str, Item]:
    """Aus den Daten bestimmte Groessen: Energieaufloesung, Dosis, Dicke.

    ``manual``: Strahlstrom/Belichtung/Pixelgroesse von Hand haben fuer die
    Dosis Vorrang vor den Dateiwerten.
    """
    out: Dict[str, Item] = {}
    if fwhm is None and low_loss is not None:
        try:
            fwhm = zlp_fwhm(low_loss)
        except Exception:  # noqa: BLE001
            fwhm = None
    if fwhm:
        note = f"Median {fwhm['median']:.3g} eV, {fwhm['n']} Spektren"
        if fwhm.get("n_total") and fwhm["n"] < 0.5 * fwhm["n_total"]:
            note += (f" - nur {fwhm['n']} von {fwhm['n_total']} Spektren mit "
                     "ZLP (Low-Loss prüfen: Belichtung/ZLP im Fenster?)")
        if fwhm["mean"] < 3.0 * fwhm["dispersion"]:
            note += f"; nahe der Kanalbreite ({fwhm['dispersion']:.3g} eV) - abtastbegrenzt"
        det = (acquisition_info(low_loss).get("detector") or Item()).value or ""
        if "K3" in det:
            note += ("; zählender Detektor (K3): ein intensiver ZLP kann sättigen "
                     "und breiter erscheinen - Auflösung idealerweise separat "
                     "(kurze Belichtung, Vakuum) bestimmen")
        out["energy_resolution"] = Item(
            f"{fwhm['mean']:.3g} ± {fwhm['std']:.2g} eV", "gemessen (Low-Loss-ZLP)",
            note)
    if signal is not None:
        info = acquisition_info(signal)
        man = manual or {}
        # Manuelle Angaben haben Vorrang (z. B. separat gemessener Strahlstrom).
        cur = parse_quantity(man.get("beam_current"), "nA") or (
            info["beam_current"].num if "beam_current" in info else None)
        exp = parse_quantity(man.get("exposure"), "s") or (
            info["exposure"].num if "exposure" in info else None)
        pix = parse_quantity(man.get("pixel_size"), "nm") or (
            info["pixel_size"].num if "pixel_size" in info else None)
        if cur and exp and pix:
            electrons = cur * 1e-9 * exp / 1.602176634e-19
            dose = electrons / (pix * 10.0) ** 2           # e-/Å² (nm -> Å)
            out["dose"] = Item(f"{dose:.3g} e⁻/Å²", "berechnet",
                               f"{electrons:.3g} e⁻ je Pixel (I·t/e / Pixelfläche)",
                               dose)
    res = results or {}
    if res.get("t_lambda_mean") is not None:
        txt = f"{res['t_lambda_mean']:.3g}"
        if res.get("t_lambda_std") is not None:
            txt += f" ± {res['t_lambda_std']:.2g}"
        note = (f"t ≈ {res['t_mean_nm']:.3g} nm" if res.get("t_mean_nm") is not None
                else "")
        out["thickness"] = Item(txt, "Vorverarbeitung (Log-Ratio)", note)
    return out


class Row(NamedTuple):
    """Eine Zeile der Publikations-Uebersicht."""
    section: str
    key: str
    label: str
    level: str
    ll: Item
    hl: Item
    manual: Optional[str] = None   # von Hand ergaenzt/geprueft (hat Vorrang)

    @property
    def final(self) -> Optional[str]:
        """Massgeblicher Wert: manuell > High-Loss > Low-Loss."""
        return self.manual or self.hl.value or self.ll.value

    @property
    def note(self) -> str:
        notes: List[str] = []
        for n in (self.ll.note, self.hl.note):
            if n and n not in notes:
                notes.append(n)
        return "; ".join(notes)


def parse_quantity(text: Optional[str], unit: str) -> Optional[float]:
    """Erste Zahl aus einem Freitext in ``unit`` (nA/s/nm; pA/ms/µm/Å erkannt).

    '0.38 nA' -> 0.38, '380 pA' -> 0.38 (unit='nA'). Ohne Einheit: Wert in ``unit``.
    """
    if not text:
        return None
    m = re.search(r"([-+]?\d+(?:[.,]\d+)?(?:[eE][-+]?\d+)?)\s*([a-zA-ZµμÅ]*)",
                  str(text))
    if not m:
        return None
    v = float(m.group(1).replace(",", "."))
    u = m.group(2).replace("μ", "µ")
    factors = {
        "nA": {"pA": 1e-3, "µA": 1e3, "A": 1e9, "nA": 1.0},
        "s": {"ms": 1e-3, "µs": 1e-6, "us": 1e-6, "s": 1.0},
        "nm": {"Å": 0.1, "A": 0.1, "pm": 1e-3, "µm": 1e3, "um": 1e3, "nm": 1.0},
    }.get(unit, {})
    return v * factors.get(u, 1.0)


def overview(low_loss: Any, high_loss: Any,
             results: Optional[Dict[str, Any]] = None,
             fwhm: Optional[Dict[str, float]] = None,
             manual: Optional[Dict[str, str]] = None) -> List[Row]:
    """Zeilen der Publikations-Uebersicht (s. :class:`Row`).

    ``manual``: von Hand ergaenzte Werte (``session.manual_metadata``) - fuellen
    Luecken bzw. ersetzen Dateiwerte (z. B. separat gemessene Energieaufloesung).
    Fehlende Werte haben ``value=None`` und den Feld-Hinweis als ``note``.
    """
    manual = {k: v for k, v in (manual or {}).items() if v and str(v).strip()}
    ll = acquisition_info(low_loss)
    hl = acquisition_info(high_loss)
    der = derived_info(high_loss if high_loss is not None else low_loss,
                       low_loss, results, fwhm, manual)
    rows: List[Row] = []
    for section, key, label, level, hint in FIELDS:
        if section == "Aus den Daten bestimmt":
            it = der.get(key) or Item(None, "", hint)
            rows.append(Row(section, key, label, level, it, it, manual.get(key)))
            continue
        a = ll.get(key) or Item(None, "", hint)
        b = hl.get(key) or Item(None, "", hint)
        rows.append(Row(section, key, label, level, a, b, manual.get(key)))
    return rows


_LEVEL_TXT = {ESSENTIAL: "Pflicht", RECOMMENDED: "empfohlen", INFO: "-"}


def overview_markdown(rows: List[Row], title: str = "Messparameter") -> str:
    """Uebersicht als Markdown-Tabelle (zum Kopieren/Speichern)."""
    lines = [f"# {title}", ""]
    section = None
    for r in rows:
        if r.section != section:
            section = r.section
            lines += ["", f"## {section}", "",
                      "| Angabe | Low-Loss | High-Loss | Manuell | Paper | Hinweis |",
                      "|---|---|---|---|---|---|"]
        lines.append(f"| {r.label} | {r.ll.value or '—'} | {r.hl.value or '—'} "
                     f"| {r.manual or ''} | {_LEVEL_TXT[r.level]} | {r.note} |")
    return "\n".join(lines) + "\n"


def missing_essentials(rows: List[Row]) -> List[str]:
    """Pflichtangaben ohne Wert (weder Datei noch manuell)."""
    return [r.label for r in rows if r.level == ESSENTIAL and not r.final]


# ----------------------------------------------------------------------
# Vollstaendiger Baum (fuer die „Alle Metadaten“-Ansicht)
# ----------------------------------------------------------------------
def full_tree(signal: Any) -> Dict[str, Any]:
    """``{'metadata': …, 'original_metadata': …}`` als verschachtelte Dicts.

    Velox-Rohmetadaten (als JSON-String abgelegt) werden dabei entpackt.
    """
    if signal is None:
        return {}
    tree = {"metadata": _md_dict(signal, "metadata"),
            "original_metadata": _md_dict(signal, "original_metadata")}
    vx = velox_metadata(signal)
    if vx:
        om = dict(tree["original_metadata"])
        om["Velox"] = vx
        tree["original_metadata"] = om
    return tree
