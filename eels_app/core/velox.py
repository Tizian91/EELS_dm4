"""Parser fuer Thermo Fisher / Velox ``.emd``-Dateien (HDF5).

HyperSpy/RosettaSciIO scheitert an diesen Dateien, sobald EDS-``SpectrumStream``-
Daten (sparse gespeichert) enthalten sind - dann fehlt die ``sparse``-Bibliothek
und der Reader wirft einen Fehler, BEVOR er die EELS-Daten liefert. Die
EELS-Spektrenbilder liegen jedoch als *dichte* Datensaetze vor und lassen sich
direkt mit ``h5py`` lesen. Dieser Parser holt gezielt heraus:

* die EELS-Spektrenbilder (Dual-EELS: Low-Loss + Core-Loss),
* das HAADF-Uebersichtsbild (Survey),
* die SI-Bereichsmarkierung (das gruene Rechteck, WO gemessen wurde).

Ergebnis sind HyperSpy-``Signal1D`` (EELS, mit Energieachse + Mikroskop-
Parametern) und ein ``Signal2D``-Survey, in dessen ``original_metadata`` die
SI-Region als DM-kompatible Annotation abgelegt wird - so funktionieren
``core.annotations`` (si_region/overlay_boxes_for) und der Uebersichts-Reiter
OHNE Aenderung (gleiche gruene Box wie bei DigitalMicrograph).

Velox-Struktur (relevant):
  Data/EelsSpectrumImage/<hash>/Data              EELS-SI (2 Raumachsen + Energie)
  Data/EelsSpectrumImage/<hash>/AcquisitionMetadata   per-Spalte offset/dispersion
  Data/EelsSpectrumImage/<hash>/Metadata          JSON (Optik/Detektoren/...)
  Data/EelsSpectrumImage/<hash>/Info              JSON (width/height/bincount)
  Data/Image/<hash>/Data                          HAADF-Survey (groesstes Bild)
  SharedProperties/Shape/<hash>/rectangle         SI-Rechteck (normiert 0..1)
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Tuple

# Marker in ``original_metadata``: Intensitaetskalibrierung wurde angewendet.
VELOX_CALIBRATION_KEY = "Velox.intensity_calibration"


# ----------------------------------------------------------------------
# Erkennung
# ----------------------------------------------------------------------
def is_velox_emd(path: str) -> bool:
    """True, wenn ``path`` eine Velox-EMD mit EELS-Spektrenbild(ern) ist."""
    if not path.lower().endswith(".emd"):
        return False
    try:
        import h5py

        with h5py.File(path, "r") as h:
            return "Data/EelsSpectrumImage" in h
    except Exception:  # noqa: BLE001
        return False


# ----------------------------------------------------------------------
# Low-Level-Dekodierung
# ----------------------------------------------------------------------
def _decode_metadata(dset) -> Dict[str, Any]:
    """Velox ``Metadata``-Datensatz (uint8 Nx1, null-terminiertes JSON) -> dict."""
    import numpy as np

    raw = np.asarray(dset).tobytes().split(b"\x00", 1)[0]
    try:
        return json.loads(raw.decode("utf-8", "ignore"))
    except Exception:  # noqa: BLE001
        return {}


def _decode_object(dset) -> Any:
    """Velox Objekt-Datensatz (ein JSON-String) -> dict/list/str."""
    import numpy as np

    raw = np.asarray(dset).ravel()[0]
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", "ignore")
    try:
        return json.loads(raw)
    except Exception:  # noqa: BLE001
        return raw


def _custom_property(meta: Dict[str, Any], needle: str) -> Optional[float]:
    """Sucht in ``CustomProperties`` einen Schluessel, der ``needle`` enthaelt.

    Velox legt Zusatzwerte als ``{"type": ..., "value": "<zahl>"}`` ab - teils
    unter flachen, gepunkteten Schluesseln (``EnergyFilter.CollectionAngleRange.
    End``), teils verschachtelt. Beide Formen werden beruecksichtigt.
    """
    cp = meta.get("CustomProperties", {})
    if not isinstance(cp, dict):
        return None

    def as_float(v: Any) -> Optional[float]:
        if isinstance(v, dict) and "value" in v:
            try:
                return float(v["value"])
            except (TypeError, ValueError):
                return None
        return None

    # 1) flache gepunktete Schluessel
    for key, val in cp.items():
        if needle.lower() in key.lower():
            f = as_float(val)
            if f is not None:
                return f
    # 2) verschachtelt suchen
    found: List[float] = []

    def walk(d: Any, path: str) -> None:
        if isinstance(d, dict):
            f = as_float(d)
            if f is not None and needle.lower() in path.lower():
                found.append(f)
            for k, v in d.items():
                walk(v, f"{path}.{k}")

    walk(cp, "")
    return found[0] if found else None


def _optics_value(meta: Dict[str, Any], key: str) -> Optional[float]:
    try:
        return float(meta.get("Optics", {}).get(key))
    except (TypeError, ValueError):
        return None


# ----------------------------------------------------------------------
# EELS-Spektrenbild -> Signal1D
# ----------------------------------------------------------------------
def _si_axis_calibration(g) -> Tuple[float, float]:
    """(offset, dispersion) in eV/eV-pro-Kanal aus der AcquisitionMetadata.

    Die AcquisitionMetadata haelt je Scan-Spalte einen JSON-Block mit ``offset``
    und ``dispersion``. Energie-Drift ueber die Spalten wird mit dem Median
    geglaettet (das Programm nutzt eine einzige Energieachse; die ZLP-Ausrichtung
    korrigiert einen Rest-Versatz spaeter).
    """
    import numpy as np

    am = np.asarray(g["AcquisitionMetadata"])
    offsets: List[float] = []
    disp: List[float] = []
    ncols = am.shape[1] if am.ndim == 2 else 1
    for c in range(ncols):
        col = am[:, c] if am.ndim == 2 else am
        raw = col.tobytes().split(b"\x00", 1)[0]
        try:
            d = json.loads(raw.decode("utf-8", "ignore")).get("Data", {})
            offsets.append(float(d["offset"]))
            disp.append(float(d["dispersion"]))
        except Exception:  # noqa: BLE001
            continue
    if not offsets:
        return 0.0, 1.0
    return float(np.median(offsets)), float(np.median(disp))


def _intensity_calibration(meta: Dict[str, Any]) -> Tuple[float, float]:
    """(scale, offset) der Velox-Intensitaetskalibrierung: Wert = roh*scale + offset.

    Velox speichert ROHWERTE (uint16) mit Dunkelniveau (z. B. 100) und legt die
    Umrechnung in ``CustomProperties.AnalyticalDetector[EELS].IntensityScale/
    IntensityOffset`` ab (z. B. 1/12 und -100/12). Fehlen die Angaben: (1, 0).
    """
    scale = _custom_property(meta, "IntensityScale")
    offset = _custom_property(meta, "IntensityOffset")
    return (scale if scale else 1.0), (offset if offset is not None else 0.0)


def _build_eels_signal(g, offset: float, dispersion: float,
                       rect_aspect: Optional[float], title: str,
                       meta: Optional[Dict[str, Any]] = None):
    """Baut aus einem EELS-SI-Datensatz ein HyperSpy-``Signal1D`` (EELS).

    Die Rohwerte werden mit der Velox-Intensitaetskalibrierung umgerechnet
    (Dunkelniveau-Abzug + Skala). WICHTIG: Ohne den Abzug liegt unter jedem
    Spektrum ein konstanter Sockel (~100 Rohwerte/Kanal), den ein Power-Law-
    Untergrund nicht abbilden kann - verfaelscht t/λ, Untergrund, at%, Faltung.
    """
    import numpy as np
    import hyperspy.api as hs
    import exspy  # noqa: F401 - aktiviert die EELS-Signalklassen

    data = np.asarray(g["Data"])          # zwei Raumachsen + eine Energieachse
    info = _decode_object(g["Info"]) if "Info" in g else {}
    bincount = int(info.get("bincount", 0)) or data.shape[
        int(np.argmax(data.shape))]
    # Energieachse = Achse mit Groesse == bincount (Velox: die mittlere).
    e_ax = next((i for i, s in enumerate(data.shape) if s == bincount),
                int(np.argmax(data.shape)))
    cube = np.moveaxis(data, e_ax, -1).astype(np.float32)   # (rows, cols, E)
    i_scale, i_offset = _intensity_calibration(meta or {})
    cube = cube * np.float32(i_scale) + np.float32(i_offset)

    # Orientierung an der Survey-Rechteck-Form ausrichten: die breitere
    # Bilddimension soll die x-Achse (Spalten) werden, falls das Rechteck breiter
    # als hoch ist (und umgekehrt). So liegt die SI lagegleich zur gruenen Box.
    if rect_aspect and cube.shape[0] > 1 and cube.shape[1] > 1:
        nav_aspect = cube.shape[1] / cube.shape[0]   # cols/rows
        # Passt die aktuelle Orientierung schlechter als die getauschte?
        if abs(np.log(nav_aspect) - np.log(rect_aspect)) > \
           abs(np.log(1.0 / nav_aspect) - np.log(rect_aspect)):
            cube = np.swapaxes(cube, 0, 1)

    s = hs.signals.Signal1D(cube)
    s.set_signal_type("EELS")
    e = s.axes_manager.signal_axes[0]
    e.offset = float(offset)
    e.scale = float(dispersion)
    e.name = "Energy loss"
    e.units = "eV"
    s.metadata.General.title = title
    # Marker: diese Daten SIND kalibriert (alte Sessions ohne Marker -> Warnung
    # beim Laden, s. session.velox_uncalibrated_warnings).
    s.original_metadata.set_item(
        VELOX_CALIBRATION_KEY,
        f"value = raw * {i_scale:.10g} + {i_offset:.10g}")
    return s


def _apply_microscope(signal, meta: Dict[str, Any]) -> None:
    """Setzt Beam-/Konvergenz-/Sammelwinkel aus den Velox-Metadaten (falls da)."""
    beam_v = _optics_value(meta, "AccelerationVoltage")
    conv_rad = _optics_value(meta, "BeamConvergence")
    coll_rad = _custom_property(meta, "CollectionAngleRange.End")
    kwargs: Dict[str, float] = {}
    if beam_v:
        kwargs["beam_energy"] = beam_v / 1000.0            # V -> keV
    if conv_rad:
        kwargs["convergence_angle"] = conv_rad * 1000.0    # rad -> mrad
    if coll_rad:
        kwargs["collection_angle"] = coll_rad * 1000.0     # rad -> mrad
    if kwargs:
        try:
            signal.set_microscope_parameters(**kwargs)
        except Exception:  # noqa: BLE001
            pass


def is_uncalibrated_velox(signal, path: Optional[str] = None) -> bool:
    """True fuer ein Velox-EELS-Signal OHNE Intensitaetskalibrierung.

    Betrifft Sessions, die vor der Korrektur (Dunkelniveau-Abzug) gespeichert
    wurden: Herkunft Velox (Titel/Pfad .emd/Rohmetadaten), aber kein
    ``VELOX_CALIBRATION_KEY``. DM-Daten sind nie betroffen.
    """
    if signal is None:
        return False
    try:
        om = signal.original_metadata
        if om.has_item(VELOX_CALIBRATION_KEY):
            return False
        title = str(signal.metadata.General.title)
        from_velox = ("velox" in title.lower()
                      or om.has_item("Velox.metadata_json")
                      or bool(path and str(path).lower().endswith(".emd")))
    except Exception:  # noqa: BLE001
        return False
    return from_velox


def uncalibrated_warning(session) -> Optional[str]:
    """Warntext, wenn LL/HL einer Session unkalibrierte Velox-Daten sind."""
    bad = [name for name, sig, path in (
        ("Low-Loss", getattr(session, "signal_ll", None),
         getattr(session, "path_ll", None)),
        ("High-Loss", getattr(session, "signal_hl", None),
         getattr(session, "path_hl", None)))
        if is_uncalibrated_velox(sig, path)]
    if not bad:
        return None
    return (
        f"{' und '.join(bad)} stammen aus einer Velox-EMD und wurden OHNE "
        "Intensitätskalibrierung gespeichert (ältere Programmversion). Unter "
        "jedem Spektrum liegt ein konstanter Sockel (Dunkelniveau), der Dicke "
        "t/λ, Untergrund, at%, Low-Loss-Faltung und Plasmon verfälscht.\n\n"
        "Bitte die .emd-Datei NEU LADEN und die Auswertung wiederholen.")


def _store_raw_metadata(signal, meta: Dict[str, Any]) -> None:
    """Velox-Rohmetadaten am Signal ablegen (Metadaten-Fenster/Publikation).

    Als JSON-STRING, nicht als Baum: Velox-Schluessel wie
    ``AnalyticalDetector["EELS"].DetectorName`` sind keine gueltigen
    Bezeichner, und ein String uebersteht das .hspy-Speichern sicher.
    Entpackt wird in ``metadata.velox_metadata``.
    """
    if not meta:
        return
    import json

    from .metadata import VELOX_KEY
    try:
        signal.original_metadata.set_item(
            VELOX_KEY, json.dumps(meta, default=str))
    except Exception:  # noqa: BLE001
        pass


# ----------------------------------------------------------------------
# Survey-Bild + SI-Rechteck
# ----------------------------------------------------------------------
def _si_rectangle_norm(h) -> Optional[Dict[str, float]]:
    """Normiertes SI-Rechteck ``{x, y, w, h}`` (0..1) aus einer Shape/Annotation."""
    shp = h.get("SharedProperties/Shape")
    if shp is None:
        return None
    for k in shp:
        o = _decode_object(shp[k])
        if isinstance(o, dict) and "rectangle" in o:
            r = o["rectangle"]
            pos, size = r.get("position", {}), r.get("size", {})
            try:
                return {"x": float(pos["x"]), "y": float(pos["y"]),
                        "w": float(size["width"]), "h": float(size["height"])}
            except (KeyError, TypeError, ValueError):
                continue
    return None


def _build_one_survey(g, meta: Dict[str, Any], title: str,
                      rect_norm: Optional[Dict[str, float]]):
    """Ein 2D-Bild (HAADF) als ``Signal2D``; optional mit SI-Box-Annotation."""
    import numpy as np
    import hyperspy.api as hs

    data = np.asarray(g["Data"])
    if data.ndim == 3:            # (h, w, 1) -> (h, w)
        data = data[:, :, 0]
    img = hs.signals.Signal2D(data)
    # Pixelgroesse (m -> nm) in die Achsen.
    try:
        px = float(meta["BinaryResult"]["PixelSize"]["width"]) * 1e9
        for ax in img.axes_manager.signal_axes:
            ax.scale = px
            ax.units = "nm"
    except Exception:  # noqa: BLE001
        pass
    img.metadata.General.title = title

    # SI-Rechteck als DM-kompatible Annotation in original_metadata ablegen -
    # so liest core.annotations.si_region/overlay_boxes_for es unveraendert
    # (Rectangle = [top, left, bottom, right] in Bildpixeln, gruene Farbe).
    if rect_norm is not None:
        ny, nx = data.shape[0], data.shape[1]
        top = rect_norm["y"] * ny
        left = rect_norm["x"] * nx
        bottom = (rect_norm["y"] + rect_norm["h"]) * ny
        right = (rect_norm["x"] + rect_norm["w"]) * nx
        try:
            img.original_metadata.set_item(
                "EELS_SI_Annotation.Rectangle",
                [float(top), float(left), float(bottom), float(right)])
            img.original_metadata.set_item(
                "EELS_SI_Annotation.Label", "Spectrum Image")
            img.original_metadata.set_item(
                "EELS_SI_Annotation.Color", [0, 65535, 0])   # gruen (DM 16-bit)
        except Exception:  # noqa: BLE001
            pass
    return img


def _build_surveys(h, rect_norm: Optional[Dict[str, float]]) -> List[Any]:
    """Alle HAADF-2D-Bilder als ``Signal2D`` (groesstes zuerst).

    Das groesste (das niedrig vergroesserte **Ref-HAADF-Survey**) bekommt die
    SI-Box. Weitere HAADF-Bilder - v. a. das kleine **SI-HAADF** (die simultan
    zum Spektrenbild aufgenommene Scanflaeche, genau die Velox-'HAADF'-Ansicht) -
    werden ebenfalls geliefert, damit man beide Ansichten dokumentieren kann.
    Nicht-HAADF-Bilder (EELS-/EDS-Signalbilder) bleiben aussen vor.
    """
    grp = h.get("Data/Image")
    if grp is None:
        return []
    items = []
    for k in grp:
        g = grp[k]
        d = g["Data"]
        if d.ndim < 2:
            continue
        meta = _decode_metadata(g["Metadata"]) if "Metadata" in g else {}
        det = str(meta.get("BinaryResult", {}).get("Detector", ""))
        if "HAADF" not in det.upper():
            continue
        items.append((int(d.shape[0]) * int(d.shape[1]), k, g, meta))
    items.sort(key=lambda t: -t[0])

    surveys = []
    for i, (_npix, _k, g, meta) in enumerate(items):
        if i == 0:
            title = "SI Survey (HAADF)"
            rect = rect_norm
        else:
            ny, nx = int(g["Data"].shape[0]), int(g["Data"].shape[1])
            title = f"SI-HAADF Scanflaeche ({nx}×{ny})"
            rect = None
        surveys.append(_build_one_survey(g, meta, title, rect))
    return surveys


# ----------------------------------------------------------------------
# ZLP-Erkennung / Fenster-Klassifizierung
# ----------------------------------------------------------------------
def _has_zlp(signal) -> bool:
    """True, wenn das Fenster einen Zero-Loss-Peak (~0 eV) enthaelt.

    Der ZLP ist selbst bei duennen/Vakuum-lastigen SI nur in wenigen Pixeln stark,
    geht im MITTEL also unter - deshalb ueber das per-Kanal-MAXIMUM (ueber alle
    Pixel) pruefen: liegt das globale Maximum nahe 0 eV und weit ueber dem
    Untergrund, ist es der ZLP.
    """
    import numpy as np

    axis = signal.axes_manager.signal_axes[0].axis
    if axis.min() > 5.0 or axis.max() < -5.0:      # Bereich enthaelt kein ~0 eV
        return False
    flat = np.asarray(signal.data, dtype=float).reshape(-1, signal.data.shape[-1])
    per_ch_max = np.nanmax(flat, axis=0)
    # Nach Dunkelniveau-Abzug liegt der Median nahe 0 (oder knapp darunter) ->
    # Vergleich mit dem Rauschen statt nur mit dem Median.
    med = float(np.nanmedian(flat))
    noise = float(np.nanmedian(np.abs(flat - med))) or 1.0   # MAD
    j = int(np.nanargmax(per_ch_max))
    return (abs(float(axis[j])) <= 10.0
            and per_ch_max[j] > max(10.0 * med, med + 10.0 * noise))


def _reaches_core_loss(signal, threshold_ev: float = 150.0) -> bool:
    """True, wenn das Fenster bis in den Kernverlust reicht (Kanten enthaelt)."""
    return float(signal.axes_manager.signal_axes[0].axis.max()) >= threshold_ev


def _range_label(signal) -> str:
    axis = signal.axes_manager.signal_axes[0].axis
    return f"{axis.min():.0f}–{axis.max():.0f} eV"


# ----------------------------------------------------------------------
# Hauptfunktion
# ----------------------------------------------------------------------
def load_velox_emd(path: str) -> Dict[str, Any]:
    """Liest eine Velox-EMD und liefert LL/CL-Signale, Survey und SI-Region.

    Rueckgabe (Schluessel ggf. ``None``):
      ``low_loss``   Signal1D (EELS) - das ZLP-Fenster (Ausrichtung/Dicke)
      ``core_loss``  Signal1D (EELS) - das primaere Kernverlust-Fenster (Kanten)
      ``survey``     Signal2D (HAADF) mit eingebetteter SI-Annotation
      ``si_region``  normiertes Rechteck ``{x, y, w, h}`` (0..1) oder None
      ``extra``      Liste weiterer HL-Fenster (z. B. ein separates Mo-L-Fenster),
                     als ``(label, signal)``-Tupel - umschaltbar in der UI
      ``combined``   True, wenn LL und HL aus DEMSELBEN Fenster stammen (ein
                     weites Fenster mit ZLP UND Kernverlust-Kanten, z. B. Velox
                     DualEELS: −34…312 eV mit S-L/Mo-M)

    Klassifizierung (statt „kleinster Offset = LL"): Fenster, die einen ZLP
    enthalten, sind Low-Loss-Kandidaten. Reicht ein ZLP-Fenster zugleich bis in
    den Kernverlust (Kanten), wird es SOWOHL als Low-Loss ALS AUCH als High-Loss
    geladen (zwei Kopien) - das Programm braucht die LL/HL-Aufteilung, und das
    Fenster liefert beides. Weitere Fenster (z. B. Mo-L bei 2466 eV) kommen nach
    ``extra`` und lassen sich in der UI als High-Loss waehlen.
    """
    import h5py

    with h5py.File(path, "r") as h:
        si_grp = h.get("Data/EelsSpectrumImage")
        if si_grp is None:
            raise ValueError("Keine EELS-Spektrenbilder in der EMD-Datei "
                             "(Data/EelsSpectrumImage fehlt).")
        rect_norm = _si_rectangle_norm(h)
        rect_aspect = None
        if rect_norm and rect_norm.get("h"):
            rect_aspect = rect_norm["w"] / rect_norm["h"]

        # Alle EELS-SI einlesen (offset/dispersion/meta), nach Offset sortieren.
        entries = []
        for hsh in si_grp:
            g = si_grp[hsh]
            off, disp = _si_axis_calibration(g)
            meta = _decode_metadata(g["Metadata"]) if "Metadata" in g else {}
            entries.append((off, disp, meta, hsh))
        entries.sort(key=lambda t: t[0])

        signals = []
        for off, disp, meta, hsh in entries:
            s = _build_eels_signal(si_grp[hsh], off, disp, rect_aspect,
                                   "EELS (Velox)", meta)
            _apply_microscope(s, meta)
            _store_raw_metadata(s, meta)
            signals.append(s)

        low_loss = core_loss = None
        extra: List[Any] = []
        combined = False
        zlp_idx = next((i for i, s in enumerate(signals) if _has_zlp(s)), None)

        if zlp_idx is not None:
            zw = signals[zlp_idx]
            others = [s for i, s in enumerate(signals) if i != zlp_idx]
            low_loss = zw
            if _reaches_core_loss(zw):
                # ZLP-Fenster reicht bis in den Kernverlust -> LL UND HL (Kopie).
                combined = True
                core_loss = zw.deepcopy()
                low_loss.metadata.General.title = (
                    f"Low-Loss (Velox, {_range_label(zw)})")
                core_loss.metadata.General.title = (
                    f"High-Loss (Velox, {_range_label(zw)})")
                extra = [(f"{_range_label(s)}", s) for s in others]
            else:
                # Schmales, reines Low-Loss (klassisches DualEELS).
                low_loss.metadata.General.title = (
                    f"Low-Loss (Velox, {_range_label(zw)})")
                if others:
                    core_loss = others[0]
                    core_loss.metadata.General.title = (
                        f"High-Loss (Velox, {_range_label(core_loss)})")
                    extra = [(f"{_range_label(s)}", s) for s in others[1:]]
        elif signals:
            # Kein ZLP -> kein echtes Low-Loss; niedrigstes Fenster = primaeres HL.
            core_loss = signals[0]
            core_loss.metadata.General.title = (
                f"High-Loss (Velox, {_range_label(core_loss)})")
            extra = [(f"{_range_label(s)}", s) for s in signals[1:]]

        surveys = _build_surveys(h, rect_norm)

    return {
        "low_loss": low_loss,
        "core_loss": core_loss,
        "survey": surveys[0] if surveys else None,   # primaeres Survey (mit SI-Box)
        "surveys": surveys,                           # alle HAADF-Bilder
        "si_region": rect_norm,
        "extra": extra,
        "combined": combined,
    }
