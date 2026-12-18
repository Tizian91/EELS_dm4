"""Datenmodell einer EELS-Auswertungssitzung.

Die Session haelt alle Signale, Zwischenergebnisse und Skalarwerte einer
Auswertung. Sie ist bewusst GUI-unabhaengig, damit die Logik testbar und
auch ohne Qt nutzbar bleibt.

Persistenz: HyperSpy-Signale lassen sich NICHT mit pickle/dill speichern
(ihre ``events``/``axes_manager``/``models`` enthalten u. a. ``re.Match``-
Objekte). Daher wird eine Session als **Ordner** abgelegt - jedes Signal im
nativen ``.hspy``-Format (HDF5), die Skalarwerte als ``session.json``.

Multi-Modell: Eine Session kann mehrere unabhaengige Quantifizierungsmodelle
enthalten (z. B. "Mo+S" und "Mo+N"), jedes mit eigenen Elementen, Parametern,
Karten und Kalibrierung. Das aktive Modell wird ueber ``active_model_name``
ausgewaehlt. Die alten Attribute ``model``, ``elements``, ``maps`` und
``quant_params`` sind jetzt Properties, die an das aktive ``ModelInstance``
delegieren (Rueckwaertskompatibilitaet).
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional


# ---------------------------------------------------------------------------
# Hilfsfunktionen
# ---------------------------------------------------------------------------

def _sanitize_signal_metadata(sig: Any) -> None:
    """Wandelt HDF5-untaugliche Metadaten-Werte in Strings um (in-place).

    Beim ``.hspy``-Schreiben (HDF5) scheitern Metadaten-Blaetter, deren Wert
    keinen nativen HDF5-Typ hat (numpy ``dtype('O')``: z. B. ein ``Path``,
    ein gemischtes Objekt oder ein ``folder``-Provenienzeintrag aus der DM4-
    Datei). RosettaSciIO loggt dann eine ERROR-Meldung und **verwirft** den
    Wert. Wir wandeln solche Blaetter vorab in ihren ``str`` um - so bleibt die
    Info erhalten und die Fehlermeldung verschwindet. Numerische Werte, Strings
    und Zahlen-Arrays bleiben unveraendert.

    Auch ``tmp_parameters``: HyperSpy setzt nach jedem ``save()``
    ``tmp_parameters.folder`` auf ein ``pathlib.Path``. Beim *naechsten*
    Speichern derselben Session landet das ueber das eingebettete Modell
    (Low-Loss-Referenz) in der Datei -> "could not write ... folder : ...".
    """
    import numpy as np

    for md in (getattr(sig, "original_metadata", None),
               getattr(sig, "metadata", None),
               getattr(sig, "tmp_parameters", None)):
        if md is None or not hasattr(md, "as_dictionary"):
            continue

        def _walk(sub: dict, prefix: str) -> None:
            for key, val in sub.items():
                path = f"{prefix}.{key}" if prefix else key
                if isinstance(val, dict):
                    _walk(val, path)
                    continue
                if val is None or isinstance(val, (str, bytes, bool,
                                                   int, float)):
                    continue
                try:
                    is_obj = np.asarray(val).dtype == object
                except Exception:  # noqa: BLE001
                    is_obj = True
                if is_obj:
                    try:
                        md.set_item(path, str(val))
                    except Exception:  # noqa: BLE001
                        pass

        _walk(md.as_dictionary(), "")


def _json_default(obj: Any) -> Any:
    """Macht numpy-Skalare/-Arrays JSON-serialisierbar."""
    import numpy as np

    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.floating):
        return float(obj)
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    return str(obj)


# ---------------------------------------------------------------------------
# ModelInstance
# ---------------------------------------------------------------------------

class ModelInstance:
    """Kapselt ein vollstaendiges Quantifizierungsmodell mit allen Parametern.

    Jede ``EELSSession`` kann mehrere ``ModelInstance``-Objekte enthalten.
    Jede Instanz traegt eigene Elemente, Fit-Parameter, Karten und Kalibrierung.
    Das ``model``-Attribut haelt das live exspy-Modell (nicht serialisierbar).
    """

    def __init__(self, name: str = "_default") -> None:
        self.name: str = name

        # Welche Elemente gehoeren zu diesem Modell
        self.elements: List[str] = []
        self.fit_only_elements: List[str] = []   # mitmodelliert, nicht in at%

        # Fit-QUELLE: "raw" (rohes signal_hl) oder "pca" (entrauschtes
        # signal_hl_pca). Steht zur Fit-Zeit fest; steuert, worauf create_model/
        # fit laufen UND aus welchem Signal das Modell beim Laden restauriert wird.
        self.source_signal: str = "raw"

        # exspy-Modell (live, nicht serialisierbar)
        self.model: Any = None

        # Cache: ausgewertetes Modell als SI (fuer Pixel-Inspektor)
        self.model_signal: Any = None

        # MLLS-Referenzspektrum (core/mlls.py), ersetzt GOS-Kanten seiner
        # Elemente; als mlls_reference__<name>.hspy mitgespeichert.
        self.mlls_reference: Any = None

        # Ergebnis-Karten: Element -> Signal2D
        self.maps: Dict[str, Any] = {}

        # Alle Fit/Modell-Parameter fuer Reproduzierbarkeit
        # Beinhaltet: gos, fine_structure, use_low_loss, explicit, fit_ranges_text,
        # bg_range_text, edge_ranges_text, method, beam_energy, convergence_angle,
        # collection_angle, calibration (k-Faktoren + Referenz), fit_only_elements.
        self.quant_params: Dict[str, Any] = {}

    def to_dict(self) -> Dict[str, Any]:
        """Serialisierbare Darstellung (ohne Signale/Modell)."""
        return {
            "name": self.name,
            "elements": list(self.elements),
            "fit_only_elements": list(self.fit_only_elements),
            "quant_params": dict(self.quant_params),
            "source_signal": self.source_signal,
        }

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "ModelInstance":
        mi = ModelInstance(name=d.get("name", "_default"))
        mi.elements = list(d.get("elements", []))
        mi.fit_only_elements = list(d.get("fit_only_elements", []))
        mi.quant_params = dict(d.get("quant_params", {}))
        mi.source_signal = d.get("source_signal", "raw")
        return mi


# ---------------------------------------------------------------------------
# EELSSession
# ---------------------------------------------------------------------------

class EELSSession:
    """Container fuer eine komplette EELS-Auswertung.

    Attribute werden absichtlich locker typisiert (HyperSpy-Signale), damit
    keine harte Importabhaengigkeit beim Laden der Session entsteht.

    Multi-Modell: ``_models`` ist ein geordnetes Dict ``{name: ModelInstance}``.
    Das aktive Modell wird ueber ``_active_model`` (Key-String) gesteuert.
    Die Properties ``model``, ``elements``, ``maps``, ``quant_params`` und
    ``model_signal`` delegieren an das aktive ModelInstance (Rueckwaerts-
    kompatibilitaet mit bestehendem Code).
    """

    def __init__(self, name: str = "untitled") -> None:
        self.name: str = name

        # Rohsignale
        self.signal_ll: Any = None          # Low-Loss (LL)
        self.signal_hl: Any = None          # High-/Core-Loss (HL/CL)
        self.path_ll: Optional[str] = None
        self.path_hl: Optional[str] = None

        # PCA-Rauschfilter: entrauschte HL-Kopie (Anzeige/Interpretation).
        # signal_hl bleibt IMMER unangetastet. signal_hl_pca ist optional und
        # wird in der Vorverarbeitung erzeugt (preprocessing.pca_*). pca_params
        # haelt {normalize_poisson, algorithm, n_components} zur Reproduktion.
        # _pca_signal ist die zerlegte Arbeitskopie (mit learning_results) - nur
        # transient (fuer Scree-Plot + Rekonstruktion), wird NICHT persistiert.
        self.signal_hl_pca: Any = None
        self.pca_params: Dict[str, Any] = {}
        self._pca_signal: Any = None
        # Anzeige-Quelle fuer HL-Graphen: "raw" | "pca" (transient, nicht
        # persistiert). Steuert nur die DARSTELLUNG (hl_for_display), nie den Fit.
        self.hl_display_source: str = "raw"

        # Vorverarbeitung
        self.zlp_range: Optional[List[float]] = None   # [start, stop] in eV
        self.signal_zlp: Any = None
        self.zlp_aligned: bool = False
        self.calibrated: bool = False

        # Dicke
        self.thickness_tlambda: Any = None  # Signal2D (t/lambda)
        self.thickness_t: Any = None        # Signal2D (t in nm)
        self.mean_free_path: Optional[float] = None
        self.density: Optional[float] = None  # g/cm**3 (Winkelkorrektur)

        # Dekonvolution
        self.deconvolved: Any = None
        self.deconv_range: Optional[List[float]] = None

        # Kreuzfaltung (core/mlls.py, MLLS-Referenz-Modus "crossconv"): HL+LL
        # dieser Probe wurden EINMALIG mit dem normierten Low-Loss der Referenz
        # gefaltet (gleiche Aufloesung/Mehrfachstreuung wie die Referenz). Leer
        # = Rohdaten. Haelt Kern + Original-Probenkern (fuer weitere Referenzen)
        # und sperrt danach die Dickenbestimmung (t/λ aus gefaltetem LL falsch).
        self.crossconv: Dict[str, Any] = {}

        # Plasmon-Analyse
        self.plasmon_model: Any = None
        self.plasmon_energy: Any = None     # Signal2D (eV)
        self.electron_density: Any = None   # Signal2D
        self.plasmon_params: Dict[str, Any] = {}

        # Skalare Ergebnisse / Metadaten
        self.results: Dict[str, Any] = {}
        self.log: List[str] = []

        # Freie Proben-Notizen (Markdown) - im Notizen-Reiter editierbar.
        self.notes: str = ""

        # Von Hand ergaenzte/gepruefte Messparameter (Metadaten-Fenster):
        # Feld-Schluessel aus metadata.FIELDS -> Freitext (mit Einheit). Haben
        # in Uebersicht/Zusammenfassung Vorrang vor den Dateiwerten; wirken NICHT
        # auf den Fit (dafuer die Mikroskop-Parameter im Quant-Reiter).
        self.manual_metadata: Dict[str, str] = {}

        # Von der Auswertung ausgeschlossene Pixel (z. B. Pt-Schutzschicht der
        # FIB-Lamelle): Liste von Formen im Pixelgitter des VOLLEN SI, s.
        # core/exclusion.py. Wirkt auf Anzeige/Mittelwerte/Trend-Fit/Kalibrierung.
        self.excluded_regions: List[Dict[str, Any]] = []
        self.exclusion_enabled: bool = True

        # Strukturiertes Verarbeitungsprotokoll (fuer Zusammenfassung/Paper):
        # Liste von {time, step, model, text, params} - s. record().
        self.processing: List[Dict[str, Any]] = []

        # Uebersichts-/Referenzbilder (z. B. ADF-SI-Survey) zur Dokumentation
        # des Messorts - nicht zur Auswertung. Name -> Signal2D.
        self.reference_images: Dict[str, Any] = {}

        # ROI-Pixelkarten (eigener Fit auf einem Ausschnitt, z. B. mit
        # Feinstruktur) je ROI x Modell: id -> EELSSession, persistiert als
        # roi_maps/<id>/. Zuordnung + Lage stehen in rois[i]["maps"][modell].
        self.roi_maps: Dict[str, Any] = {}
        # Nur fuer alte Sessions (eine ROI-Karte, Unterordner roi/): beim Laden
        # gelesen und von rois.migrate_legacy in roi_maps uebernommen.
        self.roi_session: Any = None
        self.roi_location: Any = None
        # Benannte ROIs (Rechtecke) mit Ergebnissen je Modell - s. core/rois.py.
        self.rois: List[Dict[str, Any]] = []
        # Festgehaltene Netto-Kanten (ELNES) - s. core/elnes.py; elnes.json.
        self.elnes: List[Dict[str, Any]] = []
        # Aktives ELNES-Rezept (core/elnes_recipe.py; elnes_recipe.json).
        self.elnes_recipe: Optional[Dict[str, Any]] = None
        # Festgehaltene kombinierte Karten - s. core/combos.py; combos.json.
        self.combos: List[Dict[str, Any]] = []
        # Festgehaltene Verhaeltniskarten - s. core/ratios.py; ratios.json.
        self.ratios: List[Dict[str, Any]] = []

        # Multi-Modell-Unterstuetzung:
        # _models: {name -> ModelInstance}, geordnet (Einfuegereihenfolge erhalten).
        # _active_model: Key des aktuell aktiven Modells.
        self._models: Dict[str, ModelInstance] = {}
        self._active_model: str = ""

    # ------------------------------------------------------------------
    # Multi-Modell-Management
    # ------------------------------------------------------------------

    def _ensure_active_model(self) -> ModelInstance:
        """Stellt sicher, dass ein aktives Modell existiert; legt ggf. '_default' an."""
        if self._active_model and self._active_model in self._models:
            return self._models[self._active_model]
        # Kein aktives Modell -> '_default' anlegen oder erstes nehmen
        if self._models:
            self._active_model = next(iter(self._models))
        else:
            self._models["_default"] = ModelInstance("_default")
            self._active_model = "_default"
        return self._models[self._active_model]

    def model_names(self) -> List[str]:
        """Alle Modell-Namen in Einfuegereihenfolge."""
        return list(self._models.keys())

    def active_model_name(self) -> str:
        """Key des aktiven Modells (legt '_default' an, falls noch keines)."""
        self._ensure_active_model()
        return self._active_model

    def set_active_model(self, name: str) -> ModelInstance:
        """Setzt das aktive Modell. Wirft KeyError falls nicht vorhanden."""
        if name not in self._models:
            raise KeyError(f"Modell '{name}' existiert nicht.")
        self._active_model = name
        return self._models[name]

    def add_model(self, name: str) -> ModelInstance:
        """Fuegt ein neues, leeres ModelInstance hinzu und aktiviert es."""
        if name in self._models:
            # Eindeutigen Namen erzeugen
            base, i = name, 2
            while name in self._models:
                name = f"{base} ({i})"
                i += 1
        mi = ModelInstance(name)
        self._models[name] = mi
        self._active_model = name
        return mi

    def rename_model(self, old_name: str, new_name: str) -> None:
        """Benennt ein Modell um (haelt Reihenfolge)."""
        if old_name not in self._models:
            raise KeyError(f"Modell '{old_name}' existiert nicht.")
        if new_name in self._models and new_name != old_name:
            raise ValueError(f"Modell '{new_name}' existiert bereits.")
        # Neu einsetzen (OrderedDict-Verhalten: neuer Key am selben Platz)
        new_models: Dict[str, ModelInstance] = {}
        for k, v in self._models.items():
            if k == old_name:
                v.name = new_name
                new_models[new_name] = v
            else:
                new_models[k] = v
        self._models = new_models
        if self._active_model == old_name:
            self._active_model = new_name
        if new_name != old_name:
            self._rename_model_refs(old_name, new_name)

    def _rename_model_refs(self, old: str, new: str) -> None:
        """Verweise auf den Modellnamen mitziehen: ROI-Ergebnisse und
        -Pixelkarten, festgehaltene Netto-Kanten und Kombinationen."""
        def _ren_key(d):
            if not isinstance(d, dict) or old not in d:
                return d
            return {(new if k == old else k): v for k, v in d.items()}

        for roi in getattr(self, "rois", None) or []:
            for key in ("maps", "results"):
                if isinstance(roi.get(key), dict):
                    roi[key] = _ren_key(roi[key])
            if roi.get("map_model") == old:
                roi["map_model"] = new
        try:
            from . import elnes as _elnes
            for e in _elnes.entries(self):
                if e.get("model") == old:
                    auto = e.get("label") == _elnes.auto_label(e)
                    e["model"] = new
                    if auto:
                        e["label"] = _elnes.auto_label(e)
            from . import combos as _combos
            _combos.rename_model(self, old, new)
            from . import ratios as _ratios
            _ratios.rename_model(self, old, new)
        except Exception:  # noqa: BLE001
            pass

    def remove_model(self, name: str) -> None:
        """Loescht ein Modell. Das letzte Modell kann nicht geloescht werden."""
        if len(self._models) <= 1:
            raise ValueError("Mindestens ein Modell muss erhalten bleiben.")
        if name not in self._models:
            raise KeyError(f"Modell '{name}' existiert nicht.")
        del self._models[name]
        if self._active_model == name:
            self._active_model = next(iter(self._models))

    def get_model_instance(self, name: Optional[str] = None) -> ModelInstance:
        """Gibt die ModelInstance fuer ``name`` zurueck (None = aktives Modell)."""
        if name is None:
            return self._ensure_active_model()
        if name not in self._models:
            raise KeyError(f"Modell '{name}' existiert nicht.")
        return self._models[name]

    # ------------------------------------------------------------------
    # Rueckwaertskompatible Properties
    # Alle bestehenden Zugriffe auf session.model / session.elements /
    # session.maps / session.quant_params / session.model_signal werden
    # transparent auf das aktive ModelInstance umgeleitet.
    # ------------------------------------------------------------------

    @property
    def model(self) -> Any:
        return self._ensure_active_model().model

    @model.setter
    def model(self, value: Any) -> None:
        self._ensure_active_model().model = value

    @property
    def elements(self) -> List[str]:
        return self._ensure_active_model().elements

    @elements.setter
    def elements(self, value: List[str]) -> None:
        self._ensure_active_model().elements = list(value)

    @property
    def maps(self) -> Dict[str, Any]:
        return self._ensure_active_model().maps

    @maps.setter
    def maps(self, value: Dict[str, Any]) -> None:
        self._ensure_active_model().maps = dict(value)

    @property
    def quant_params(self) -> Dict[str, Any]:
        return self._ensure_active_model().quant_params

    @quant_params.setter
    def quant_params(self, value: Dict[str, Any]) -> None:
        self._ensure_active_model().quant_params = dict(value)

    @property
    def model_signal(self) -> Any:
        return self._ensure_active_model().model_signal

    @model_signal.setter
    def model_signal(self, value: Any) -> None:
        self._ensure_active_model().model_signal = value

    # ------------------------------------------------------------------
    # Hilfen
    # ------------------------------------------------------------------
    @property
    def has_ll(self) -> bool:
        return self.signal_ll is not None

    @property
    def has_hl(self) -> bool:
        return self.signal_hl is not None

    def has_hl_pca(self) -> bool:
        """True, wenn ein PCA-entrauschtes High-Loss-Signal vorliegt."""
        return self.signal_hl_pca is not None

    def hl_for_display(self) -> Any:
        """High-Loss-Signal fuer die ANZEIGE (NICHT fuer Fits).

        Liefert das PCA-entrauschte Signal, wenn ``hl_display_source == "pca"``
        UND ein solches vorliegt; sonst das Rohsignal. Fits arbeiten immer auf
        ``signal_hl`` (roh) - das hier steuert nur, was Graphen zeichnen.
        """
        if self.hl_display_source == "pca" and self.signal_hl_pca is not None:
            return self.signal_hl_pca
        return self.signal_hl

    def add_log(self, message: str) -> None:
        self.log.append(message)

    def record(self, step: str, text: str = "", per_model: bool = False,
               **params: Any) -> None:
        """Haengt einen strukturierten Schritt an das Verarbeitungsprotokoll an.

        ``step``: Kennung (z. B. 'align_zlp', 'build_model'), ``text``: kurze
        menschenlesbare Beschreibung, ``params``: alle Parameter/Ergebnisse
        (JSON-tauglich; numpy wird beim Speichern umgewandelt). ``per_model``:
        Schritt gehoert zum aktiven Modell (Name wird mitgeschrieben).
        """
        import datetime as _dt

        entry: Dict[str, Any] = {
            "time": _dt.datetime.now().isoformat(timespec="seconds"),
            "step": step,
            "text": text,
            "params": {k: v for k, v in params.items() if v is not None},
        }
        if per_model:
            entry["model"] = self._active_model or "_default"
        if not isinstance(self.processing, list):
            self.processing = []
        self.processing.append(entry)

    def summary(self) -> str:
        lines = [f"Session: {self.name}"]
        if self.has_ll:
            lines.append(f"  LL: {self.signal_ll}  ({self.path_ll})")
        if self.has_hl:
            lines.append(f"  HL: {self.signal_hl}  ({self.path_hl})")
        if self.zlp_aligned:
            lines.append(f"  ZLP ausgerichtet (Bereich {self.zlp_range} eV)")
        for key, value in self.results.items():
            lines.append(f"  {key}: {value}")
        if self._models:
            lines.append(f"  Modelle: {', '.join(self.model_names())}"
                         f"  (aktiv: {self._active_model})")
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Persistenz (Ordner: .hspy je Signal + session.json)
    # ------------------------------------------------------------------
    # Signal-Attribute, die als eigene .hspy-Datei gespeichert werden.
    _SIGNAL_FIELDS = (
        "signal_ll", "signal_hl", "signal_hl_pca", "signal_zlp", "deconvolved",
        "thickness_tlambda", "thickness_t",
        "plasmon_energy", "electron_density",
    )
    # Prefix fuer eingebettete Modelle in signal_hl.hspy
    _MODEL_STORE_PREFIX = "eels_quant__"
    # Legacy-Key fuer alte Sessions (vor Multi-Modell)
    _MODEL_NAME = "eels_quant"
    # Skalare/leichte Felder fuer session.json.
    _META_FIELDS = (
        "name", "path_ll", "path_hl", "zlp_range", "deconv_range",
        "mean_free_path", "density", "results", "log",
        "zlp_aligned", "calibrated", "plasmon_params",
        "notes", "roi_location", "pca_params",
        "manual_metadata", "processing",
        "excluded_regions", "exclusion_enabled", "crossconv", "rois",
    )

    def save(self, path: str) -> str:
        """Speichert die Session als Ordner ``path``.

        Jedes vorhandene Signal wird als ``<name>.hspy`` abgelegt, die Karten
        pro Modell unter ``maps/<modell-name>/``, die Skalarwerte als
        ``session.json``. Jedes gefittete Modell wird in ``signal_hl.hspy``
        unter ``eels_quant__<name>`` eingebettet.

        Rückwaertskompatibilitaet: Alte Sessions (ein Modell, Key 'eels_quant')
        werden beim Laden automatisch als '_default'-Modell erkannt.
        """
        base, ext = os.path.splitext(path)
        if ext.lower() in (".hspy", ".dill", ".json", ".eels"):
            path = base
        os.makedirs(path, exist_ok=True)

        # Signale VOR dem model.store() sanitisieren: Das eingebettete Modell
        # referenziert das Low-Loss-Signal und schnappt dessen Metadaten beim
        # store(). HDF5-untaugliche object-dtype-Werte (z. B. `folder`-Pfad aus
        # der DM-Datei auf dem Low-Loss) muessen daher SCHON vor dem Einbetten
        # zu str gewandelt sein - sonst schreibt signal_hl.hspy die unsanitisierte
        # Kopie und RosettaSciIO verwirft den Wert (ERROR-Log). Idempotent zur
        # zweiten Runde weiter unten.
        for field in self._SIGNAL_FIELDS:
            sig = getattr(self, field, None)
            if sig is not None:
                _sanitize_signal_metadata(sig)

        # Alle Modell-Instanzen einbetten. ``model.store`` bettet in das Signal
        # ein, auf dem das Modell erstellt wurde: Roh-Modelle -> signal_hl.hspy,
        # PCA-Modelle -> signal_hl_pca.hspy (mi.model.signal).
        # WICHTIG: Der Store-Key MUSS ein gueltiger Python-Bezeichner sein -
        # HyperSpy sanitisiert den Namen sonst still (z. B. 'Fit (2)' ->
        # 'Fit_2'), und beim Laden findet 'hasattr(mgr, key)' das Modell nicht
        # mehr. Daher index-basierte Keys ('eels_quant__m0', ...) verwenden und
        # den tatsaechlichen Key in der Meta ablegen (siehe models_meta unten).
        if self.signal_hl is not None:
            for idx, (mi_name, mi) in enumerate(self._models.items()):
                if mi.model is not None:
                    store_key = f"{self._MODEL_STORE_PREFIX}m{idx}"
                    # Manager des Signals, zu dem das Modell gehoert (roh/PCA).
                    mgr = getattr(getattr(mi.model, "signal", None), "models", None)
                    try:
                        mi.model.store(store_key)
                    except Exception:
                        try:
                            if mgr is not None:
                                mgr.remove(store_key)
                        except Exception:
                            pass
                        try:
                            mi.model.store(store_key)
                        except Exception:
                            pass  # optional — Karten bleiben erhalten

        for field in self._SIGNAL_FIELDS:
            sig = getattr(self, field, None)
            if sig is not None:
                _sanitize_signal_metadata(sig)
                sig.save(os.path.join(path, field + ".hspy"), overwrite=True)

        # Modell-Karten pro ModelInstance in maps/<mi_name>/
        models_meta: List[Dict[str, Any]] = []
        for idx, (mi_name, mi) in enumerate(self._models.items()):
            mi_map_files: Dict[str, str] = {}
            if mi.maps:
                # Sichere Verzeichnisnamen: "/" etc. ersetzen
                safe_name = _safe_dirname(mi_name)
                map_dir = os.path.join(path, "maps", safe_name)
                os.makedirs(map_dir, exist_ok=True)
                for i, (element, m) in enumerate(mi.maps.items()):
                    fname = f"map_{i}.hspy"
                    _sanitize_signal_metadata(m)
                    m.save(os.path.join(map_dir, fname), overwrite=True)
                    mi_map_files[element] = fname
            # model_signal je Modell (Cache)
            ms_fname = None
            if mi.model_signal is not None:
                safe_name = _safe_dirname(mi_name)
                ms_fname = f"model_signal__{safe_name}.hspy"
                _sanitize_signal_metadata(mi.model_signal)
                try:
                    mi.model_signal.save(
                        os.path.join(path, ms_fname), overwrite=True)
                except Exception:
                    ms_fname = None
            ref_fname = None
            if getattr(mi, "mlls_reference", None) is not None:
                ref_fname = f"mlls_reference__{_safe_dirname(mi_name)}.hspy"
                _sanitize_signal_metadata(mi.mlls_reference)
                try:
                    mi.mlls_reference.save(os.path.join(path, ref_fname),
                                           overwrite=True)
                except Exception:  # noqa: BLE001
                    ref_fname = None
            models_meta.append({
                **mi.to_dict(),
                "map_files": mi_map_files,
                "model_signal_file": ms_fname,
                "mlls_reference_file": ref_fname,
                "_safe_dir": _safe_dirname(mi_name),
                "store_key": f"{self._MODEL_STORE_PREFIX}m{idx}",
            })

        # Uebersichts-/Referenzbilder (Dokumentation des Messorts)
        ref_files: Dict[str, str] = {}
        if self.reference_images:
            ref_dir = os.path.join(path, "reference")
            os.makedirs(ref_dir, exist_ok=True)
            for i, (name, img) in enumerate(self.reference_images.items()):
                fname = f"ref_{i}.hspy"
                _sanitize_signal_metadata(img)
                img.save(os.path.join(ref_dir, fname), overwrite=True)
                ref_files[name] = fname

        # ROI-Pixelkarten je ROI x Modell als Unterordner roi_maps/<id>/
        import shutil
        maps_dir = os.path.join(path, "roi_maps")
        live = dict(getattr(self, "roi_maps", None) or {})
        for mid, msess in live.items():
            try:
                msess.save(os.path.join(maps_dir, mid))
            except Exception:  # noqa: BLE001
                pass
        if os.path.isdir(maps_dir):
            for d in os.listdir(maps_dir):
                if d not in live:
                    shutil.rmtree(os.path.join(maps_dir, d), ignore_errors=True)
            if not live:
                shutil.rmtree(maps_dir, ignore_errors=True)
        # Altes Format (eine ROI-Karte in roi/): nach erfolgreicher Migration
        # (roi_session = None) entfernen, sonst unveraendert weiter speichern.
        legacy_dir = os.path.join(path, "roi")
        if getattr(self, "roi_session", None) is not None:
            try:
                self.roi_session.save(legacy_dir)
            except Exception:  # noqa: BLE001
                pass
        elif os.path.isdir(legacy_dir):
            shutil.rmtree(legacy_dir, ignore_errors=True)

        try:
            from . import elnes as _elnes
            _elnes.save(self, path)
        except Exception as exc:  # noqa: BLE001
            self.add_log(f"Netto-Kanten nicht gespeichert: {exc}")
        try:
            from . import elnes_recipe as _er
            _er.save_session(self, path)
        except Exception as exc:  # noqa: BLE001
            self.add_log(f"ELNES-Rezept nicht gespeichert: {exc}")
        try:
            from . import combos as _combos
            _combos.save(self, path)
        except Exception as exc:  # noqa: BLE001
            self.add_log(f"Kombinierte Karten nicht gespeichert: {exc}")
        try:
            from . import ratios as _ratios
            _ratios.save(self, path)
        except Exception as exc:  # noqa: BLE001
            self.add_log(f"Verhältniskarten nicht gespeichert: {exc}")

        meta = {k: getattr(self, k) for k in self._META_FIELDS}
        meta["active_model"] = self._active_model
        meta["models"] = models_meta
        meta["reference_files"] = ref_files
        with open(os.path.join(path, "session.json"), "w", encoding="utf-8") as f:
            json.dump(meta, f, indent=2, default=_json_default)

        # Auswertungs-Zusammenfassung fuer Paper/Laborbuch (summary.md +
        # processing.json). Darf das Speichern NIE verhindern.
        try:
            from .report import write_report_files
            write_report_files(self, path)
        except Exception as exc:  # noqa: BLE001
            self.add_log(f"Zusammenfassung nicht geschrieben: {exc}")
        return path

    @staticmethod
    def load(path: str) -> "EELSSession":
        """Laedt eine via :meth:`save` gespeicherte Session (Ordner oder JSON-Pfad).

        Unterstuetzt sowohl neue Sessions (Multi-Modell, ``models``-Liste in
        session.json) als auch alte Sessions (ein Modell, Legacy-Keys).
        """
        import hyperspy.api as hs
        import exspy  # noqa: F401 - aktiviert die EELS-Signalklassen

        if os.path.isfile(path):
            path = os.path.dirname(path)
        meta_path = os.path.join(path, "session.json")
        if not os.path.exists(meta_path):
            raise FileNotFoundError(f"Keine session.json in {path}")

        sess = EELSSession()
        with open(meta_path, "r", encoding="utf-8") as f:
            meta = json.load(f)
        for k in EELSSession._META_FIELDS:
            if k in meta:
                setattr(sess, k, meta[k])

        for field in EELSSession._SIGNAL_FIELDS:
            fpath = os.path.join(path, field + ".hspy")
            if os.path.exists(fpath):
                setattr(sess, field, hs.load(fpath))

        # ------------------------------------------------------------------
        # Multi-Modell laden
        # ------------------------------------------------------------------
        models_meta: List[Dict] = meta.get("models", [])

        if models_meta:
            # Neue Format: explizite models-Liste
            for mi_dict in models_meta:
                mi = ModelInstance.from_dict(mi_dict)
                mi_map_files = mi_dict.get("map_files", {})
                safe_dir = mi_dict.get("_safe_dir", _safe_dirname(mi.name))
                for element, fname in mi_map_files.items():
                    fpath = os.path.join(path, "maps", safe_dir, fname)
                    if os.path.exists(fpath):
                        mi.maps[element] = hs.load(fpath)
                # model_signal (Cache)
                ms_fname = mi_dict.get("model_signal_file")
                if ms_fname:
                    ms_path = os.path.join(path, ms_fname)
                    if os.path.exists(ms_path):
                        try:
                            mi.model_signal = hs.load(ms_path)
                        except Exception:
                            pass
                ref_fname = mi_dict.get("mlls_reference_file")
                if ref_fname and os.path.exists(os.path.join(path, ref_fname)):
                    try:
                        mi.mlls_reference = hs.load(os.path.join(path, ref_fname))
                    except Exception:  # noqa: BLE001
                        mi.mlls_reference = None
                # Tatsaechlichen Store-Key merken (siehe Restore-Schleife unten).
                mi._store_key = mi_dict.get("store_key")
                sess._models[mi.name] = mi
            sess._active_model = meta.get("active_model", "")
        else:
            # Legacy-Format: ein Modell, in _META_FIELDS gespeicherte
            # 'elements' und 'quant_params', Karten in maps/ (ohne Unterordner)
            mi = ModelInstance("_default")
            mi.elements = list(meta.get("elements", []))
            mi.quant_params = dict(meta.get("quant_params", {}))
            # fit_only_elements aus quant_params migrieren
            mi.fit_only_elements = list(
                mi.quant_params.get("fit_only_elements", []))

            for element, fname in meta.get("map_files", {}).items():
                fpath = os.path.join(path, "maps", fname)
                if os.path.exists(fpath):
                    mi.maps[element] = hs.load(fpath)
            # Legacy model_signal
            ms_path = os.path.join(path, "model_signal.hspy")
            if os.path.exists(ms_path):
                try:
                    mi.model_signal = hs.load(ms_path)
                except Exception:
                    pass
            sess._models["_default"] = mi
            sess._active_model = "_default"

        # Eingebettete Modelle wiederherstellen - je Modell aus dem Signal, auf
        # dem es erstellt wurde: Roh-Modelle aus signal_hl.hspy, PCA-Modelle aus
        # signal_hl_pca.hspy (mi.source_signal).
        # Key-Kandidaten in Reihenfolge: (1) der beim Speichern notierte
        # index-basierte Key; (2) der name-basierte Key aelterer Staende, ggf.
        # slugifiziert (HyperSpy sanitisiert Store-Namen zu gueltigen
        # Bezeichnern, z. B. 'Fit (2)' -> 'Fit_2'); (3) Legacy-Einzelmodell.
        try:
            from hyperspy.misc.utils import slugify
        except Exception:  # noqa: BLE001
            slugify = None
        for mi_name, mi in sess._models.items():
            src_sig = (sess.signal_hl_pca
                       if getattr(mi, "source_signal", "raw") == "pca"
                       else sess.signal_hl)
            mgr = getattr(src_sig, "models", None) if src_sig is not None else None
            mi.model = None
            if mgr is None:
                continue
            raw = EELSSession._MODEL_STORE_PREFIX + mi_name
            candidates = [
                getattr(mi, "_store_key", None),
                raw,
                slugify(raw, valid_variable_name=True) if slugify else None,
            ]
            if mi_name == "_default":
                candidates.append(EELSSession._MODEL_NAME)
            for key in candidates:
                if not key or not hasattr(mgr, key):
                    continue
                try:
                    mi.model = getattr(mgr, key).restore()
                    if sess.signal_ll is not None:
                        try:
                            mi.model.low_loss = sess.signal_ll
                        except Exception:
                            pass
                    _restore_mlls(mi)
                    break
                except Exception:
                    mi.model = None

        sess.reference_images = {}
        for name, fname in meta.get("reference_files", {}).items():
            fpath = os.path.join(path, "reference", fname)
            if os.path.exists(fpath):
                sess.reference_images[name] = hs.load(fpath)

        # ROI-Pixelkarten je ROI x Modell (roi_maps/<id>/)
        sess.roi_maps = {}
        maps_dir = os.path.join(path, "roi_maps")
        if os.path.isdir(maps_dir):
            for mid in sorted(os.listdir(maps_dir)):
                if os.path.exists(os.path.join(maps_dir, mid, "session.json")):
                    try:
                        sess.roi_maps[mid] = EELSSession.load(
                            os.path.join(maps_dir, mid))
                    except Exception:  # noqa: BLE001
                        pass
        # Altes Format: einzelne ROI-Teilkarte im Unterordner roi/
        roi_dir = os.path.join(path, "roi")
        if os.path.exists(os.path.join(roi_dir, "session.json")):
            try:
                sess.roi_session = EELSSession.load(roi_dir)
            except Exception:  # noqa: BLE001
                sess.roi_session = None
        try:
            from . import elnes as _elnes
            _elnes.load(sess, path)
        except Exception:  # noqa: BLE001
            sess.elnes = []
        try:
            from . import elnes_recipe as _er
            _er.load_session(sess, path)
        except Exception:  # noqa: BLE001
            sess.elnes_recipe = None
        try:
            from . import combos as _combos
            _combos.load(sess, path)
        except Exception:  # noqa: BLE001
            sess.combos = []
        try:
            from . import ratios as _ratios
            _ratios.load(sess, path)
        except Exception:  # noqa: BLE001
            sess.ratios = []
        # Aeltere Sessions: einzelne ROI-Karte als benannte ROI uebernehmen.
        try:
            from . import rois as _rois
            _rois.migrate_legacy(sess)
        except Exception:  # noqa: BLE001
            pass

        return sess


# ---------------------------------------------------------------------------
# Hilfsfunktion
# ---------------------------------------------------------------------------

def _restore_mlls(mi: "ModelInstance") -> None:
    """MLLS-Referenzkomponente nach ``restore()`` reparieren: Metadaten (at%-
    Skala) aus der gespeicherten Referenz nachtragen, falls verloren, und das
    nicht mitgespeicherte ``convolved``-Flag neu setzen."""
    try:
        from . import mlls
        comps = mlls.reference_components(mi.model)
        if not comps:
            return
        if mi.mlls_reference is not None:
            info = mlls.reference_info(mi.mlls_reference)
            for c in comps:
                if not mlls.component_info(c) and info:
                    c.signal.metadata.set_item("MLLS", info)
        mlls.set_convolution(mi.model)
    except Exception:  # noqa: BLE001 - Laden nie abbrechen
        pass


def _safe_dirname(name: str) -> str:
    """Macht einen Modell-Namen zu einem sicheren Verzeichnisnamen."""
    # Ersetze problematische Zeichen
    safe = name.replace("/", "_").replace("\\", "_").replace(":", "_")
    safe = safe.replace(" ", "_").replace("*", "_").replace("?", "_")
    safe = safe.replace('"', "_").replace("<", "_").replace(">", "_")
    safe = safe.replace("|", "_")
    return safe or "_default"
