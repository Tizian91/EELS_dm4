# Multi-Modell-Support — Implementierungsplan

## Zusammenfassung

Erweiterung der EELS-GUI von einem einzelnen Quantifizierungsmodell auf **mehrere unabhängige Modelle** (z. B. "Mo+S" und "Mo+N"), jedes mit eigenen Elementen, Fit-Parametern, Karten und Kalibrierung. Die Ergebnisse jedes Modells sind in allen Reitern separat betrachtbar. Zusätzlich ein **"Kombinieren"-Modus** zum elementweisen Verrechnen der Ergebnisse mehrerer Modelle (z. B. Mo aus Modell 2, S aus Modell 1).

---

## Architektur-Übersicht

```mermaid
graph TB
    subgraph EELSSession
        MODELS["_models: OrderedDict[str, ModelInstance]"]
        ACTIVE["_active_model: str"]
        PROP["Properties: model, elements, maps, quant_params<br/>→ delegieren an _models[_active_model]"]
    end

    subgraph ModelInstance
        MI_E["elements, fit_only_elements: List[str]"]
        MI_M["model: exspy-Modell"]
        MI_MAPS["maps: Dict[str, Signal2D]"]
        MI_P["quant_params: Dict (GOS, ranges, fine_structure, mode, ...)"]
        MI_CAL["calibration: Dict (k-factors, reference)"]
        MI_MS["model_signal: Signal2D (Cache)"]
    end

    subgraph UI_Changes
        QT["QuantTab<br/>├─ QComboBox: Modellauswahl<br/>├─ Buttons: +Neu, Umbenennen, Löschen<br/>├─ Alle Felder per-Modell gespeichert<br/>└─ Karten zeigen aktives Modell"]
        RT["RoiTab<br/>├─ QComboBox: Konfigurations-Modell<br/>└─ ROI-Fit mit gewählter Konfiguration"]
        REF["ReferenceTab<br/>├─ Overlay-Quelle: Modell-Auswahl<br/>└─ 'Quant: Mo+S' / 'Quant: Mo+N' / 'ROI: ...'"]
        COMB["CombinePanel (neuer Tab/Modus)<br/>├─ Pro Element: Quell-Modell wählen<br/>├─ Arithmetik: A+B, A-B, (A+B)/2<br/>└─ Karten wie MapDisplayPanel"]
    end

    MODELS --> QT
    MODELS --> RT
    MODELS --> REF
    MODELS --> COMB
```

---

## Schritt 1: `ModelInstance`-Datenklasse + `EELSSession.models`-Dict

**Datei:** [`eels_app/core/session.py`](eels_app/core/session.py)

### 1a. Neue Klasse `ModelInstance`

```python
class ModelInstance:
    """Kapselt ein komplettes Quantifizierungs-Modell mit allen Parametern."""
    def __init__(self, name: str):
        self.name: str = name
        self.elements: List[str] = []
        self.fit_only_elements: List[str] = []
        self.model: Any = None
        self.model_signal: Any = None
        self.maps: Dict[str, Any] = {}
        self.quant_params: Dict[str, Any] = {}
        # calibration ist in quant_params['calibration'] eingebettet
```

### 1b. `EELSSession` erweitern

```python
class EELSSession:
    def __init__(self, name="untitled"):
        # ... bestehende Felder ...
        self._models: Dict[str, ModelInstance] = {}  # OrderedDict für stabile Reihenfolge
        self._active_model: str = ""                 # Key des aktiven Modells
    
    @property
    def model(self) -> Any:
        """Rückwärtskompatibel: Modell des aktiven ModelInstance."""
        mi = self._models.get(self._active_model)
        return mi.model if mi else None
    
    @model.setter
    def model(self, value):
        self._ensure_active_model()
        self._models[self._active_model].model = value
    
    # Analog: elements, maps, quant_params, model_signal
```

### 1c. `_ensure_active_model()` — automatische Erstellung

Existiert noch kein Modell beim ersten Zugriff, wird `"_default"` angelegt. So bleiben alte Sessions und Tests ohne Änderung funktionsfähig.

### 1d. `_MODEL_STORE_PREFIX = "eels_quant"` → `"eels_quant__<name>"`

Beim Speichern/Laden bekommt jedes Modell einen eigenen Store-Key in `signal_hl.hspy`.

---

## Schritt 2: Persistenz

### 2a. Session-Speichern

- `session.json` erhält neues Feld `"active_model"` und `"models": {name: {elements, fit_only, quant_params, maps→map_files}}`
- Jedes Modell wird einzeln in `signal_hl.hspy` unter `"eels_quant__<name>"` gespeichert
- Karten pro Modell in `maps/<name>/` Unterordner

### 2b. Session-Laden

- Beim Laden alle `"eels_quant__*"` Keys aus `signal_hl.hspy` wiederherstellen
- `session.model`/`session.elements` als Properties: liefern nur das aktive Modell

### 2c. Rückwärtskompatibilität

- Alte Sessions (vor Multi-Modell) haben nur `"eels_quant"` als Key → wird als `"_default"`-Modell geladen
- Alte `maps/` ohne Unterordner → wird in `maps/_default/` migriert (oder on-the-fly erkannt)

---

## Schritt 3: `QuantTab` — Modell-Management

**Datei:** [`eels_app/ui/quant_tab.py`](eels_app/ui/quant_tab.py)

### 3a. Neues Kopf-Widget: Modell-Selector

```python
# Oberhalb von "1. Elemente" einfügen:
g_models = QGroupBox("Modelle")
# QHBoxLayout mit:
#   QComboBox: "Mo+S", "Mo+N", ...
#   QPushButton "+ Neu"
#   QPushButton "Umbenennen"
#   QPushButton "Löschen"
```

### 3b. `_on_model_changed(index)` — Parameter ein-/auslagern

Beim Wechsel des aktiven Modells:
1. **Aktuellen UI-Zustand ins bisherige `ModelInstance` speichern** (Elemente, Nur-Fit, GOS, Bereiche, Feinstruktur, Mikroskop-Parameter, Kalibrierung)
2. **UI-Felder aus dem neuen `ModelInstance` befüllen**
3. `_replot_maps()` aufrufen (zeigt die Karten des neuen Modells)

### 3c. `_new_model()` — Neues Modell anlegen

- Dialog für Namen (Default: "Modell N")
- Leeres `ModelInstance` anlegen, in `session._models` einfügen
- Combo aktualisieren, neues Modell selektieren
- Alle UI-Felder auf Default-Werte setzen

### 3d. `_rename_model()` / `_delete_model()`

- Delete: Bestätigungsdialog, dann `_models.pop()`, Combo neu bauen
- Letztes Modell kann nicht gelöscht werden

### 3e. Alle bestehenden Methoden (`_build_model`, `_fit`, `_compute_maps`, etc.) umstellen

Statt `self.session.model` → `self.session.model` (Property delegiert bereits).
Statt `self.session.maps` → `self.session.maps` (Property delegiert bereits).
Statt `self.session.quant_params` → Property.

Die `quant_config()`-Methode muss um ein optionales `model_name`-Argument erweitert werden.

---

## Schritt 4: `RoiTab` — Modell-Auswahl für Fit-Konfiguration

**Datei:** [`eels_app/ui/roi_tab.py`](eels_app/ui/roi_tab.py)

- Neues `QComboBox` im Steuer-Panel: "Konfiguration von Modell:"
- Beim `_fit()` wird `self.get_quant_config(model_name)` mit dem gewählten Modell aufgerufen
- `get_quant_config` muss in `QuantTab.quant_config(model_name=None)` erweitert werden

---

## Schritt 5: `ReferenceTab` — Overlay-Quelle pro Modell

**Datei:** [`eels_app/ui/reference_tab.py`](eels_app/ui/reference_tab.py)

### 5a. Overlay-Quellen-Dropdown erweitern

Statt:
```
["Quant-Karte", "ROI-Karte"]
```
→ Dynamisch:
```
["Quant: Mo+S", "Quant: Mo+N", "ROI: Mo+S", "ROI: Mo+N"]
```

Oder: Zwei Dropdowns — eines für Quelle (Quant/ROI), eines für Modell.

### 5b. `_source_maps()` anpassen

```python
def _source_maps(self) -> dict:
    source = self.ov_source.currentText()  # "Quant" oder "ROI"
    model_name = self.ov_model.currentText()
    if source == "ROI":
        roi = self.session.roi_session
        if roi is None:
            return {}
        mi = roi._models.get(model_name)
        return mi.maps if mi else {}
    else:
        mi = self.session._models.get(model_name)
        return mi.maps if mi else {}
```

---

## Schritt 6: Neuer "Kombinieren"-Modus

### Option A: Zusätzlicher Reiter "Kombinieren"

**Neue Datei:** [`eels_app/ui/combine_tab.py`](eels_app/ui/combine_tab.py) (oder als Modus im Quant-Tab)

### 6a. UI-Konzept

```
┌────────────────────────────────────────────┐
│  Kombinierte Karte                         │
│                                            │
│  Element-Quellen:                          │
│  ┌─────────┬──────────────┬──────────────┐ │
│  │ Element │ Modell       │ Operation    │ │
│  ├─────────┼──────────────┼──────────────┤ │
│  │ Mo      │ [Mo+N    ▾]  │ [direkt   ▾] │ │
│  │ S       │ [Mo+S    ▾]  │ [direkt   ▾] │ │
│  │ N       │ [Mo+N    ▾]  │ [direkt   ▾] │ │
│  └─────────┴──────────────┴──────────────┘ │
│  [+ Element]                               │
│                                            │
│  Gesamt-Operation zwischen Modellen:       │
│  ( ) Keine  ( ) A+B  ( ) A-B  ( ) (A+B)/2 │
│                                            │
│  Modell A: [Mo+N ▾]  Modell B: [Mo+S ▾]   │
│                                            │
│  [Kombinierte Karten berechnen]            │
│                                            │
│  [Karten wie MapDisplayPanel ...]          │
└────────────────────────────────────────────┘
```

### 6b. Arithmetik-Logik

- **Elementweise Zuweisung (Standard)**: Jedes Element bezieht seine Intensitäts-/at%-Daten aus einem benannten Quell-Modell. Die kombinierten Karten werden aus diesen Einzel-Maps zusammengesetzt. Bei at%: optionale Renormierung auf 100%.
- **Arithmetik (A+B, A−B, (A+B)/2)**: Zwei Modelle werden elementweise addiert/subtrahiert/gemittelt. Nur Elemente, die in **beiden** Modellen vorkommen. Das Ergebnis ist eine neue temporäre Karte.
- **Kombination**: Erst elementweise Zuweisung, dann arithmetische Verrechnung zweier so gebauter Sätze.

### 6c. Neue Core-Funktion in `quantification.py`

```python
def combine_model_maps(
    session: EELSSession,
    element_sources: Dict[str, str],     # {"Mo": "Mo+N", "S": "Mo+S", "N": "Mo+N"}
    operation: Optional[str] = None,     # None, "add", "sub", "mean"
    model_a: Optional[str] = None,       # für Arithmetik
    model_b: Optional[str] = None,       # für Arithmetik
    as_atomic_percent: bool = True,
    k_factors: Optional[dict] = None,
) -> Dict[str, Any]:
    """Baut kombinierte Karten aus mehreren Modellen."""
```

### 6d. Anzeige

Der Kombinieren-Tab nutzt ein [`MapDisplayPanel`](eels_app/ui/map_display.py) zur Anzeige der kombinierten Karten — identische Werkzeuge wie Quant- und ROI-Karten.

---

## Schritt 7: `MainWindow` + `InspectTab` — verdrahtete Referenzen anpassen

**Datei:** [`eels_app/ui/main_window.py`](eels_app/ui/main_window.py), [`eels_app/ui/inspect_tab.py`](eels_app/ui/inspect_tab.py)

- `self.roi_tab.get_quant_config = self.quant_tab.quant_config` → Signatur erweitern
- `self.inspect_tab.get_quant_config` → ebenfalls erweitern
- `self.inspect_tab.get_elements` → sollte Elemente des aktiven Modells liefern
- `self.inspect_tab.add_element_cb` → fügt zum aktiven Modell hinzu

---

## Schritt 8: Tests

**Dateien:** [`tests/test_units.py`](tests/test_units.py), [`tests/test_pipeline.py`](tests/test_pipeline.py), [`tests/test_gui.py`](tests/test_gui.py)

- Neue Unit-Tests für `ModelInstance`
- Tests für `EELSSession` Properties und Rückwärtskompatibilität
- Pipeline-Test: Zwei Modelle bauen, fitten, Karten berechnen, kombinieren
- GUI-Test: Modell-Selector, Umschalten, Persistenz mit 2 Modellen

---

## Risiken & Abwägungen

| Risiko | Maßnahme |
|--------|----------|
| HyperSpy `model.store()` mit mehreren Keys könnte kollidieren | Jedes Modell bekommt eigenen Key `"eels_quant__<name>"` |
| Alte Sessions ohne Multi-Modell-Struktur müssen ladbar bleiben | `_ensure_active_model()` + Fallback auf `"_default"` beim Laden |
| Thread-Sicherheit: `self.session.model` ändert sich, während Worker läuft | `busy`-Flag verhindert UI-Interaktion; Worker kopiert Referenz vor Start |
| `roi_session` hat eigene `EELSSession` — braucht die auch Multi-Modell? | Ja, `roi_session` ist eine vollwertige `EELSSession` und erbt den Mechanismus automatisch |
| Speicherverbrauch: Jedes Modell hat eigene Maps im RAM | Maps werden nur bei Bedarf berechnet (`compute_maps`); alte Maps bleiben erhalten, bis überschrieben |
